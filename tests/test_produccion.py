"""Producción de punta a punta con datos sintéticos: arma un catálogo chico con el código real del
entrenamiento y procesa meses, incluidos archivos inválidos, meses rotos y fallas."""
import copy
import shutil

import numpy as np
import pandas as pd
import pytest
from ayudas import VARIABLES, escribir, mes_sintetico

from churn import archivos, calidad, catalogo, config, estrategias, meses, produccion, target
from churn.conjunto import Historia


def _poblacion(rng, desde=201901, hasta=202006, n=800):
    """Clientes por mes: cada mes se va ~3% y entran clientes nuevos."""
    activos, siguiente, out = list(range(1, n + 1)), n + 1, {}
    for m in meses.rango(desde, hasta):
        out[m] = sorted(activos)
        activos = [c for c in activos if rng.random() > 0.03] + list(range(siguiente, siguiente + 25))
        siguiente += 25
    return out


@pytest.fixture(scope='module')
def plantilla(tmp_path_factory):
    base = tmp_path_factory.mktemp('plantilla')
    rutas = config.rutas(base)
    cfg = copy.deepcopy(config.CFG)
    cfg['modelo'].update(semillas=[11, 22], fraccion_continua=1.0)
    cfg['produccion'].update(e2_semillas=2, e2_meses=4, e2_meses_minimos=3)
    poblacion = _poblacion(np.random.default_rng(0))
    datos = {m: mes_sintetico(m, ids) for m, ids in poblacion.items()}
    m2019 = meses.rango(201901, 201912)
    for m in m2019:
        archivos.guardar_parquet(datos[m], rutas.historia / f'{m}.parquet')
        siguientes = [poblacion.get(meses.sumar(m, k)) if meses.sumar(m, k) <= 201912 else None for k in (1, 2)]
        clase = target.clase_ternaria(np.array(poblacion[m]), *[None if s is None else np.array(s) for s in siguientes])
        archivos.guardar_parquet(pd.DataFrame({'numero_de_cliente': poblacion[m], 'clase_ternaria': clase}),
                                 rutas.target / f'{m}.parquet')
    ref = calidad.referencia({m: calidad.perfil(datos[m], VARIABLES) for m in m2019}, cfg['calidad'])
    hist = Historia(rutas.historia, rutas.target, VARIABLES, {})
    bo = {'hiperparametros': {'num_leaves': 4, 'learning_rate': 0.1, 'min_data_in_leaf': 5, 'feature_fraction': 1.0,
                              'bagging_fraction': 1.0}, 'arboles': 5}
    catalogo.construir(rutas.catalogo, hist, cfg, bo, {'corte': 0.1, 'test_auc_ensamble': 0.6},
                       meses.rango(201901, 201910), 201912, ref, extra={'definicion': {'rotas': {}}})
    return base, cfg, datos


@pytest.fixture
def mundo(plantilla, tmp_path):
    base, cfg, datos = plantilla
    shutil.copytree(base, tmp_path / 'datos')
    return config.rutas(tmp_path / 'datos'), copy.deepcopy(cfg), datos


def correr(rutas, cfg):
    mensajes = []
    codigo = produccion.procesar_pendientes(rutas, cfg, salida=mensajes.append)
    return codigo, mensajes


def test_ultimo_mes_del_encabezado():
    from churn.reporte import ultimo_mes_procesado
    # el reporte del mes en curso se genera antes de marcarlo en el registro
    assert ultimo_mes_procesado({'ultimo_mes': 202008}, [202007, 202008, 202009]) == 202009
    assert ultimo_mes_procesado({'ultimo_mes': 202009}, [202008]) == 202009   # p. ej. después de un rechazo
    assert ultimo_mes_procesado({}, []) == '—'


