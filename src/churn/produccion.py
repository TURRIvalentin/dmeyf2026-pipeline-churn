"""Pipeline de producción: procesa el mes siguiente al último procesado que esté en input/.

Etapas (cada una se cronometra): catálogo, lectura y validación, calidad e historia, target de los
meses anteriores, features, drift, estrategias, salida, medición de meses ya etiquetados y reporte.

Nunca termina sin dejar registro: un archivo inválido queda rechazado con su motivo en el log y en
el reporte; una falla inesperada deja igual una salida de emergencia con E1.
"""
import traceback
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from . import alertas as log_alertas
from . import archivos, calidad, catalogo, config, drift, fe, lectura, medicion, meses, modelo, precios, reporte, \
    secuencia, target
from .alertas import Alerta
from .conjunto import Historia
from .estrategias import ESTRATEGIAS, Contexto, NoAplica
from .secuencia import ArchivoRechazado


class Cronometro:
    def __init__(self):
        self.inicio = self._ultimo = perf_counter()
        self.etapas: list[tuple[str, float]] = []

    def marca(self, etapa: str) -> None:
        ahora = perf_counter()
        self.etapas.append((etapa, round(ahora - self._ultimo, 2)))
        self._ultimo = ahora

    def segundos(self) -> float:
        return perf_counter() - self.inicio

    def minutos(self) -> float:
        return self.segundos() / 60


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _ids(rutas, mes: int):
    ruta = rutas.historia / f'{mes}.parquet'
    return pd.read_parquet(ruta, columns=['numero_de_cliente']).numero_de_cliente.to_numpy() if ruta.exists() else None


def rotas_conocidas(cat: catalogo.Catalogo, estado: dict) -> dict[int, list[str]]:
    """Variables rotas de cada mes: las de 2019 (del catálogo) y las detectadas en producción."""
    out = {int(m): v for m, v in cat.meta.get('definicion', {}).get('rotas', {}).items()}
    out.update({int(m): e.get('rotas', []) for m, e in estado.items()})
    return out


def alertas_lags(mes: int, estado: dict, rotas: dict[int, list[str]], importancia: dict) -> list[Alerta]:
    """Las variables rotas de un mes roto quedan en NA también como lag de los dos meses siguientes:
    para el modelo, esas columnas son las de un cliente sin historia. El mes no está roto, pero hay que
    saberlo al mirar sus scores (por ejemplo, 202007 hereda las 46 variables rotas de 202006)."""
    out = []
    for k in fe.ORDENES:
        m = meses.sumar(mes, -k)
        if not estado.get(str(m), {}).get('roto') or not rotas.get(m):
            continue
        peso = sum(importancia.get(v, 0.0) for v in rotas[m])
        out.append(Alerta('alerta', 'lags_de_mes_roto',
                          f'los lags de orden {k} vienen de {m}, un mes roto: {len(rotas[m])} variables quedan en NA '
                          f'para todos los clientes (esas variables pesan {peso:.1%} del modelo)',
                          'se puntúa igual; esas columnas cuentan como las de un cliente sin historia'))
    return out


def actualizar_target(mes: int, rutas, estado: dict) -> list[Alerta]:
    """Con el mes t ya en la historia: target completo de t-2 y parcial (solo BAJA+1) de t-1.
    Si t o t-1 llegaron con una cantidad anómala de clientes, el target que depende de ellos no es
    confiable: no se usa para reentrenar ni para medir."""
    alertas = []
    for m in (meses.sumar(mes, -2), meses.sumar(mes, -1)):
        ids = _ids(rutas, m)
        if ids is None:
            continue
        siguientes = [meses.sumar(m, 1), meses.sumar(m, 2)]
        clase = target.clase_ternaria(ids, *[_ids(rutas, x) if x <= mes else None for x in siguientes])
        archivos.guardar_parquet(pd.DataFrame({'numero_de_cliente': ids, 'clase_ternaria': clase}),
                                 rutas.target / f'{m}.parquet')
        confiable = not any(estado.get(str(x), {}).get('cantidad_anomala') for x in siguientes if x <= mes)
        estado.setdefault(str(m), {})['target_confiable'] = confiable
        if not confiable and m == meses.sumar(mes, -2):
            alertas.append(Alerta('alerta', 'target_no_confiable', f'el target de {m} depende de un mes con una '
                                  'cantidad anómala de clientes', 'no se usa para reentrenar ni para medir ganancia'))
    return alertas


