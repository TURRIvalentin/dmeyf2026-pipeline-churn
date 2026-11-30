"""La app (app/): el flujo de procesar, la interpretación del resultado y la pantalla.

gcloud está reemplazado por GcloudFalso: nada se conecta a la nube.
"""
import json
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


def test_stepper_sigue_las_etapas():
    import estilo
    pend = {k: 'pendiente' for k in operacion.ETAPAS}
    p = estilo.estado_pasos(pend)
    assert all(v == ('', '') for v in p.values())
    p = estilo.estado_pasos({**pend, 'vm': 'ya estaba prendida', 'codigo': 'ok', 'subir': 'ok', 'bajando': 'ok',
                             'procesando': 'en curso'})
    assert p['vm'] == ('done', 'ya estaba prendida') and p['procesar'] == ('cur', 'procesando el mes')
    assert p['salida'] == ('', '') and p['reporte'] == ('', '')
    fin = {**pend, 'vm': 'ok', 'codigo': 'ok', 'subir': 'ok', 'salida': 'ok'}
    assert all(v[0] == 'done' for v in estilo.estado_pasos(fin, 'alerta', terminado=True).values())
    rech = estilo.estado_pasos({**pend, 'vm': 'ok', 'codigo': 'ok', 'subir': 'ok', 'procesando': 'rechazado'},
                               'rechazado', terminado=True)
    assert rech['procesar'][0] == 'rech' and rech['salida'] == ('', '') and rech['reporte'][0] == 'done'
    assert estilo.estado_pasos(pend, 'en espera', terminado=True)['procesar'][0] == 'wait'
    html = estilo.stepper(rech)
    assert html.count('class="cp-paso') == 6 and 'data-clase="rech"' in html


def test_colores_semanticos_son_los_del_reporte():
    import estilo

    from churn import paleta, reporte
    assert reporte.COLOR['verde'] == estilo.color_estado('ok') == paleta.VERDE
    assert reporte.COLOR['amarillo'] == estilo.color_estado('alerta')
    assert reporte.COLOR['rojo'] == estilo.color_estado('roto')
    assert estilo.color_estado('rechazado') == paleta.GRIS and estilo.color_estado('en espera') == paleta.AZUL
    assert reporte.SERIE == paleta.SERIES


def test_tarjeta_y_cronometro():
    import estilo
    r = operacion.Resultado(archivo='<x>.csv', ensayo=False, estado='rechazado', motivo='nombre <inválido>')
    html = estilo.tarjeta_resultado(r, 'Este proceso', 'E2')
    assert '&lt;x&gt;.csv' in html and 'nombre &lt;inválido&gt;' in html and '>producción<' in html   # escapado
    assert f'--cp-e:{estilo.color_estado("rechazado")}' in html
    assert estilo.cronometro(13 * 60).count(estilo.paleta.AMBAR) == 1
    assert 'LÍMITE EXCEDIDO' in estilo.cronometro(16 * 60)
    a = estilo.alerta_clara({'nivel': 'alerta', 'codigo': 'separador', 'detalle': "';'", 'accion': 'se leyó'})
    assert 'otro separador' in a and 'Qué hizo el pipeline: se leyó' in a


def test_leer_estado_con_comodines(monkeypatch):
    f = GcloudFalso(registros=[CON_HISTORIA], textos={'meses/*/resumen.json': RESUMENES,
                                                      'meses/*/medicion.json': MEDICIONES}).instalar(monkeypatch)
    estado = operacion.leer_estado(ensayo=True)
    assert list(estado['series'].mes) == [202001, 202002, 202003] and estado['resumen']['mes'] == 202003
    assert list(estado['series'].minutos.round(1)) == [5.5, 5.0, 5.4]
    assert set(estado['medicion'].estrategia) == {'E1', 'E2', 'E3', 'E4'}
    leidos = [c[2] for c in f.gc_cmds if c[:2] == ['storage', 'cat']]
    assert all(x.startswith(f'{gcp.BUCKET}/ensayo/') for x in leidos) and not escrituras(f.gc_cmds)
    vacio = GcloudFalso(registros=[ANTES]).instalar(monkeypatch)
    assert operacion.leer_estado(ensayo=False)['series'] is None and vacio.gc_cmds