def test_secuencia_normal(mundo):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    escribir(datos[202001], rutas.input / '202001.csv')
    assert correr(rutas, cfg)[0] == 0
    salida = pd.read_csv(rutas.output / 'churn_202001.csv')
    assert list(salida.columns[:3]) == ['numero_de_cliente', 'probabilidad', 'enviar']
    assert len(salida) == len(datos[202001]) and salida.numero_de_cliente.is_unique
    assert salida.enviar.sum() == round(0.1 * len(salida)) and salida.probabilidad.between(0, 1).all()
    assert set(salida.estrategia) == {'E2'}
    nuevos = set(datos[202001].numero_de_cliente) - set(datos[201912].numero_de_cliente)
    assert set(salida.numero_de_cliente[salida.observacion.fillna('').str.contains('sin historia')]) == nuevos
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'resumen.json')
    assert resumen['info_estrategias']['E2']['meses'] == [201908, 201909, 201910, 201911]
    assert 0.5 < resumen['info_estrategias']['E3']['factor'] < 2
    html = (rutas.reporte / 'reporte.html').read_text(encoding='utf-8')
    assert 'último mes procesado 202001' in html                # no el mes anterior (201912)
    tabla = html.split('Cómo corrió cada estrategia')[1].split('</table>')[0]
    assert all(f'<td>{n}</td>' in tabla for n in ('E1', 'E2', 'E3', 'E4'))
    assert 'catálogo' in tabla and '201908–201911 (4 meses)' in tabla and 'índice de precios' in tabla
    assert 'promedio de E1 + E2 + E3' in tabla and '>usada<' in tabla and '&quot;' not in tabla   # sin JSON crudo
    assert 'importa el orden' in html                            # nota sobre el nivel de las probabilidades

    codigo, mensajes = correr(rutas, cfg)                       # sin archivo nuevo: no hace nada
    assert codigo == 0 and 'No hay nada para procesar' in mensajes[-1]

    for m in (202002, 202003):
        escribir(datos[m], rutas.input / f'{m}.csv')
        assert correr(rutas, cfg)[0] == 0
    medicion = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'medicion.json')
    assert {f['estrategia'] for f in medicion['filas']} == {'E1', 'E2', 'E3', 'E4'} and medicion['usada'] == 'E2'
    real = pd.read_parquet(rutas.target / '202001.parquet')
    assert real.clase_ternaria.notna().all()
    html = (rutas.reporte / 'reporte.html').read_text(encoding='utf-8')
    assert 'Para decidir en dos minutos' in html and '202003' in html
    assert len(pd.read_csv(rutas.reporte / 'series.csv')) == 3

    # curvas de ganancia: desde los scores guardados, sin tocar el estado
    assert 'Curvas de ganancia (informativas)' in html and 'Las decisiones se tomaron con 2019' in html
    assert 'Acumulada 202001' in html and '202001 (millones de $)' in html and 'la última curva posible es la de t−2' in html
    curvas = pd.read_csv(rutas.reporte / 'curvas.csv')
    prod = curvas[curvas.origen == 'produccion']
    assert set(prod.mes) == {202001} and set(prod.estrategia) == {'E1', 'E2', 'E3', 'E4'}
    en_corte = prod[(prod.fraccion - 0.1).abs() < 1e-9].set_index('estrategia').ganancia
    medida = {f['estrategia']: f['ganancia'] for f in medicion['filas']}
    assert en_corte.to_dict() == medida                          # la curva en el corte = la ganancia medida
    estado_antes = {p: p.read_bytes() for p in (rutas.registro, rutas.estado)}
    produccion.reporte.generar(rutas, cfg)                       # regenerar el reporte no cambia el estado
    assert all(p.read_bytes() == b for p, b in estado_antes.items())


