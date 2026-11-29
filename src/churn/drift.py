"""PSI (Population Stability Index) contra la referencia de entrenamiento.

Intervalos: uno para los nulos, uno para el cero y los deciles de los valores distintos de cero.
La referencia (bordes y fracciones) se guarda en el catálogo, así producción no necesita los datos
de entrenamiento.
"""
import numpy as np

EPS = 1e-4


def _fracciones(x: np.ndarray, bordes: np.ndarray) -> np.ndarray:
    nulo = np.isnan(x)
    cero = x == 0
    resto = x[~nulo & ~cero]
    conteo = np.bincount(np.searchsorted(bordes, resto, side='right'), minlength=len(bordes) + 1)
    return np.concatenate([[nulo.sum(), cero.sum()], conteo]) / max(len(x), 1)


def referencia(x: np.ndarray) -> dict:
    x = np.asarray(x, dtype='float64')
    util = x[~np.isnan(x) & (x != 0)]
    bordes = np.unique(np.quantile(util, np.linspace(0.1, 0.9, 9))) if len(util) else np.array([])
    return {'bordes': bordes.tolist(), 'fracciones': _fracciones(x, bordes).tolist()}


def psi(ref: dict, x: np.ndarray) -> float:
    x = np.asarray(x, dtype='float64')
    r = np.clip(ref['fracciones'], EPS, None)
    t = np.clip(_fracciones(x, np.asarray(ref['bordes'])), EPS, None)
    return float(np.sum((t - r) * np.log(t / r)))


def semaforo(valor: float, amarillo: float, rojo: float) -> str:
    return 'rojo' if valor > rojo else 'amarillo' if valor > amarillo else 'verde'
