"""E3: índice de precios sacado de los propios datos del banco, sin IPC ni datos externos.

Para cada variable en pesos se toma la mediana de |x| entre los clientes que tienen ese producto
(x distinto de 0). El factor de un mes es la mediana, entre variables, de cuánto subió esa mediana
contra la del entrenamiento. Usar la mediana entre variables evita que una variable rara (un
límite que el banco sube de golpe, una variable rota) mueva el factor.

Deflactar = dividir por ese factor todas las columnas en pesos (nivel, lags y deltas) del mes a
puntuar, para que el modelo de 2019 vea montos "en pesos de 2019".
"""
import re

import numpy as np
import pandas as pd

PESOS = re.compile(r'^(m|Visa_m|Master_m)')
SUFIJO = re.compile(r'_(lag|delta)\d+$')


def es_pesos(variable: str) -> bool:
    return bool(PESOS.match(variable))


def base(columna: str) -> str:
    """Nombre de la variable original de una columna de features (sin _lag1, _delta2...)."""
    return SUFIJO.sub('', columna)


def medianas(df: pd.DataFrame, variables: list[str]) -> dict[str, float]:
    out = {}
    for v in variables:
        if not es_pesos(v):
            continue
        x = df[v].to_numpy(dtype='float64')
        x = np.abs(x[np.isfinite(x) & (x != 0)])
        out[v] = float(np.median(x)) if len(x) else float('nan')
    return out


def referencia(meses_df: list[pd.DataFrame], variables: list[str]) -> dict[str, float]:
    """Mediana de cada variable en el mes promedio del entrenamiento."""
    tabla = pd.DataFrame([medianas(df, variables) for df in meses_df])
    return {v: float(x) for v, x in tabla.mean(skipna=True).items() if np.isfinite(x) and x > 0}


def factor(medianas_mes: dict[str, float], ref: dict[str, float], excluir=()) -> tuple[float, int]:
    """(factor, cantidad de variables usadas). 1,30 = los montos subieron 30% desde el entrenamiento."""
    excluir = set(excluir)
    razones = [medianas_mes[v] / ref[v] for v in ref
               if v not in excluir and np.isfinite(medianas_mes.get(v, np.nan)) and medianas_mes[v] > 0]
    if not razones:
        return float('nan'), 0
    return float(np.median(razones)), len(razones)


def deflactar(X: np.ndarray, columnas: list[str], f: float) -> np.ndarray:
    idx = [j for j, c in enumerate(columnas) if es_pesos(base(c))]
    D = X.copy()
    D[:, idx] /= np.float32(f)
    return D
