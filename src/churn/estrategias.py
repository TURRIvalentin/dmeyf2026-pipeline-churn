"""Estrategias de producción. Cada una recibe el contexto del mes y devuelve una probabilidad por
cliente (en el orden de ctx.ids).

Para agregar una estrategia: escribir la función, sumarla a ESTRATEGIAS y agregar su nombre en
config.toml ([produccion] estrategias). Para que sea la oficial, cambiar `oficial` en config.toml.

  E1  Baseline: los modelos del catálogo (entrenados con 2019), tal cual.
  E2  Reentreno mensual: mismos hiperparámetros, reentrenados cada mes con los últimos meses que ya
      tienen target completo (hasta t-2), sin meses rotos.
  E3  Deflactar al predecir: los modelos de E1, con los montos del mes divididos por un índice de
      precios sacado de los propios datos (ver precios.py).
  E4  Ensamble: promedio de las probabilidades de las anteriores que hayan funcionado.
  E5  Solo en meses rotos: reentreno como E2, pero sin las variables rotas del mes (ni sus lags ni sus
      deltas). Pasar una variable a NA no alcanza: si no tuvo NA al entrenar, LightGBM la trata como 0
      y el modelo sigue viendo la señal falsa. Es el respaldo antes que E4.
"""
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Callable

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import archivos, catalogo, entrenar, meses, precios
from .alertas import Alerta


@dataclass
class Contexto:
    mes: int
    ids: np.ndarray
    X: np.ndarray
    cat: catalogo.Catalogo
    hist: object              # conjunto.Historia
    rutas: object             # config.Rutas
    cfg: dict
    estado: dict              # estado de los meses de producción (roto, target confiable)
    minutos: Callable[[], float]
    medianas_mes: dict
    rotas_mes: list
    info: dict = field(default_factory=dict)
    alertas: list = field(default_factory=list)


class NoAplica(Exception):
    """La estrategia no corresponde este mes (por ejemplo, E5 en un mes sano). No es una falla."""


def mes_roto(ctx: Contexto) -> bool:
    return bool(ctx.estado.get(str(ctx.mes), {}).get('roto'))


# --------------------------------------------------------------------------- E1
def e1(ctx: Contexto, previas: dict) -> np.ndarray:
    return catalogo.predecir(ctx.cat.modelos, ctx.X, ctx.cat.fraccion)


# --------------------------------------------------------------------------- E2
def meses_entrenables(ctx: Contexto) -> list[int]:
    """Meses hasta t-2 con target completo y confiable, que no estén marcados como rotos."""
    limite = meses.sumar(ctx.mes, -2)
    ok = []
    for ruta in sorted(Path(ctx.rutas.historia).glob('*.parquet')):
        m = int(ruta.stem)
        e = ctx.estado.get(str(m), {})
        tgt = Path(ctx.rutas.target) / f'{m}.parquet'
        if m > limite or e.get('roto') or e.get('target_confiable') is False or not tgt.exists():
            continue
        if pd.read_parquet(tgt, columns=['clase_ternaria']).clase_ternaria.notna().all():
            ok.append(m)
    return ok


def _cargar(carpeta: Path, semillas: list[int]) -> list[lgb.Booster] | None:
    rutas = [carpeta / f'lgbm_{s}.txt' for s in semillas]
    return [lgb.Booster(model_file=str(r)) for r in rutas] if all(r.exists() for r in rutas) else None


def _anterior(ctx: Contexto, semillas: list[int]) -> tuple[int, list] | None:
    raiz = Path(ctx.rutas.produccion) / 'modelos_e2'
    for carpeta in sorted(raiz.glob('[0-9]' * 6), reverse=True) if raiz.exists() else []:
        if int(carpeta.name) < ctx.mes and (modelos := _cargar(carpeta, semillas)):
            return int(carpeta.name), modelos
    return None