def test_kpis_salen_del_estado():
    import io

    import pandas as pd
    estado = {'registro': {'ultimo_mes': 202002, 'procesados': {'202002': {'estado': 'alerta'}}},
              'series': pd.read_csv(io.StringIO('mes,estrategia,minutos\n202001,E2,5.5\n202002,E2,5.0\n')),
              'medicion': pd.read_csv(io.StringIO('mes,estrategia,ganancia\n202001,E2,100\n202001,E1,90\n')),
              'resumen': None}
    k = operacion.kpis(estado, 'E2')
    assert (k['ultimo_mes'], k['estado'], k['estrategia'], k['ganancia_oficial'], k['meses_medidos'],
            k['minutos']) == (202002, 'alerta', 'E2', 100.0, 1, 5.0)
    vacio = operacion.kpis({'registro': None, 'series': None, 'medicion': None, 'resumen': None}, 'E2')
    assert vacio['ultimo_mes'] is None and vacio['ganancia_oficial'] is None


CON_HISTORIA = {'ultimo_mes': 202003, 'rechazos': {},
                'procesados': {'202001': {'estado': 'ok', 'sha256': 'a'}, '202002': {'estado': 'alerta', 'sha256': 'b'},
                               '202003': {'estado': 'roto', 'sha256': 'c'}}}
RESUMEN = {'mes': 202003, 'archivo': '202003.csv', 'estado': 'roto', 'estrategia': 'E4', 'enviados': 4153,
           'clientes': 148313, 'motivo': 'mes roto: estrategia de respaldo', 'tiempos': {'total_segundos': 324.0},
           'alertas': [{'nivel': 'roto', 'codigo': 'variables_rotas', 'detalle': '33 variables rotas',
                        'accion': 'mes roto: estrategia de respaldo'}]}
# gcloud storage cat con comodín devuelve los JSON uno detrás del otro
RESUMENES = '\n'.join(json.dumps(r) for r in (
    {'mes': 202001, 'estado': 'ok', 'estrategia': 'E2', 'tiempos': {'total_segundos': 330.0}},
    {'mes': 202002, 'estado': 'alerta', 'estrategia': 'E2', 'tiempos': {'total_segundos': 300.0}}, RESUMEN))
MEDICIONES = json.dumps({'mes': 202001, 'usada': 'E2', 'filas': [
    {'estrategia': n, 'ganancia': g} for n, g in (('E1', 265045000), ('E2', 267245000), ('E3', 261745000),
                                                   ('E4', 266145000))]})


def _pantalla(monkeypatch, **falso):
    pytest.importorskip('streamlit')
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    GcloudFalso(**falso).instalar(monkeypatch)
    st.cache_data.clear()
    return AppTest.from_file(str(RAIZ / 'app' / 'app.py'), default_timeout=30).run()


@pytest.fixture
def pantalla(monkeypatch):
    return _pantalla(monkeypatch, estado_vm='TERMINATED', registros=[ANTES])


def _textos(at) -> str:
    return ' '.join(str(m.value) for m in at.markdown)


def test_pantalla_arranca_en_ensayo(pantalla):
    at = pantalla
    assert not at.exception
    html = _textos(at)
    assert 'data-modo="ensayo"' in html and '<small>modo</small>ENSAYO' in html and at.radio[0].value == 'Ensayo'
    assert 'data-vm="TERMINATED"' in html and 'VM apagada' in html
    assert '--cp-acento:#2a78d6' in html and '<div class="cp-aviso-prod">' not in html   # acento azul, sin aviso
    assert any(b.label == 'Reiniciar ensayo' for b in at.button)
    assert any(b.label == 'Procesar en ENSAYO' for b in at.button)
    assert 'data-paso="vm" data-clase="pendiente"' in html                         # stepper en reposo
    assert '00:00<small> / 15:00</small>' in html