def _referencia_clientes(rutas, estado: dict, mes: int) -> tuple[int | None, int | None]:
    """Cantidad de clientes contra la que se compara el mes: la del último de los 3 meses anteriores
    que tuvo una cantidad normal. Un mes truncado no sirve de referencia: si no, el mes sano que le
    sigue parecería tener un salto de clientes."""
    for k in (1, 2, 3):
        m = meses.sumar(mes, -k)
        ruta = rutas.historia / f'{m}.parquet'
        if ruta.exists() and not estado.get(str(m), {}).get('cantidad_anomala'):
            return m, pq.read_metadata(ruta).num_rows
    return None, None


def respaldos(p: dict) -> list[str]:
    """Estrategias de respaldo para un mes roto, en orden (config: una o una lista)."""
    r = p['respaldo']
    return [r] if isinstance(r, str) else list(r)


def _elegir(probas: dict, roto: bool, p: dict) -> tuple[str | None, str]:
    for nombre in respaldos(p) if roto else []:
        if nombre in probas:
            return nombre, 'mes roto: estrategia de respaldo'
    if p['oficial'] in probas:
        return p['oficial'], 'oficial'
    for nombre in p['orden_si_falla']:
        if nombre in probas:
            return nombre, f'falló {p["oficial"]}: se usó la siguiente disponible'
    return None, 'ninguna estrategia pudo puntuar'


def _ranking(ids: np.ndarray, p: np.ndarray) -> np.ndarray:
    r = np.empty(len(p), dtype='int64')
    r[np.lexsort((ids, -p))] = np.arange(1, len(p) + 1)
    return r


def _jaccard(a: np.ndarray, b: np.ndarray) -> float:
    a, b = set(a.tolist()), set(b.tolist())
    return len(a & b) / max(len(a | b), 1)


def _escribir_salida(rutas, mes, ids, p, enviar, usada, probas, observacion) -> None:
    salida = pd.DataFrame({'numero_de_cliente': ids, 'probabilidad': np.round(p, 6), 'enviar': enviar.astype(int),
                           'ranking': _ranking(ids, p), 'estrategia': usada,
                           **{f'prob_{k}': np.round(v, 6) for k, v in probas.items()}, 'observacion': observacion})
    archivos.guardar_csv(salida.sort_values('ranking'), rutas.output / f'churn_{mes}.csv')


def medir_pendientes(rutas, cfg: dict, estado: dict, hasta: int) -> list[int]:
    """Mide la ganancia real de los meses que ya tienen target completo y todavía no se midieron."""
    medidos = []
    for carpeta in sorted((rutas.produccion / 'meses').glob('[0-9]' * 6)):
        m = int(carpeta.name)
        if m > meses.sumar(hasta, -2) or (carpeta / 'medicion.json').exists():
            continue
        tgt, scores_ruta = rutas.target / f'{m}.parquet', carpeta / 'scores.parquet'
        if not (tgt.exists() and scores_ruta.exists()) or estado.get(str(m), {}).get('target_confiable') is False:
            continue
        t = pd.read_parquet(tgt)
        if t.clase_ternaria.isna().any():
            continue
        scores = pd.read_parquet(scores_ruta)
        clase = t.set_index('numero_de_cliente').clase_ternaria.reindex(scores.numero_de_cliente).to_numpy()
        resumen = archivos.leer_json(carpeta / 'resumen.json', {})
        filas = medicion.medir(scores, clase, resumen.get('corte'), cfg)
        archivos.guardar_json({'mes': m, 'medido_en': hasta, 'usada': resumen.get('estrategia'), 'filas': filas},
                              carpeta / 'medicion.json')
        medidos.append(m)
    return medidos


