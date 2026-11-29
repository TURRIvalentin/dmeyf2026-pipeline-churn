"""La app (app/): el flujo de procesar, la interpretación del resultado y la pantalla.

gcloud está reemplazado por GcloudFalso: nada se conecta a la nube.
"""
import sys

import pytest
from ayudas_gcp import RAIZ, GcloudFalso, es_produccion, escrituras, gcp

sys.path.insert(0, str(RAIZ / 'app'))
import operacion  # noqa: E402

from churn.archivos import sha256  # noqa: E402

ANTES = {'ultimo_mes': 202006, 'procesados': {'202006': {'estado': 'roto', 'sha256': 'x'}}, 'rechazos': {}}


def _archivo(tmp_path, nombre='202007.csv'):
    ruta = tmp_path / nombre
    ruta.write_text('numero_de_cliente,foto_mes\n1,202007\n', encoding='utf-8')
    return ruta


def test_procesar_en_ensayo_no_toca_produccion(tmp_path, monkeypatch):
    monkeypatch.setattr(gcp, 'RAIZ', tmp_path)
    ruta = _archivo(tmp_path)
    despues = {**ANTES, 'ultimo_mes': 202007,
               'procesados': {**ANTES['procesados'], '202007': {'estado': 'alerta', 'sha256': sha256(ruta)}}}
    resumen = {'estrategia': 'E2', 'enviados': 4334, 'clientes': 154772, 'motivo': 'oficial',
               'alertas': [{'nivel': 'alerta', 'codigo': 'variables_rotas', 'detalle': 'x', 'accion': 'y'},
                           {'nivel': 'info', 'codigo': 'z', 'detalle': '', 'accion': ''}]}
    f = GcloudFalso(estado_vm='TERMINATED', registros=[ANTES, despues], resumen=resumen).instalar(monkeypatch)
    eventos = []
    r = operacion.procesar(ruta, ensayo=True, evento=lambda t, v: eventos.append((t, v)))

    # nunca escribe en producción y el pipeline corre con el entorno de ensayo
    assert not [d for d in escrituras(f.gc_cmds) if es_produccion(d)]
    assert [c for c in f.gc_cmds if c[:2] == ['storage', 'cp']][0][-1] == f'{gcp.BUCKET}/ensayo/input/202007.csv'
    assert f.ssh_cmds[-1] == gcp.comando_correr(True) and 'CHURN_BUCKET=' in f.ssh_cmds[-1]
    assert all(c[2].startswith(f'{gcp.BUCKET}/ensayo/') for c in f.gc_cmds if c[:2] == ['storage', 'cat'])
    # prendió la VM, actualizó el código y bajó la salida del ensayo
    assert ['compute', 'instances', 'start'] == f.gc_cmds[1][:3] and f'git -C {gcp.DIR_REPO} pull --ff-only' in f.ssh_cmds
    assert r.salida_local == tmp_path / 'salidas_ensayo' / 'churn_202007.csv'
    # resultado
    assert (r.estado, r.mes, r.estrategia, r.enviados, r.ensayo) == ('alerta', 202007, 'E2', 4334, True)
    assert [a['codigo'] for a in r.alertas] == ['variables_rotas'] and r.segundos is not None
    etapas = [v for t, v in eventos if t == 'etapa']
    assert ('vm', 'ok') in etapas and ('subir', 'ok') in etapas and ('salida', 'ok') in etapas
    assert any(t == 'cronometro' for t, _ in eventos)
    assert gcp.salida is print                                  # deja la salida como estaba


def test_produccion_pide_confirmacion_explicita(tmp_path, monkeypatch):
    f = GcloudFalso().instalar(monkeypatch)
    with pytest.raises(PermissionError):
        operacion.procesar(_archivo(tmp_path), ensayo=False, evento=lambda *_: None)
    assert f.gc_cmds == [] and f.ssh_cmds == []                 # no llegó a tocar nada


def test_ensayo_sin_preparar_no_sube_nada(tmp_path, monkeypatch):
    monkeypatch.setattr(gcp, 'leer_json_bucket', lambda *_: None)
    f = GcloudFalso(estado_vm='RUNNING').instalar(monkeypatch)
    with pytest.raises(RuntimeError, match='Reiniciar ensayo'):
        operacion.procesar(_archivo(tmp_path), ensayo=True, evento=lambda *_: None)
    assert not [c for c in f.gc_cmds if c[:2] == ['storage', 'cp']]


