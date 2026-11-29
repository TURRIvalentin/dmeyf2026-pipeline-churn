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
    motivo = None
    if ctx.minutos() > p['e2_minuto_limite']:
        motivo = f'ya pasaron {ctx.minutos():.1f} min (límite para empezar a reentrenar: {p["e2_minuto_limite"]})'
    elif len(ventana) < p['e2_meses_minimos']:
        motivo = f'solo {len(ventana)} meses con target completo y sano (mínimo {p["e2_meses_minimos"]})'
    if motivo:
        previo = _anterior(ctx, semillas)
        if previo is None:
            raise RuntimeError(f'no se reentrenó ({motivo}) y no hay un modelo E2 anterior')
        ctx.alertas.append(Alerta('alerta', 'e2_sin_reentreno', motivo, f'E2 usó el modelo reentrenado en {previo[0]}'))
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
]}