def procesar_mes(ruta: Path, mes: int, rutas, cfg: dict) -> dict:
    p = cfg['produccion']
    crono = Cronometro()
    cat = catalogo.cargar(rutas.catalogo)
    estado = archivos.leer_json(rutas.estado, {})
    alertas: list[Alerta] = []
    crono.marca('catalogo')

    df, a = lectura.leer_mes(ruta, mes, cat.variables, cfg['calidad']['max_ids_invalidos'])
    alertas += a
    crono.marca('lectura_y_validacion')

    rotas_mes = calidad.rotas(calidad.perfil(df, cat.variables), cat.ref_calidad, cfg['calidad'])
    if not (rutas.historia / f'{meses.sumar(mes, -1)}.parquet').exists():
        alertas.append(Alerta('alerta', 'sin_mes_anterior', f'no está {meses.sumar(mes, -1)} en la historia',
                              'los lags de orden 1 quedan en NA para todos'))
    mes_ref, n_ref = _referencia_clientes(rutas, estado, mes)
    roto, a = calidad.evaluar_mes(len(df), n_ref, rotas_mes, cat.importancia, cfg['calidad'], mes_ref)
    alertas += a
    archivos.guardar_parquet(df, rutas.historia / f'{mes}.parquet')
    estado[str(mes)] = {'rotas': rotas_mes, 'roto': roto, 'filas': len(df),
                        'cantidad_anomala': any(x.codigo == 'cantidad_clientes' and x.nivel == 'roto' for x in a),
                        'motivos_roto': [x.codigo for x in a if x.nivel == 'roto']}
    crono.marca('calidad_e_historia')

    alertas += actualizar_target(mes, rutas, estado)
    archivos.guardar_json(estado, rutas.estado)
    crono.marca('target')

    hist = Historia(rutas.historia, rutas.target, cat.variables, rotas_conocidas(cat, estado))
    alertas += alertas_lags(mes, estado, hist.rotas, cat.importancia)
    ids, X = hist.matriz(mes)
    previo = hist.mes(meses.sumar(mes, -1))
    sin_historia = ~np.isin(ids, previo.numero_de_cliente.to_numpy()) if previo is not None else np.ones(len(ids), bool)
    crono.marca('features')

    limpio = hist.mes(mes)
    tabla_drift = pd.DataFrame([{'variable': v, 'psi': drift.psi(cat.ref_drift[v], limpio[v].to_numpy()),
                                 'importancia': cat.importancia.get(v, 0.0), 'rota': v in rotas_mes}
                                for v in cat.variables])
    tabla_drift['semaforo'] = [drift.semaforo(x, cfg['drift']['amarillo'], cfg['drift']['rojo']) for x in tabla_drift.psi]
    tabla_drift = tabla_drift.sort_values('importancia', ascending=False)
    carpeta = rutas.produccion / 'meses' / str(mes)
    archivos.guardar_csv(tabla_drift, carpeta / 'drift.csv')
    crono.marca('drift')

    ctx = Contexto(mes=mes, ids=ids, X=X, cat=cat, hist=hist, rutas=rutas, cfg=cfg, estado=estado,
                   minutos=crono.minutos, medianas_mes=precios.medianas(limpio, cat.variables), rotas_mes=rotas_mes)
    probas: dict[str, np.ndarray] = {}
    for nombre in p['estrategias']:
        try:
            pr = np.asarray(ESTRATEGIAS[nombre].funcion(ctx, probas), dtype='float64')
            if pr.shape != (len(ids),):
                raise ValueError(f'devolvió {pr.shape} probabilidades para {len(ids)} clientes')
            pr, a = modelo.sanear(pr)
            for x in a:
                x.detalle = f'{nombre}: {x.detalle}'
            alertas += a
            probas[nombre] = pr
        except NoAplica as e:                    # no corresponde este mes: no es una falla
            ctx.info[nombre] = {'origen': 'no aplica', 'motivo': str(e)}
        except Exception as e:  # noqa: BLE001 (una estrategia que falla no frena a las demás)
            alertas.append(Alerta('alerta', 'estrategia_fallida', f'{nombre}: {type(e).__name__}: {e}',
                                  'se siguió con las demás estrategias'))
        crono.marca(f'estrategia_{nombre}')
    alertas += ctx.alertas
    usada, motivo = _elegir(probas, roto, p)
    if usada is None:
        raise RuntimeError(motivo)
    if motivo != 'oficial':
        alertas.append(Alerta('roto' if roto else 'alerta', 'estrategia_no_oficial', motivo, f'se usó {usada}'))

    p_usada = probas[usada]
    enviar = modelo.enviar(ids, p_usada, cat.corte)
    observacion = np.where(sin_historia, 'cliente nuevo: sin historia', '').astype(object)
    if roto:
        observacion = np.where(observacion == '', 'mes con datos dudosos', 'mes con datos dudosos; ' + observacion)
    _escribir_salida(rutas, mes, ids, p_usada, enviar, usada, probas, observacion)
    archivos.guardar_parquet(pd.DataFrame({'numero_de_cliente': ids, 'enviar': enviar,
                                           **{f'prob_{k}': v for k, v in probas.items()}}),
                             carpeta / 'scores.parquet')
    crono.marca('salida')

    # qué se sabe el mismo día
    k = int(enviar.sum())
    top = {n: ids[modelo.enviar(ids, v, cat.corte).astype(bool)] for n, v in probas.items()}
    estabilidad = None
    previos = rutas.produccion / 'meses' / str(meses.sumar(mes, -1)) / 'scores.parquet'
    if previos.exists():
        ant = pd.read_parquet(previos, columns=['numero_de_cliente', 'enviar'])
        enviados_antes = ant.numero_de_cliente[ant.enviar == 1]
        siguen = enviados_antes[enviados_antes.isin(ids)].to_numpy()
        estabilidad = float(np.isin(siguen, top[usada]).mean()) if len(siguen) else None
    ref_scores = cat.meta['referencia_scores']
    top20 = tabla_drift.head(20)
    medidos = medir_pendientes(rutas, cfg, estado, mes)
    crono.marca('medicion')

    resumen = {
        'mes': mes, 'archivo': Path(ruta).name, 'procesado': _ahora(), 'catalogo': cat.version,
        'estado': 'roto' if roto else ('alerta' if any(x.nivel != 'info' for x in alertas) else 'ok'),
        'estrategia': usada, 'motivo': motivo, 'clientes': int(len(ids)), 'clientes_nuevos': int(sin_historia.sum()),
        'enviados': k, 'corte': cat.corte, 'prob_minima_enviada': float(p_usada[enviar == 1].min()) if k else None,
        'probabilidades': {n: {'media': float(v.mean()), **{f'p{int(q * 1000) / 10:g}': float(np.quantile(v, q))
                                                          for q in (.5, .9, .99)}} for n, v in probas.items()},
        'referencia_scores': {'mes': ref_scores['mes'], 'media': ref_scores['media']},
        'psi_scores_E1': drift.psi(ref_scores['drift'], probas['E1']) if 'E1' in probas else None,
        'coincidencia_con_usada': {n: _jaccard(top[n], top[usada]) for n in top if n != usada},
        'estabilidad': estabilidad,
        'variables_rotas': rotas_mes, 'roto': roto,
        'drift': {'rojo': int((tabla_drift.semaforo == 'rojo').sum()),
                  'amarillo': int((tabla_drift.semaforo == 'amarillo').sum()),
                  'rojo_top20': top20.variable[top20.semaforo == 'rojo'].tolist()},
        'info_estrategias': ctx.info, 'meses_medidos': medidos,
        'alertas': [vars(x) for x in alertas],
    }
    resumen['tiempos'] = {'etapas': dict(crono.etapas), 'total_segundos': round(crono.segundos(), 1)}
    archivos.guardar_json(resumen, carpeta / 'resumen.json')
    reporte.generar(rutas, cfg)
    crono.marca('reporte')
    resumen['tiempos'] = {'etapas': dict(crono.etapas), 'total_segundos': round(crono.segundos(), 1),
                          'limite_segundos': p['limite_minutos'] * 60}
    if crono.minutos() > p['limite_minutos']:
        resumen['alertas'].append(vars(Alerta('alerta', 'tiempo_excedido', f'{crono.minutos():.1f} min',
                                              'revisar: el límite es de {} min'.format(p['limite_minutos']))))
    archivos.guardar_json(resumen, carpeta / 'resumen.json')
    log_alertas.registrar(rutas.alertas, mes, [Alerta(**x) for x in resumen['alertas']])
    reporte.generar(rutas, cfg)       # con el tiempo final (tarda menos de un segundo)
    return resumen