def reentrenar(ctx: Contexto) -> tuple[list[lgb.Booster], dict]:
    p = ctx.cfg['produccion']
    semillas = ctx.cat.semillas[:ctx.cat.meta.get('semillas_e2', p['e2_semillas'])]
    carpeta = Path(ctx.rutas.produccion) / 'modelos_e2' / str(ctx.mes)
    if (modelos := _cargar(carpeta, semillas)) is not None:      # el mes se está reprocesando
        return modelos, archivos.leer_json(carpeta / 'info.json', {}) | {'origen': 'reutilizado'}
    ventana = meses_entrenables(ctx)[-p['e2_meses']:]
    motivo, nivel, previo = None, 'alerta', None
    if ctx.minutos() > p['e2_minuto_limite']:
        motivo = f'ya pasaron {ctx.minutos():.1f} min (límite para empezar a reentrenar: {p["e2_minuto_limite"]})'
    elif len(ventana) < p['e2_meses_minimos']:
        motivo = f'solo {len(ventana)} meses con target completo y sano (mínimo {p["e2_meses_minimos"]})'
    elif mes_roto(ctx) and ctx.rotas_mes and 'E5' in p['estrategias'] and (previo := _anterior(ctx, semillas)):
        # en un mes roto la lista sale del respaldo: el tiempo de reentreno lo usa E5, así el mes no se alarga
        motivo, nivel = 'mes roto: el reentreno del mes lo hace E5, sin las variables rotas', 'info'
    if motivo:
        previo = previo or _anterior(ctx, semillas)
        if previo is None:
            raise RuntimeError(f'no se reentrenó ({motivo}) y no hay un modelo E2 anterior')
        ctx.alertas.append(Alerta(nivel, 'e2_sin_reentreno', motivo, f'E2 usó el modelo reentrenado en {previo[0]}'))
        return previo[1], {'origen': f'modelo de {previo[0]}', 'motivo': motivo}
    t0 = perf_counter()
    # corte duro: a la hora límite el entrenamiento se interrumpe y E2 falla (el mes sale sin E2)
    hora_limite = t0 + (p['e2_minuto_corte'] - ctx.minutos()) * 60
    X, y = ctx.hist.entrenamiento(ventana, ctx.cat.fraccion, ctx.cfg['bayesiana']['semilla'])
    filas = len(X)
    try:
        if perf_counter() > hora_limite:
            raise entrenar.TiempoAgotado('cortado antes del primer árbol')
        modelos = entrenar.semillerio(entrenar.dataset(X, y, ctx.cat.columnas), ctx.cat.meta['hiperparametros'],
                                      ctx.cat.meta['arboles'], semillas, hora_limite=hora_limite)
    except entrenar.TiempoAgotado as e:
        detalle = f'el reentreno llegó al minuto {p["e2_minuto_corte"]} del mes ({e})'
        ctx.info['E2'] = {'origen': 'cortado', 'meses': ventana, 'filas': filas, 'detalle': detalle}
        ctx.alertas.append(Alerta('alerta', 'e2_cortado', detalle,
                                  'E2 se interrumpió y se descartó; el mes sale con la siguiente de orden_si_falla'))
        raise
    del X
    for s, m in zip(semillas, modelos):
        with archivos.escritura_atomica(carpeta / f'lgbm_{s}.txt') as tmp:
            tmp.write_text(m.model_to_string(), encoding='utf-8', newline='\n')
    info = {'origen': 'entrenado', 'meses': ventana, 'semillas': semillas, 'filas': filas,
            'segundos': round(perf_counter() - t0, 1)}
    archivos.guardar_json(info, carpeta / 'info.json')
    return modelos, info


def e2(ctx: Contexto, previas: dict) -> np.ndarray:
    modelos, info = reentrenar(ctx)      # TiempoAgotado sale como falla de E2 (ver produccion.py)
    ctx.info['E2'] = info
    return catalogo.predecir(modelos, ctx.X, ctx.cat.fraccion)


# --------------------------------------------------------------------------- E3
def e3(ctx: Contexto, previas: dict) -> np.ndarray:
    f, n = precios.factor(ctx.medianas_mes, ctx.cat.ref_precios, excluir=ctx.rotas_mes)
    if not (np.isfinite(f) and f > 0):
        raise ValueError('no se pudo calcular el índice de precios del mes')
    ctx.info['E3'] = {'factor': round(f, 4), 'variables': n}
    return catalogo.predecir(ctx.cat.modelos, precios.deflactar(ctx.X, ctx.cat.columnas, f), ctx.cat.fraccion)


# --------------------------------------------------------------------------- E4
def e4(ctx: Contexto, previas: dict) -> np.ndarray:
    usadas = [k for k in ('E1', 'E2', 'E3') if k in previas]
    if not usadas:
        raise ValueError('no hay estrategias para promediar')
    ctx.info['E4'] = {'promedia': usadas}
    return np.mean([previas[k] for k in usadas], axis=0)


