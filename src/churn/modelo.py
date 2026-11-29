"""Métricas, corte, undersampling y saneo de probabilidades."""
import numpy as np
from scipy.stats import rankdata

from .alertas import Alerta

POSITIVAS = ('BAJA+1', 'BAJA+2')


def positivos(clase: np.ndarray) -> np.ndarray:
    return np.isin(clase, POSITIVAS).astype('int8')


def auc(y: np.ndarray, p: np.ndarray) -> float:
    r = rankdata(p)
    n1 = int(np.sum(y))
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return float('nan')
    return float((r[np.asarray(y) == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def muestra(ids: np.ndarray, clase: np.ndarray, mes: int, fraccion: float, semilla: int) -> np.ndarray:
    """Máscara de filas para entrenar: todas las BAJA y una fracción de las CONTINUA. El sorteo
    depende de (cliente, mes, semilla), no del orden de las filas: es reproducible en cualquier
    máquina."""
    if fraccion >= 1:
        return np.ones(len(ids), dtype=bool)
    z = np.asarray(ids, dtype='uint64') * np.uint64(0x9E3779B97F4A7C15)
    z ^= np.uint64(((mes * 1_000_003 + semilla) * 0xBF58476D1CE4E5B9) % 2 ** 64)   # en enteros de Python
    for corrimiento, factor in ((30, 0xBF58476D1CE4E5B9), (27, 0x94D049BB133111EB)):
        z = (z ^ (z >> np.uint64(corrimiento))) * np.uint64(factor)
    z ^= z >> np.uint64(31)
    sorteo = z.astype('float64') / 2.0 ** 64
    return np.isin(clase, POSITIVAS) | (sorteo < fraccion)


def calibrar(p: np.ndarray, fraccion: float) -> np.ndarray:
    """Deshace el efecto del undersampling sobre la probabilidad (no cambia el orden)."""
    if fraccion >= 1:
        return p
    return p * fraccion / (p * fraccion + (1 - p))


def sanear(p: np.ndarray) -> tuple[np.ndarray, list[Alerta]]:
    """Probabilidades válidas: NaN o infinito pasan a 0 (no se envía) y se recorta a [0, 1]."""
    p = np.array(p, dtype='float64')
    alertas = []
    malas = ~np.isfinite(p)
    fuera = np.isfinite(p) & ((p < 0) | (p > 1))
    if malas.any():
        alertas.append(Alerta('alerta', 'probabilidad_nan', f'{int(malas.sum())} probabilidades NaN o infinitas',
                              'quedaron en 0 (no se les envía)'))
        p[malas] = 0.0
    if fuera.any():
        alertas.append(Alerta('alerta', 'probabilidad_fuera_de_rango', f'{int(fuera.sum())} fuera de [0, 1]',
                              'se recortaron'))
    return np.clip(p, 0, 1), alertas


def fracciones_de_corte(cfg: dict) -> np.ndarray:
    return np.arange(cfg['minimo'], cfg['maximo'] + cfg['paso'] / 2, cfg['paso']).round(6)


def enviar(ids: np.ndarray, p: np.ndarray, fraccion: float) -> np.ndarray:
    """1 para la fracción de clientes con más probabilidad. Los empates se resuelven por cliente."""
    k = int(round(fraccion * len(p)))
    orden = np.lexsort((ids, -p))
    out = np.zeros(len(p), dtype='int8')
    out[orden[:k]] = 1
    return out


def curva_ganancia(p: np.ndarray, clase: np.ndarray, fracciones: np.ndarray, cfg: dict,
                   ids: np.ndarray | None = None) -> np.ndarray:
    """Ganancia al enviar cada fracción de clientes. Solo BAJA+2 suma.
    Con `ids`, los empates se resuelven por cliente, igual que en `enviar`."""
    orden = np.argsort(-p, kind='stable') if ids is None else np.lexsort((ids, -p))
    g = np.where(np.asarray(clase)[orden] == 'BAJA+2', cfg['acierto'], -cfg['estimulo']).astype('int64')
    acumulada = np.concatenate([[0], np.cumsum(g)])
    return acumulada[np.rint(fracciones * len(p)).astype(int)]
