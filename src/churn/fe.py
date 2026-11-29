"""Feature engineering. ES EL ÚNICO LUGAR donde se calculan features: lo usan igual el
entrenamiento (mes por mes) y producción (solo el mes nuevo), así no pueden diferir.

Columnas, en este orden: las originales, lag1, lag2, delta1 y delta2 (5 x 152 = 760).
lag_k es el valor del MISMO cliente exactamente k meses antes en el calendario. Si no estaba ese
mes (cliente nuevo, hueco) queda en NA. Así alcanza con tener los meses t, t-1 y t-2.
"""
import numpy as np
import pandas as pd

ID = 'numero_de_cliente'
ORDENES = (1, 2)


def nombres(variables: list[str]) -> list[str]:
    out = list(variables)
    out += [f'{v}_lag{k}' for k in ORDENES for v in variables]
    out += [f'{v}_delta{k}' for k in ORDENES for v in variables]
    return out


def _alinear(ids: np.ndarray, anterior: pd.DataFrame | None, variables: list[str]) -> np.ndarray:
    """Valores del mes anterior para los clientes `ids`, en su mismo orden (NA si no está)."""
    out = np.full((len(ids), len(variables)), np.nan, dtype='float32')
    if anterior is None or len(anterior) == 0:
        return out
    pos = pd.Index(anterior[ID].to_numpy()).get_indexer(ids)
    esta = pos >= 0
    out[esta] = anterior[variables].to_numpy(dtype='float32')[pos[esta]]
    return out


def matriz_mes(actual: pd.DataFrame, anteriores: list[pd.DataFrame | None],
               variables: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """(ids, X) del mes `actual`. `anteriores` = [mes t-1, mes t-2]; None si no hay ese mes.
    Los meses se pasan ya limpios (variables rotas en NA, ver calidad.anular)."""
    assert len(anteriores) == len(ORDENES)
    assert not actual[ID].duplicated().any(), 'clientes duplicados en el mes'
    ids = actual[ID].to_numpy()
    n, p = len(ids), len(variables)
    X = np.empty((n, p * (1 + 2 * len(ORDENES))), dtype='float32')
    X[:, :p] = actual[variables].to_numpy(dtype='float32')
    for i, anterior in enumerate(anteriores):
        lag = _alinear(ids, anterior, variables)
        X[:, p * (1 + i):p * (2 + i)] = lag
        base = p * (1 + len(ORDENES) + i)
        X[:, base:base + p] = X[:, :p] - lag
    return ids, X