# --------------------------------------------------------------------------- E5
def columnas_sin(columnas: list[str], variables) -> np.ndarray:
    """Índices de las columnas de features que no salen de `variables` (ni su nivel ni sus lags ni sus deltas)."""
    fuera = set(variables)
    return np.array([j for j, c in enumerate(columnas) if precios.base(c) not in fuera], dtype='int64')


def e5(ctx: Contexto, previas: dict) -> np.ndarray:
    """Mes roto: reentrena con la ventana de E2 sin las variables rotas del mes. Con el mismo tiempo
    límite que E2 (si se corta, falla y el mes sale con el siguiente respaldo)."""
    p = ctx.cfg['produccion']
    if not mes_roto(ctx):
        raise NoAplica('el mes no está roto')
    if not ctx.rotas_mes:
        raise NoAplica('el mes está roto por la cantidad de clientes, no por variables rotas')
    rotas = sorted(ctx.rotas_mes)
    semillas = ctx.cat.semillas[:ctx.cat.meta.get('semillas_e2', p['e2_semillas'])]
    quedan = columnas_sin(ctx.cat.columnas, rotas)
    nombres = [ctx.cat.columnas[j] for j in quedan]
    carpeta = Path(ctx.rutas.produccion) / 'modelos_e5' / str(ctx.mes)
    previa = archivos.leer_json(carpeta / 'info.json', {})
    if previa.get('sin') == rotas and (modelos := _cargar(carpeta, semillas)) is not None:   # mes reprocesado
        ctx.info['E5'] = previa | {'origen': 'reutilizado'}
        return catalogo.predecir(modelos, ctx.X[:, quedan], ctx.cat.fraccion)
    if ctx.minutos() > p['e5_minuto_limite']:
        raise NoAplica(f'ya pasaron {ctx.minutos():.1f} min (límite para empezar: {p["e5_minuto_limite"]})')
    ventana = meses_entrenables(ctx)[-p['e2_meses']:]
    if len(ventana) < p['e2_meses_minimos']:
        raise NoAplica(f'solo {len(ventana)} meses con target completo y sano (mínimo {p["e2_meses_minimos"]})')
    t0 = perf_counter()
    hora_limite = t0 + (p['e2_minuto_corte'] - ctx.minutos()) * 60
    X, y = ctx.hist.entrenamiento(ventana, ctx.cat.fraccion, ctx.cfg['bayesiana']['semilla'])
    X = X[:, quedan]
    filas = len(X)
    try:
        if perf_counter() > hora_limite:
            raise entrenar.TiempoAgotado('cortado antes del primer árbol')
        modelos = entrenar.semillerio(entrenar.dataset(X, y, nombres), ctx.cat.meta['hiperparametros'],
                                      ctx.cat.meta['arboles'], semillas, hora_limite=hora_limite)
    except entrenar.TiempoAgotado as e:
        detalle = f'el reentreno sin las variables rotas llegó al minuto {p["e2_minuto_corte"]} del mes ({e})'
        ctx.info['E5'] = {'origen': 'cortado', 'meses': ventana, 'filas': filas, 'sin': rotas, 'detalle': detalle}
        ctx.alertas.append(Alerta('alerta', 'e5_cortado', detalle,
                                  'E5 se interrumpió y se descartó; el mes sale con el siguiente respaldo'))
        raise
    del X
    for s, m in zip(semillas, modelos):
        with archivos.escritura_atomica(carpeta / f'lgbm_{s}.txt') as tmp:
            tmp.write_text(m.model_to_string(), encoding='utf-8', newline='\n')
    info = {'origen': 'entrenado', 'meses': ventana, 'semillas': semillas, 'filas': filas, 'sin': rotas,
            'columnas': len(quedan), 'segundos': round(perf_counter() - t0, 1)}
    archivos.guardar_json(info, carpeta / 'info.json')
    ctx.info['E5'] = info
    return catalogo.predecir(modelos, ctx.X[:, quedan], ctx.cat.fraccion)


@dataclass(frozen=True)
class Estrategia:
    nombre: str
    descripcion: str
    funcion: Callable[[Contexto, dict], np.ndarray]


ESTRATEGIAS = {e.nombre: e for e in [
    Estrategia('E1', 'Baseline: modelos de 2019 tal cual', e1),
    Estrategia('E2', 'Reentreno mensual con los últimos meses con target completo', e2),
    Estrategia('E3', 'Modelos de 2019 con los montos deflactados por un índice propio', e3),
    Estrategia('E4', 'Promedio de E1, E2 y E3', e4),
    Estrategia('E5', 'Mes roto: reentreno sin las variables rotas del mes', e5),
]}
