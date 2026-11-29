"""Datos sintéticos para los tests (no usan datos del banco)."""
import numpy as np
import pandas as pd

VARIABLES = ['cliente_edad', 'ctrx_quarter', 'mcuentas_saldo', 'mpayroll', 'active_quarter']


def mes_sintetico(mes: int, ids, semilla: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(semilla + mes)
    n = len(ids)
    df = pd.DataFrame({'numero_de_cliente': np.asarray(ids, dtype='int64'), 'foto_mes': np.int32(mes)})
    df['cliente_edad'] = rng.integers(20, 80, n)
    df['ctrx_quarter'] = rng.integers(0, 300, n)
    df['mcuentas_saldo'] = rng.normal(50_000, 20_000, n).round(2)
    df['mpayroll'] = np.where(rng.random(n) < 0.5, 0.0, rng.normal(80_000, 10_000, n).round(2))
    df['active_quarter'] = (rng.random(n) < 0.9).astype(int)
    for v in VARIABLES:
        df[v] = df[v].astype('float32')
    return df


def escribir(df: pd.DataFrame, ruta, **opciones) -> None:
    df.to_csv(ruta, index=False, lineterminator='\n', **opciones)