def test_archivos_invalidos_y_repetidos(mundo):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    escribir(datos[202001], rutas.input / 'enero.csv')
    escribir(datos[202002], rutas.input / '202002.csv')
    codigo, mensajes = correr(rutas, cfg)
    assert codigo == 3 and any('enero.csv' in x for x in mensajes) and any('Esperan su turno' in x for x in mensajes)
    assert archivos.leer_json(rutas.registro)['ultimo_mes'] == 201912
    codigo, mensajes = correr(rutas, cfg)                        # el mismo rechazo no se repite
    assert codigo == 0 and not any('RECHAZADO' in x for x in mensajes)

    escribir(datos[202001], rutas.input / '202001.csv')
    assert correr(rutas, cfg)[0] == 0
    assert correr(rutas, cfg)[0] == 0                            # ahora toca 202002, que esperaba
    assert archivos.leer_json(rutas.registro)['ultimo_mes'] == 202002
    otro = datos[202001].copy()
    otro['mpayroll'] += 1
    escribir(otro, rutas.input / '202001.csv')                   # se reenvía un mes ya procesado
    codigo, mensajes = correr(rutas, cfg)
    assert codigo == 3 and any('ya se procesó' in x for x in mensajes)
    shutil.copy(rutas.input / '202002.csv', rutas.input / '202003.csv')   # mismo contenido con otro nombre
    codigo, mensajes = correr(rutas, cfg)
    assert codigo == 3 and any('idéntico' in x for x in mensajes)
    alertas = pd.read_csv(rutas.reporte / 'alertas.csv')
    assert {'nombre_invalido', 'repetido', 'contenido_repetido'} <= set(alertas.codigo)


def test_mes_truncado_usa_respaldo_y_no_se_usa_para_entrenar(mundo):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    escribir(datos[202001].iloc[:300], rutas.input / '202001.csv')
    assert correr(rutas, cfg)[0] == 0
    salida = pd.read_csv(rutas.output / 'churn_202001.csv')
    assert set(salida.estrategia) == {'E4'} and len(salida) == 300   # sin variables rotas, E5 no aplica
    assert salida.observacion.str.contains('datos dudosos').all()
    estado = archivos.leer_json(rutas.estado)
    assert estado['202001']['roto'] and estado['201911']['target_confiable'] is False
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'resumen.json')
    assert resumen['estado'] == 'roto'
    assert 201911 not in resumen['info_estrategias']['E2']['meses']
    assert resumen['info_estrategias']['E5'] == {'origen': 'no aplica', 'motivo': 'el mes está roto por la cantidad '
                                                 'de clientes, no por variables rotas'}

    escribir(datos[202002], rutas.input / '202002.csv')       # mes sano después del truncado
    assert correr(rutas, cfg)[0] == 0
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202002' / 'resumen.json')
    assert not resumen['roto']                                  # se compara contra 201912, no contra el truncado
    assert set(pd.read_csv(rutas.output / 'churn_202002.csv').estrategia) == {'E2'}


def test_variables_rotas_pasan_a_na(mundo):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    sucio = datos[202001].drop(columns='cliente_edad').assign(mcuentas_saldo=0.0)
    escribir(sucio, rutas.input / '202001.csv', sep=';')
    assert correr(rutas, cfg)[0] == 0
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'resumen.json')
    assert {'mcuentas_saldo', 'cliente_edad'} <= set(resumen['variables_rotas'])
    codigos = {a['codigo'] for a in resumen['alertas']}
    assert {'separador', 'columnas_faltantes', 'variables_rotas'} <= codigos