def test_pantalla_produccion_pide_confirmacion(pantalla):
    at = pantalla
    at.radio[0].set_value('Producción').run()
    assert 'data-modo="ensayo"' in _textos(at)                    # todavía no cambió
    confirmar = next(b for b in at.button if b.label.startswith('Confirmar'))
    assert confirmar.disabled
    at.text_input[0].input('produccion').run()                   # tiene que ser exacto
    assert next(b for b in at.button if b.label.startswith('Confirmar')).disabled
    at.text_input[0].input('PRODUCCION').run()
    next(b for b in at.button if b.label.startswith('Confirmar')).click().run()
    html = _textos(at)
    assert 'data-modo="produccion"' in html and '<small>modo</small>PRODUCCIÓN' in html
    assert '--cp-acento:#cf222e' in html and '<div class="cp-aviso-prod">' in html   # acento rojo y aviso
    assert not any(b.label == 'Reiniciar ensayo' for b in at.button)
    assert any(b.label == 'Procesar en PRODUCCIÓN' for b in at.button)


def test_reiniciar_ensayo_pide_confirmacion_de_un_solo_uso(monkeypatch):
    """Regresión del 29/11: la confirmación quedaba armada después de un reinicio y un solo clic en el
    botón borraba un simulacro en curso (202007 procesado en el ensayo)."""
    ensayo = {'ultimo_mes': 202007, 'rechazos': {}, 'procesados': {
        '202006': {'estado': 'roto', 'sha256': 'x'}, '202007': {'estado': 'ok', 'sha256': 'y'}}}
    at = _pantalla(monkeypatch, estado_vm='TERMINATED', registros=[ensayo], registro_produccion=ANTES)
    f = sys.modules['gcp'].gc.__self__                               # el GcloudFalso instalado
    boton = lambda: next(b for b in at.button if b.label == 'Reiniciar ensayo')  # noqa: E731
    assert any('202007 (ok)' in w.value for w in at.warning)          # avisa qué se pierde
    assert boton().disabled
    entrada = next(t for t in at.text_input if 'REINICIAR' in t.label)
    entrada.input('reiniciar').run()
    assert boton().disabled                                           # tiene que ser exacto
    next(t for t in at.text_input if 'REINICIAR' in t.label).input('REINICIAR').run()
    assert not boton().disabled
    boton().click().run()
    assert not at.exception
    assert any(c[:2] == ['storage', 'rm'] for c in f.gc_cmds)         # reinició una vez
    assert next(t for t in at.text_input if 'REINICIAR' in t.label).value == ''
    assert boton().disabled                                           # y la confirmación no quedó armada
    n = len(f.gc_cmds)
    boton().click().run()                                             # un clic suelto no hace nada
    assert not any(c[:2] == ['storage', 'rm'] for c in f.gc_cmds[n:])
    cp = [c for c in f.gc_cmds if c[:2] == ['storage', 'cp'] and c[-1].endswith('ensayo/REINICIO.json')]
    assert cp and json.loads(open(cp[0][2], encoding='utf-8').read())['origen'] == 'app local'


def test_pantalla_con_historia(monkeypatch):
    at = _pantalla(monkeypatch, estado_vm='RUNNING', registros=[CON_HISTORIA],
                   textos={'meses/*/resumen.json': RESUMENES, 'meses/*/medicion.json': MEDICIONES})
    assert not at.exception
    html = _textos(at)
    assert 'VM prendida' in html and '~0,34 USD por hora' in html
    kpis = html.split('class="cp-kpis"')[1].split('class="cp-seccion"')[0]
    assert '202003' in kpis and 'ROTO' in kpis and '>E4<' in kpis and '$267,2M' in kpis and '5,4 min' in kpis
    assert all(f'data-mes="{m}" data-estado="{e}"' in html for m, e in
               (('202001', 'ok'), ('202002', 'alerta'), ('202003', 'roto')))
    assert 'data-estado="roto"' in html and 'Llegaron variables rotas' in html     # tarjeta del último mes
    assert len(at.get('vega_lite_chart')) == 2                                     # ganancia y tiempos
