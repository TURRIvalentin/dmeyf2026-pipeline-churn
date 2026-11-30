"""La app en Cloud Run: deploy-app y baja-app, la subida directa, la clave del link y que los datos nunca
entren a la imagen. gcloud está reemplazado por GcloudFalso: nada se conecta a la nube."""
import argparse
import shutil
import subprocess
import sys

import pytest
from ayudas_gcp import RAIZ, GcloudFalso, escrituras, gcp

sys.path.insert(0, str(RAIZ / 'app'))
import operacion  # noqa: E402

URL_VIEJA, URL_NUEVA = 'https://churn-app-abc-uc.a.run.app', 'https://churn-app-123.us-central1.run.app'


def servicio(clave='claveVieja'):
    return {'status': {'url': URL_VIEJA},
            'metadata': {'annotations': {'run.googleapis.com/urls': f'["{URL_NUEVA}", "{URL_VIEJA}"]'}},
            'spec': {'template': {'spec': {'containers': [{'env': [{'name': 'CHURN_CLAVE', 'value': clave}]}]}}}}


def _bindings(cmds, accion):
    return [c for c in cmds if any(x == f'{accion}-iam-policy-binding' for x in c)]


def test_deploy_app_da_solo_los_permisos_de_la_lista(monkeypatch, capsys):
    f = GcloudFalso(servicio=servicio(), existe=False).instalar(monkeypatch)
    gcp.deploy_app(argparse.Namespace(nueva_clave=False))
    cmds = f.gc_cmds
    assert ['services', 'enable', *gcp.APIS_APP] in cmds
    assert ['iam', 'service-accounts', 'create', 'churn-app', '--display-name=App del pipeline de churn'] in cmds
    todos = _bindings(cmds, 'add')
    build = [c for c in todos if '--member=serviceAccount:123456789-compute@developer.gserviceaccount.com' in c]
    assert build == [['projects', 'add-iam-policy-binding', gcp.G['proyecto'], '--condition=None',
                      '--member=serviceAccount:123456789-compute@developer.gserviceaccount.com',
                      '--role=roles/run.builder', '--format=none']]          # la cuenta que compila la imagen
    dados = [c for c in todos if c not in build]
    assert len(dados) == len(gcp.permisos_app())
    assert all(f'--member=serviceAccount:{gcp.SA_APP}' in c for c in dados)
    # la VM: permiso sobre la instancia, no sobre el proyecto; en el proyecto solo lectura
    vm = [c for c in dados if c[:2] == ['compute', 'instances']]
    assert vm == [['compute', 'instances', 'add-iam-policy-binding', 'churn-vm', '--zone=us-central1-a',
                   f'--member=serviceAccount:{gcp.SA_APP}', '--role=roles/compute.instanceAdmin.v1', '--format=none']]
    assert [c[-2] for c in dados if c[0] == 'projects'] == ['--role=roles/compute.viewer']
    # el servicio: público por URL (con clave), de 0 a 1 instancia, con su cuenta y la clave que ya tenía
    (deploy,) = [c for c in cmds if c[:2] == ['run', 'deploy']]
    for x in ('--allow-unauthenticated', '--min-instances=0', '--max-instances=1', f'--service-account={gcp.SA_APP}',
              f'--source={gcp.RAIZ}', '--set-env-vars=CHURN_CLAVE=claveVieja', '--region=us-central1'):
        assert x in deploy
    # CORS del bucket de subidas con las URLs del servicio; nunca escribe en los buckets de datos o reporte
    cors = [c for c in cmds if any(x.startswith('--cors-file=') for x in c)]
    assert cors and cors[0][:4] == ['storage', 'buckets', 'update', gcp.SUBIDAS]
    assert not [d for d in escrituras(cmds) if d.startswith((gcp.BUCKET, gcp.REPORTE))]
    assert f'{URL_VIEJA}/?clave=claveVieja' in capsys.readouterr().out