def test_mes_roto_por_variables_sale_con_e5(mundo):
    """Un mes roto por variables: E5 reentrena sin ellas y define la lista; E2 usa su modelo anterior
    (el tiempo de reentreno es de E5). El mes siguiente avisa que sus lags vienen del mes roto."""
    import lightgbm as lgb
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    cfg['calidad']['max_importancia_rota'] = 0.0       # cualquier variable rota alcanza para romper el mes
    escribir(datos[202001], rutas.input / '202001.csv')
    assert correr(rutas, cfg)[0] == 0
    r1 = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'resumen.json')
    assert r1['info_estrategias']['E5'] == {'origen': 'no aplica', 'motivo': 'el mes no está roto'}
    assert not any(a['codigo'] == 'estrategia_fallida' for a in r1['alertas'])   # no aplicar no es fallar

    escribir(datos[202002].assign(mcuentas_saldo=0.0), rutas.input / '202002.csv')
    assert correr(rutas, cfg)[0] == 0
    salida = pd.read_csv(rutas.output / 'churn_202002.csv')
    assert set(salida.estrategia) == {'E5'} and 'prob_E5' in salida
    assert salida.observacion.str.contains('datos dudosos').all()
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202002' / 'resumen.json')
    e5, e2 = resumen['info_estrategias']['E5'], resumen['info_estrategias']['E2']
    assert resumen['estado'] == 'roto' and e5['origen'] == 'entrenado' and e5['sin'] == ['mcuentas_saldo']
    assert e2['origen'] == 'modelo de 202001'
    aviso = next(a for a in resumen['alertas'] if a['codigo'] == 'e2_sin_reentreno')
    assert aviso['nivel'] == 'info' and 'E5' in aviso['detalle']
    modelo = lgb.Booster(model_file=str(rutas.produccion / 'modelos_e5' / '202002' / 'lgbm_11.txt'))
    assert not [c for c in modelo.feature_name() if c.startswith('mcuentas_saldo')]
    assert len(modelo.feature_name()) == e5['columnas'] == 4 * 5
    html = (rutas.reporte / 'reporte.html').read_text(encoding='utf-8')
    assert 'reentrenado este mes sin las variables rotas' in html and 'respaldo E5 y después E4' in html

    escribir(datos[202003], rutas.input / '202003.csv')    # mes sano después del roto
    assert correr(rutas, cfg)[0] == 0
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202003' / 'resumen.json')
    assert set(pd.read_csv(rutas.output / 'churn_202003.csv').estrategia) == {'E2'}
    lags = [a for a in resumen['alertas'] if a['codigo'] == 'lags_de_mes_roto']
    assert len(lags) == 1 and 'orden 1 vienen de 202002' in lags[0]['detalle'] and resumen['estado'] == 'alerta'


def test_si_e5_falla_el_mes_roto_sale_con_e4(mundo, monkeypatch):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    cfg['calidad']['max_importancia_rota'] = 0.0

    def rota(ctx, previas):
        raise RuntimeError('falla simulada')
    monkeypatch.setitem(estrategias.ESTRATEGIAS, 'E5', estrategias.Estrategia('E5', 'rota', rota))
    escribir(datos[202001].assign(mcuentas_saldo=0.0), rutas.input / '202001.csv')
    assert correr(rutas, cfg)[0] == 0
    assert set(pd.read_csv(rutas.output / 'churn_202001.csv').estrategia) == {'E4'}
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'resumen.json')
    assert {'estrategia_fallida', 'estrategia_no_oficial'} <= {a['codigo'] for a in resumen['alertas']}


def test_falla_de_una_estrategia(mundo, monkeypatch):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()

    def rota(ctx, previas):
        raise RuntimeError('falla simulada')
    monkeypatch.setitem(estrategias.ESTRATEGIAS, 'E2', estrategias.Estrategia('E2', 'rota', rota))
    escribir(datos[202001], rutas.input / '202001.csv')
    assert correr(rutas, cfg)[0] == 0
    salida = pd.read_csv(rutas.output / 'churn_202001.csv')
    assert set(salida.estrategia) == {'E4'} and 'prob_E2' not in salida
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'resumen.json')
    assert {'estrategia_fallida', 'estrategia_no_oficial'} <= {a['codigo'] for a in resumen['alertas']}
    tabla = (rutas.reporte / 'reporte.html').read_text(encoding='utf-8').split('Cómo corrió cada estrategia')[1]
    fila_e2 = tabla.split('<td>E2</td>')[1].split('</tr>')[0]
    assert '>falló<' in fila_e2 and 'falla simulada' in fila_e2
    assert 'promedio de E1 + E3' in tabla


def test_corte_duro_de_e2(mundo):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    cfg['produccion']['e2_minuto_corte'] = 0          # la hora límite ya pasó al empezar a reentrenar
    escribir(datos[202001], rutas.input / '202001.csv')
    assert correr(rutas, cfg)[0] == 0
    salida = pd.read_csv(rutas.output / 'churn_202001.csv')
    assert set(salida.estrategia) == {'E4'} and 'prob_E2' not in salida
    resumen = archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'resumen.json')
    assert {'e2_cortado', 'estrategia_fallida', 'estrategia_no_oficial'} <= {a['codigo'] for a in resumen['alertas']}
    assert resumen['info_estrategias']['E2']['origen'] == 'cortado'
    assert resumen['info_estrategias']['E4']['promedia'] == ['E1', 'E3']
    assert not (rutas.produccion / 'modelos_e2' / '202001').exists()   # el modelo a medias no se guarda
    assert 'e2_cortado' in (rutas.reporte / 'reporte.html').read_text(encoding='utf-8')