def emergencia(ruta: Path, mes: int, rutas, cfg: dict, error: str) -> dict:
    """Salida mínima con E1 cuando el pipeline normal falla. Usa lo menos posible."""
    cat = catalogo.cargar(rutas.catalogo)
    df, _ = lectura.leer_mes(ruta, mes, cat.variables, cfg['calidad']['max_ids_invalidos'])
    if not (rutas.historia / f'{mes}.parquet').exists():
        archivos.guardar_parquet(df, rutas.historia / f'{mes}.parquet')
    anteriores = []
    for k in fe.ORDENES:
        r = rutas.historia / f'{meses.sumar(mes, -k)}.parquet'
        anteriores.append(pd.read_parquet(r) if r.exists() else None)
    ids, X = fe.matriz_mes(df, anteriores, cat.variables)
    p, _ = modelo.sanear(catalogo.predecir(cat.modelos, X, cat.fraccion))
    enviar = modelo.enviar(ids, p, cat.corte)
    _escribir_salida(rutas, mes, ids, p, enviar, 'E1 (emergencia)', {'E1': p},
                     np.full(len(ids), 'salida de emergencia', dtype=object))
    resumen = {'mes': mes, 'archivo': Path(ruta).name, 'procesado': _ahora(), 'catalogo': cat.version,
               'estado': 'error', 'estrategia': 'E1 (emergencia)', 'motivo': 'falla del pipeline',
               'clientes': int(len(ids)), 'enviados': int(enviar.sum()), 'corte': cat.corte,
               'alertas': [vars(Alerta('error', 'error_inesperado', error[-1500:],
                                       'salida de emergencia con E1; revisar el log y reprocesar'))]}
    archivos.guardar_json(resumen, rutas.produccion / 'meses' / str(mes) / 'resumen.json')
    return resumen