def test_deploy_app_nueva_clave(monkeypatch):
    f = GcloudFalso(servicio=servicio()).instalar(monkeypatch)
    gcp.deploy_app(argparse.Namespace(nueva_clave=True))
    (deploy,) = [c for c in f.gc_cmds if c[:2] == ['run', 'deploy']]
    clave = next(x for x in deploy if x.startswith('--set-env-vars=')).split('=', 2)[2]
    assert clave != 'claveVieja' and len(clave) >= 30


def test_baja_app_borra_lo_de_la_app_y_nada_mas(monkeypatch):
    clave_app = f'valen:ssh-rsa AAAA google-ssh {{"userName":"{gcp.SA_APP}","expireOn":"2026-12-01T00:00:00+0000"}}'
    clave_mia = 'valen:ssh-rsa BBBB valen@pc'
    f = GcloudFalso(instancia={'metadata': {'items': [{'key': 'ssh-keys', 'value': f'{clave_mia}\n{clave_app}'}]}},
                    textos={}).instalar(monkeypatch)
    with pytest.raises(SystemExit, match='--si'):
        gcp.baja_app(argparse.Namespace(si=False))
    assert f.gc_cmds == []
    gcp.baja_app(argparse.Namespace(si=True))
    cmds = f.gc_cmds
    assert ['run', 'services', 'delete', 'churn-app', '--region=us-central1', '--quiet'] in cmds
    assert ['iam', 'service-accounts', 'delete', gcp.SA_APP, '--quiet'] in cmds
    sacados = _bindings(cmds, 'remove')
    assert len(sacados) == len(gcp.permisos_app()) + 1 and any('--role=roles/run.builder' in c for c in sacados)
    borrados = [d for c in cmds if c[:2] == ['storage', 'rm'] for d in c[2:] if d.startswith('gs://')]
    assert borrados == [gcp.SUBIDAS]                          # nunca los buckets de datos ni del reporte
    (meta,) = [c for c in cmds if c[:3] == ['compute', 'instances', 'add-metadata']]
    archivo = next(x for x in meta if x.startswith('--metadata-from-file=ssh-keys=')).split('=', 2)[2]
    assert open(archivo, encoding='utf-8').read() == clave_mia    # se va solo la clave de la app


def test_firmar_y_traer_subida(monkeypatch, tmp_path):
    f = GcloudFalso().instalar(monkeypatch)
    firma = gcp.firmar_subida('../../otra/202007.csv')
    assert firma['url'].startswith('https://storage.googleapis.com/') and firma['nombre'] == '202007.csv'
    assert firma['objeto'].startswith(f'{gcp.SUBIDAS}/app_subidas/') and firma['objeto'].endswith('/202007.csv')
    (sign,) = f.gc_cmds
    assert f'--impersonate-service-account={gcp.SA_APP}' in sign and '--http-verb=PUT' in sign
    assert '--headers=content-type=text/csv' in sign                 # el navegador manda ese mismo header
    assert '--region=us-central1' in sign                            # sin esto pide storage.buckets.get
    destino = gcp.traer_subida(firma['objeto'], tmp_path / '202007.csv')
    assert destino == tmp_path / '202007.csv'
    assert ['storage', 'cp', firma['objeto'], str(destino)] in f.gc_cmds
    assert ['storage', 'rm', firma['objeto']] in f.gc_cmds
    for ajeno in (f'{gcp.BUCKET}/input/202007.csv', f'{gcp.SUBIDAS}/otra_cosa/x.csv'):
        with pytest.raises(SystemExit, match='PROTECCIÓN'):
            gcp.traer_subida(ajeno, tmp_path / 'x.csv')