def test_error_inesperado_deja_salida_de_emergencia(mundo, monkeypatch):
    rutas, cfg, datos = mundo
    rutas.input.mkdir()

    def explota(*a, **k):
        raise MemoryError('falla simulada')
    monkeypatch.setattr(produccion.drift, 'psi', explota)
    escribir(datos[202001], rutas.input / '202001.csv')
    codigo, mensajes = correr(rutas, cfg)
    assert codigo == 2
    salida = pd.read_csv(rutas.output / 'churn_202001.csv')
    assert set(salida.estrategia) == {'E1 (emergencia)'} and salida.enviar.sum() > 0
    assert archivos.leer_json(rutas.registro)['procesados']['202001']['estado'] == 'emergencia'
    assert 'error_inesperado' in (rutas.reporte / 'reporte.html').read_text(encoding='utf-8')


def test_corte_en_sombra(mundo):
    """El corte recalibrado solo usa meses medidos de dos meses antes o más, y no cambia lo enviado."""
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    for m in meses.rango(202001, 202005):
        escribir(datos[m], rutas.input / f'{m}.csv')
        assert correr(rutas, cfg)[0] == 0
    sombra = pd.read_csv(rutas.reporte / 'corte_en_sombra.csv')
    assert list(sombra.mes) == [202003] and list(sombra.recalibrado_con) == [202001]   # medidos: 202001 a 202003
    fila = sombra.iloc[0]
    mejor = {f['estrategia']: f for f in archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'medicion.json')['filas']}
    medida = {f['estrategia']: f for f in archivos.leer_json(rutas.produccion / 'meses' / '202003' / 'medicion.json')['filas']}
    assert fila.corte_recalibrado == mejor['E2']['mejor_corte'] and fila.ganancia_catalogo == medida['E2']['ganancia']
    curvas = pd.read_csv(rutas.reporte / 'curvas.csv')
    c = curvas[(curvas.origen == 'produccion') & (curvas.mes == 202003) & (curvas.estrategia == 'E2')]
    en_f = c.loc[(c.fraccion - fila.corte_recalibrado).abs().idxmin(), 'ganancia']
    assert fila.ganancia_recalibrada == en_f and fila.diferencia == en_f - fila.ganancia_catalogo
    html = (rutas.reporte / 'reporte.html').read_text(encoding='utf-8')
    assert 'Corte recalibrado (en sombra)' in html and '(de 202001)' in html
    assert pd.read_csv(rutas.output / 'churn_202005.csv').enviar.sum() == round(0.1 * len(datos[202005]))


def test_resumen_de_resultados(mundo):
    """docs/resultados.md: la evidencia de la secuencia, solo con cifras agregadas."""
    from churn import resultados
    rutas, cfg, datos = mundo
    rutas.input.mkdir()
    for m in meses.rango(202001, 202003):
        escribir(datos[m], rutas.input / f'{m}.csv')
        assert correr(rutas, cfg)[0] == 0
    texto = resultados.markdown(rutas, cfg)
    produccion_ = texto.split('## Producción mes a mes')[1].split('## Ganancia real')[0]
    assert all(f'| {m} | ok |' in produccion_ or f'| {m} | alerta |' in produccion_ for m in (202001, 202002, 202003))
    ganancia = texto.split('## Ganancia real')[1]
    medida = {f['estrategia']: f['ganancia'] for f in
              archivos.leer_json(rutas.produccion / 'meses' / '202001' / 'medicion.json')['filas']}
    assert '| 202001 |' in ganancia and '(usada)' in ganancia and '**Total**' in ganancia
    assert f'${medida["E2"] / 1e6:,.1f}M'.replace(',', 'X').replace('.', ',').replace('X', '.') in ganancia
    assert 'Falta `resultados/evaluacion.json`' in texto        # el catálogo de prueba no tiene la evaluación de 2019