def _rechazar(registro: dict, ruta: Path, sha: str, e: ArchivoRechazado, rutas) -> None:
    registro.setdefault('rechazos', {})[ruta.name] = {'sha256': sha, 'codigo': e.codigo, 'motivo': e.motivo,
                                                      'ts': _ahora()}
    archivos.guardar_json(registro, rutas.registro)
    log_alertas.registrar(rutas.alertas, ruta.name, [Alerta('rechazo', e.codigo, e.motivo, 'no se procesó')])


def procesar_pendientes(rutas=None, cfg=None, salida=print) -> int:
    """Procesa el mes que corresponde. Códigos de salida: 0 procesado o nada que hacer, 2 error con
    salida de emergencia, 3 el archivo del mes se rechazó."""
    rutas = rutas or config.RUTAS
    cfg = cfg or config.CFG
    registro = secuencia.leer_registro(rutas.registro, cfg['produccion']['ultimo_mes_inicial'])
    registro.setdefault('rechazos', {})
    esperado = meses.sumar(registro['ultimo_mes'], 1)
    rutas.input.mkdir(parents=True, exist_ok=True)
    codigo, elegido, esperando = 0, None, []
    for ruta in sorted(f for f in rutas.input.iterdir() if f.is_file() and not f.name.startswith('.')):
        sha = archivos.sha256(ruta)
        if registro['rechazos'].get(ruta.name, {}).get('sha256') == sha:
            continue                                       # ya rechazado: no se repite el aviso
        try:
            mes = secuencia.mes_del_nombre(ruta.name)
            ya = registro['procesados'].get(str(mes))
            if ya and ya['sha256'] == sha:
                continue                                   # ya procesado
            if mes > esperado:
                esperando.append(ruta.name)
                continue
            secuencia.validar(ruta, registro)
            elegido = (ruta, mes, sha)
        except ArchivoRechazado as e:
            _rechazar(registro, ruta, sha, e, rutas)
            salida(f'RECHAZADO {ruta.name}: {e.motivo}')
            codigo = 3
    if esperando:
        salida(f'Esperan su turno (falta {esperado}): {", ".join(esperando)}')
    if elegido is None:
        salida(f'No hay nada para procesar: se espera {esperado}.csv en {rutas.input}')
        reporte.generar(rutas, cfg)
        return codigo
    ruta, mes, sha = elegido
    salida(f'Procesando {ruta.name}...')
    try:
        r = procesar_mes(ruta, mes, rutas, cfg)
        estado = r['estado']
    except ArchivoRechazado as e:
        _rechazar(registro, ruta, sha, e, rutas)
        salida(f'RECHAZADO {ruta.name}: {e.motivo}')
        reporte.generar(rutas, cfg)
        return 3
    except Exception:  # noqa: BLE001 (nunca terminar sin salida)
        error = traceback.format_exc()
        salida(error)
        try:
            r = emergencia(ruta, mes, rutas, cfg, error)
        except Exception:  # noqa: BLE001
            salida('Tampoco se pudo generar la salida de emergencia:\n' + traceback.format_exc())
            log_alertas.registrar(rutas.alertas, mes, [Alerta('error', 'error_inesperado', error[-1500:], 'no hay salida')])
            reporte.generar(rutas, cfg)
            return 2
        log_alertas.registrar(rutas.alertas, mes, [Alerta(**x) for x in r['alertas']])
        reporte.generar(rutas, cfg)
        estado, codigo = 'emergencia', 2
    secuencia.marcar(rutas.registro, archivos.leer_json(rutas.registro, registro), mes, ruta, estado)
    t = r.get('tiempos', {}).get('total_segundos')
    salida(f'{mes}: estado {estado}, estrategia {r["estrategia"]}, {r["enviados"]:,} envíos de {r["clientes"]:,} '
           f'clientes' + (f', {t / 60:.1f} min' if t else '') + f' -> {rutas.output / f"churn_{mes}.csv"}')
    return codigo