def test_ssh_entra_con_el_usuario_de_la_vm(monkeypatch):
    llamadas = []
    monkeypatch.setattr(gcp, 'gc', lambda *a, **k: llamadas.append(list(a)))
    monkeypatch.setattr(gcp, 'WINDOWS', False)
    gcp.ssh('ls')
    assert llamadas[-1][:3] == ['compute', 'ssh', 'valen@churn-vm']
    assert not [x for x in llamadas[-1] if 'expire' in x]
    monkeypatch.setattr(gcp, 'NUBE', True)                       # en Cloud Run, clave SSH con vencimiento
    gcp.ssh('ls')
    assert '--ssh-key-expire-after=8h' in llamadas[-1]


def test_clave_valida():
    assert operacion.clave_valida('abc', 'abc')
    assert not operacion.clave_valida('abd', 'abc') and not operacion.clave_valida(None, 'abc')
    assert not operacion.clave_valida('', '') and not operacion.clave_valida('abc', None)


def test_los_datos_no_entran_a_la_imagen():
    reglas = (RAIZ / '.gcloudignore').read_text(encoding='utf-8').split()
    for patron in ('datos/', 'salidas/', 'salidas_ensayo/', '*.csv', '*.parquet', '.git/', '*clave*'):
        assert patron in reglas
    docker = (RAIZ / 'Dockerfile').read_text(encoding='utf-8')
    assert 'ENV CHURN_NUBE=1' in docker and '${PORT' in docker and 'datos' not in docker.split('COPY')[-1]
    gcloud = shutil.which('gcloud') or shutil.which('gcloud.cmd')
    try:
        gcloud = gcloud or gcp._gcloud()
    except SystemExit:
        gcloud = None
    if gcloud:   # la lista real de lo que gcloud subiría a Cloud Build (local, sin conectarse)
        r = subprocess.run([gcloud, 'meta', 'list-files-for-upload', str(RAIZ)], capture_output=True, text=True,
                           encoding='utf-8', errors='replace')
        archivos = [x.replace('\\', '/') for x in r.stdout.split()]
        assert 'app/app.py' in archivos and 'infra/gcp.py' in archivos and 'infra/publicar_clave_host.sh' in archivos
        assert not [x for x in archivos if x.startswith(('datos/', 'salidas')) or x.endswith(('.csv', '.parquet'))]


def _pantalla(monkeypatch, query=None, **falso):
    pytest.importorskip('streamlit')
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    f = GcloudFalso(**falso).instalar(monkeypatch)
    monkeypatch.setattr(gcp, 'NUBE', True)
    monkeypatch.setenv('CHURN_CLAVE', 'la-clave-del-link')
    st.cache_data.clear()
    at = AppTest.from_file(str(RAIZ / 'app' / 'app.py'), default_timeout=30)
    for k, v in (query or {}).items():
        at.query_params[k] = v
    return at.run(), f


def test_nube_sin_clave_no_muestra_nada(monkeypatch):
    for query in ({}, {'clave': 'otra'}):
        at, f = _pantalla(monkeypatch, query)
        html = ' '.join(m.value for m in at.markdown)
        assert 'data-acceso="denegado"' in html and not at.button and not at.radio
        assert f.gc_cmds == [] and f.ssh_cmds == []           # ni siquiera consulta la VM o el registro


def test_nube_con_clave_usa_la_subida_directa(monkeypatch):
    at, f = _pantalla(monkeypatch, {'clave': 'la-clave-del-link'})
    assert not at.exception
    html = ' '.join(m.value for m in at.markdown)
    assert 'data-modo="ensayo"' in html and not at.get('file_uploader')            # sin el límite de 32 MB
    procesar = next(b for b in at.button if b.label == 'Procesar en ENSAYO')
    assert procesar.disabled                                                         # todavía no subió nada


def test_candado_un_mes_a_la_vez(monkeypatch):
    operacion.CANDADO.acquire()
    try:
        at, _ = _pantalla(monkeypatch, {'clave': 'la-clave-del-link'})
        assert next(b for b in at.button if b.label == 'Procesar en ENSAYO').disabled
        assert next(b for b in at.button if b.label == 'Reiniciar ensayo').disabled
        assert any('procesándose' in i.value for i in at.info)
    finally:
        operacion.CANDADO.release()
