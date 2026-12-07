"""El entorno de ensayo nunca escribe ni borra nada del estado de producción.

Se reemplaza gcloud por una función que anota cada comando: no se conecta a nada.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from ayudas_gcp import RAIZ, GcloudFalso, es_produccion, escrituras, gcp


@pytest.fixture
def comandos(monkeypatch, tmp_path):
    """Anota los comandos de gcloud y de ssh en lugar de correrlos. Las salidas bajan a tmp_path."""
    monkeypatch.setattr(gcp, 'RAIZ', tmp_path)
    f = GcloudFalso(estado_vm='RUNNING', registros=[
        {'ultimo_mes': 202006, 'procesados': {'202006': {'estado': 'roto'}}, 'rechazos': {}}]).instalar(monkeypatch)
    return {'gc': f.gc_cmds, 'ssh': f.ssh_cmds}


def test_reiniciar_y_borrar_ensayo_no_tocan_produccion(comandos, monkeypatch):
    monkeypatch.setattr(gcp, '_vm_encendida', lambda: True)
    gcp.reiniciar_ensayo(argparse.Namespace())
    gcp.borrar_ensayo(argparse.Namespace())
    destinos = escrituras(comandos['gc'])
    assert destinos and not [d for d in destinos if es_produccion(d)]
    # copia todo el estado necesario desde producción (que solo se lee)
    copias = [c for c in comandos['gc'] if c[:2] == ['storage', 'rsync']]
    assert sorted(c[2] for c in copias) == sorted(f'{gcp.BUCKET}/{x}' for x in gcp.COPIA_ENSAYO)
    assert all(c[3] == f'{gcp.BUCKET}/ensayo/{c[2].rsplit("/", 1)[1]}' for c in copias)
    assert comandos['ssh'] == ['rm -rf $HOME/datos_ensayo']
    # constancia del reinicio, dentro de ensayo/, con lo que había antes
    (cp,) = [c for c in comandos['gc'] if c[:2] == ['storage', 'cp']]
    assert cp[-1] == f'{gcp.BUCKET}/ensayo/REINICIO.json'
    constancia = json.loads(Path(cp[2]).read_text(encoding='utf-8'))
    assert constancia['origen'] == 'línea de comandos' and constancia['antes']['ultimo_mes'] == 202006
    assert constancia['antes']['procesados'] == ['202006'] and constancia['ts'].endswith('Z')


def test_meses_que_se_pierden_al_reiniciar():
    prod = {'ultimo_mes': 202006, 'procesados': {'202006': {'estado': 'roto'}}}
    ens = {'ultimo_mes': 202008, 'procesados': {'202006': {'estado': 'roto'}, '202007': {'estado': 'ok'},
                                                 '202008': {'estado': 'alerta'}}}
    assert gcp.meses_solo_en_ensayo(ens, prod) == [('202007', 'ok'), ('202008', 'alerta')]
    assert gcp.meses_solo_en_ensayo(prod, prod) == [] and gcp.meses_solo_en_ensayo(None, prod) == []


def test_comandos_con_ensayo_usan_el_prefijo(comandos, tmp_path, monkeypatch, capsys):
    archivo = tmp_path / '202007.csv'
    archivo.write_text('numero_de_cliente\n1\n', encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    e = argparse.Namespace(ensayo=True, archivo=str(archivo), mes='202007')
    gcp.subir_input(e)
    gcp.bajar_salida(e)
    gcp.estado(e)
    gcp.link_reporte(e)
    with pytest.raises(SystemExit):
        gcp.correr(e)
    gc = comandos['gc']
    assert gc[0][-1] == f'{gcp.BUCKET}/ensayo/input/202007.csv'
    assert gc[1][2] == f'{gcp.BUCKET}/ensayo/output/churn_202007.csv' and gc[1][3] == str(tmp_path / 'salidas_ensayo')
    assert [c for c in gc if c[:2] == ['storage', 'cat']][0][2] == f'{gcp.BUCKET}/ensayo/produccion/registro.json'
    assert not [d for d in escrituras(gc) if es_produccion(d)]
    salida = capsys.readouterr().out
    assert f'{gcp.G["bucket_reporte"]}/ensayo/reporte.html' in salida and 'ENSAYO: último mes procesado 202006' in salida
    (comando,) = comandos['ssh']
    assert f'CHURN_BUCKET={gcp.BUCKET}/ensayo ' in comando and f'CHURN_REPORTE={gcp.REPORTE}/ensayo ' in comando
    assert 'CHURN_DATOS=$HOME/datos_ensayo ' in comando
    assert comando.startswith('rm -rf $HOME/datos_ensayo; ') and comando.count('rm ') == 1


def test_comandos_sin_ensayo_siguen_igual(comandos, capsys):
    p = argparse.Namespace(ensayo=False, archivo=__file__, mes='202007')
    with pytest.raises(SystemExit):
        gcp.correr(p)
    assert comandos['ssh'] == [f'bash {gcp.DIR_REPO}/produccion/correr.sh']
    gcp.link_reporte(p)
    assert capsys.readouterr().out.strip().endswith(f'{gcp.G["bucket_reporte"]}/reporte.html')


@pytest.mark.parametrize('url', ['gs://x/historia', 'BUCKET/produccion/registro.json', 'BUCKET/ensayo',
                                 'BUCKET/ensayo_otro/a', 'REPORTE/reporte.html', 'BUCKET/**'])
def test_proteccion_rechaza_todo_lo_que_no_es_ensayo(url):
    url = url.replace('BUCKET', gcp.BUCKET).replace('REPORTE', gcp.REPORTE)
    with pytest.raises(SystemExit, match='PROTECCIÓN'):
        gcp.solo_ensayo(url)
    assert gcp.solo_ensayo(f'{gcp.BUCKET}/ensayo/historia') and gcp.solo_ensayo(f'{gcp.REPORTE}/ensayo/**')


def test_clave_del_host_por_la_api_y_flag_de_plink(monkeypatch):
    """En Windows, plink recibe la huella de la clave (leída por la API): no pregunta al cambiar la IP."""
    import json
    blob = b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20' + bytes(range(32))
    esperado = 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')
    atributos = json.dumps([{'namespace': 'hostkeys', 'key': 'ssh-rsa', 'value': 'AAAAB3Nza'},
                            {'namespace': 'hostkeys', 'key': 'ssh-ed25519',
                             'value': base64.b64encode(blob).decode() + '\nbasura'}])
    llamadas = []

    def gc(*args, **_):
        llamadas.append(list(args))
        return SimpleNamespace(returncode=0, stdout=atributos if 'get-guest-attributes' in args else '')
    monkeypatch.setattr(gcp, 'gc', gc)
    assert gcp.huella_host() == esperado

    monkeypatch.setattr(gcp, 'WINDOWS', True)
    gcp.ssh('ls')
    assert f'--ssh-flag=-hostkey {esperado}' in llamadas[-1] and '--command=ls' in llamadas[-1]
    monkeypatch.setattr(gcp, 'WINDOWS', False)            # Linux / Cloud Shell: OpenSSH, sin flag
    gcp.ssh('ls')
    assert not [x for x in llamadas[-1] if x.startswith('--ssh-flag')]

    for malo in ('[]', '[{"namespace": "hostkeys", "key": "ssh-ed25519", "value": "no es base64!!"}]', 'no json'):
        monkeypatch.setattr(gcp, 'gc', lambda *a, m=malo, **k: SimpleNamespace(returncode=0, stdout=m))
        assert gcp.huella_host() is None


def test_script_de_arranque_publica_solo_la_clave_publica(monkeypatch):
    llamadas = []
    monkeypatch.setattr(gcp, 'gc', lambda *a, **k: llamadas.append(list(a)))
    gcp.publicar_clave_host()
    (cmd,) = llamadas
    assert cmd[:3] == ['compute', 'instances', 'add-metadata'] and '--metadata=enable-guest-attributes=TRUE' in cmd
    script = Path(next(x for x in cmd if x.startswith('--metadata-from-file=startup-script=')).split('=', 2)[2])
    texto = script.read_text(encoding='utf-8')
    assert script.exists() and 'ssh_host_ed25519_key.pub' in texto and 'guest-attributes/hostkeys/ssh-ed25519' in texto
    assert '_key ' not in texto and not texto.rstrip().endswith('_key')     # nunca la clave privada


def test_produccion_no_baja_ni_sube_el_ensayo():
    texto = (RAIZ / 'produccion' / 'correr.sh').read_text(encoding='utf-8')
    assert "EXCLUIR='^(crudo|prueba_corrupta|ensayo)/'" in texto
    assert texto.count('--exclude="$EXCLUIR"') == 2


def _bash() -> str | None:
    for candidato in (r'C:\Program Files\Git\bin\bash.exe', '/bin/bash', '/usr/bin/bash'):
        if Path(candidato).exists():
            return candidato
    return None


def _posix(p: Path) -> str:
    """Ruta para bash: /c/... en Git Bash de Windows, la misma en Linux."""
    s = p.as_posix()
    return f'/{s[0].lower()}{s[2:]}' if sys.platform == 'win32' and s[1:2] == ':' else s


@pytest.mark.skipif(_bash() is None, reason='no hay bash')
def test_correr_sh_en_ensayo_solo_usa_el_prefijo(tmp_path):
    """Corre produccion/correr.sh de verdad, con un gcloud falso que anota sus argumentos."""
    binario = tmp_path / 'bin'
    binario.mkdir()
    (binario / 'gcloud').write_bytes(b'#!/usr/bin/env bash\necho "$@" >> "$LOG_GCLOUD"\nexit 0\n')
    log = tmp_path / 'gcloud.log'
    datos = tmp_path / 'datos_ensayo'
    env = {**os.environ, 'LOG_GCLOUD': log.as_posix(), 'CHURN_DATOS': str(datos),
           'CHURN_PYTHON': Path(sys.executable).as_posix(),
           'CHURN_BUCKET': f'{gcp.BUCKET}/ensayo', 'CHURN_REPORTE': f'{gcp.REPORTE}/ensayo'}
    script = f'chmod +x "{_posix(binario)}/gcloud"; export PATH="{_posix(binario)}:$PATH"; ' \
             f'bash "{_posix(RAIZ / "produccion" / "correr.sh")}"'
    r = subprocess.run([_bash(), '-c', script], env=env, capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stdout + r.stderr
    lineas = log.read_text(encoding='utf-8').splitlines()
    urls = [x for linea in lineas for x in linea.split() if x.startswith('gs://')]
    assert len(lineas) == 3 and urls                       # baja, sube y publica el reporte
    assert not [u for u in urls if es_produccion(u)], lineas
    assert all('--exclude=^(crudo|prueba_corrupta|ensayo)/' in x for x in lineas if 'rsync' in x)
    assert (datos / 'reporte' / 'reporte.html').exists()   # procesó (nada) en la carpeta del ensayo
    shutil.rmtree(datos)


def _reporte_falso(monkeypatch, tmp_path, series='mes,estado\n202006,roto\n'):
    """gcloud falso: el reporte del bucket y una salida de producción con dos clientes."""
    copiados = []
    archivos = {'reporte.html': '<html><body><h1>Seguimiento</h1><p>4.276 envíos</p></body></html>',
                'series.csv': series, 'medicion.csv': 'mes,estrategia,ganancia\n202004,E2,183507500\n',
                'curvas.csv': 'origen,mes,estrategia,fraccion,ganancia\nproduccion,202004,E2,0.028,183507500\n',
                'alertas.csv': 'mes,codigo\n202006,variables_rotas\n'}
    registro = {'ultimo_mes': 202006, 'procesados': {'202006': {'estado': 'roto'}}, 'rechazos': {}}

    def gc(*args, **_):
        args = list(args)
        if args[:2] == ['storage', 'cp']:
            copiados.append(args[2])
            Path(args[3]).write_text(archivos[args[2].rsplit('/', 1)[1]], encoding='utf-8')
            return SimpleNamespace(returncode=0, stdout='')
        if args[:2] == ['storage', 'cat'] and args[2].endswith('registro.json'):
            return SimpleNamespace(returncode=0, stdout=json.dumps(registro))
        if args[:2] == ['storage', 'cat'] and args[2].endswith('output/churn_202006.csv'):
            return SimpleNamespace(returncode=0, stdout='numero_de_cliente,probabilidad\n12159854,0.1\n48000000,0.2\n')
        return SimpleNamespace(returncode=0, stdout='')
    monkeypatch.setattr(gcp, 'gc', gc)
    monkeypatch.setattr(gcp, 'RAIZ', tmp_path)
    return copiados


def test_copiar_reporte_al_repo_solo_produccion_y_agregados(monkeypatch, tmp_path):
    copiados = _reporte_falso(monkeypatch, tmp_path)
    gcp.copiar_reporte_al_repo()
    assert copiados == [f'{gcp.REPORTE}/{a}' for a in gcp.ARCHIVOS_REPORTE]     # producción, nunca ensayo/
    destino = tmp_path / 'docs' / 'reporte'
    assert sorted(p.name for p in destino.iterdir()) == sorted(gcp.ARCHIVOS_REPORTE)
    html = (destino / 'reporte.html').read_text(encoding='utf-8')
    assert html.startswith('<html><body><p') and 'último mes procesado 202006' in html
    assert 'El reporte vivo se actualiza en cada corrida.' in html


@pytest.mark.parametrize('series, motivo', [('mes,numero_de_cliente\n202006,12159854\n', 'columna'),
                                            ('mes,detalle\n202006,cliente 48000000\n', 'ids de clientes')])
def test_copiar_reporte_al_repo_no_copia_datos_de_clientes(monkeypatch, tmp_path, series, motivo):
    _reporte_falso(monkeypatch, tmp_path, series=series)
    with pytest.raises(SystemExit, match=motivo):
        gcp.copiar_reporte_al_repo()
    assert not (tmp_path / 'docs' / 'reporte').exists()                        # no se copió nada