def test_interpretar():
    sha = 'abc'
    proc = {'procesados': {'202007': {'estado': 'ok', 'sha256': sha}}, 'rechazos': {}}
    assert operacion.interpretar('202007.csv', sha, ANTES, proc, [], 0).estado == 'ok'
    assert operacion.interpretar('202007.csv', sha, proc, proc, [], 0).estado == 'sin cambios'
    rech = {**ANTES, 'rechazos': {'202008 (1).csv': {'sha256': sha, 'motivo': 'nombre inválido'}}}
    r = operacion.interpretar('202008 (1).csv', sha, ANTES, rech, [], 3)
    assert (r.estado, r.motivo) == ('rechazado', 'nombre inválido')
    r = operacion.interpretar('202009.csv', sha, ANTES, ANTES, ['Esperan su turno (falta 202007): 202009.csv'], 0)
    assert r.estado == 'en espera' and '202007' in r.motivo
    assert operacion.interpretar('202007.csv', sha, ANTES, ANTES, ['$ gcloud x', 'algo raro'], 4).motivo == 'algo raro'


def test_etapas_de_la_corrida():
    assert operacion.etapa_de_linea('== bajando el estado de gs://b') == 'bajando'
    assert operacion.etapa_de_linea('Procesando 202007.csv...') == 'procesando'
    assert operacion.etapa_de_linea('== subiendo resultados') == 'subiendo'
    assert operacion.etapa_de_linea('cualquier otra cosa') is None


def test_guardar_subida_no_sale_de_su_carpeta(tmp_path, monkeypatch):
    monkeypatch.setattr(operacion, 'CARPETA_SUBIDAS', tmp_path / 'subidas')
    ruta = operacion.guardar_subida('../../otra/202007.csv', b'x')
    assert ruta == tmp_path / 'subidas' / '202007.csv' and ruta.read_bytes() == b'x'


def test_meses_del_registro():
    reg = {'procesados': {'201912': {'estado': 'ok'}, '202007': {'estado': 'alerta', 'ts': '2026-12-01T10:00:00'}},
           'rechazos': {'mal.csv': {'motivo': 'nombre'}}}
    filas = operacion.meses_del_registro(reg)
    assert [f['mes / archivo'] for f in filas] == ['202007', '201912', 'mal.csv']
    assert filas[0]['cuándo (UTC)'] == '2026-12-01 10:00' and 'rechazado' in filas[-1]['estado']


@pytest.fixture
def pantalla(monkeypatch):
    pytest.importorskip('streamlit')
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    GcloudFalso(estado_vm='TERMINATED', registros=[ANTES]).instalar(monkeypatch)
    st.cache_data.clear()
    at = AppTest.from_file(str(RAIZ / 'app' / 'app.py'), default_timeout=30)
    return at.run()


def _textos(at) -> str:
    return ' '.join(str(m.value) for m in at.markdown)


def test_pantalla_arranca_en_ensayo(pantalla):
    at = pantalla
    assert not at.exception
    assert 'MODO ENSAYO' in _textos(at) and at.radio[0].value == 'Ensayo'
    assert any(b.label == 'Reiniciar ensayo' for b in at.button)
    assert any(b.label == 'Procesar en ENSAYO' for b in at.button)
    assert [m.value for m in at.metric if m.label == 'Estado de la VM'] == ['TERMINATED']


def test_pantalla_produccion_pide_confirmacion(pantalla):
    at = pantalla
    at.radio[0].set_value('Producción').run()
    assert 'MODO ENSAYO' in _textos(at)                          # todavía no cambió
    confirmar = next(b for b in at.button if b.label.startswith('Confirmar'))
    assert confirmar.disabled
    at.text_input[0].input('produccion').run()                   # tiene que ser exacto
    assert next(b for b in at.button if b.label.startswith('Confirmar')).disabled
    at.text_input[0].input('PRODUCCION').run()
    next(b for b in at.button if b.label.startswith('Confirmar')).click().run()
    assert 'MODO PRODUCCIÓN' in _textos(at)
    assert not any(b.label == 'Reiniciar ensayo' for b in at.button)
    assert any(b.label == 'Procesar en PRODUCCIÓN' for b in at.button)
