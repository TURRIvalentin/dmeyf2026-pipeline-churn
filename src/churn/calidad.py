"""Variables rotas y meses rotos.

Una variable está rota en un mes cuando se comporta como nunca: casi toda en cero, casi toda nula
o constante, cuando habitualmente no lo es. Tratamiento: ese mes la variable pasa a NA, tanto en
entrenamiento como en producción. Se descartó imputar con el mes anterior del cliente porque
inventa un delta igual a cero (parece "no cambió nada"), mientras que LightGBM sabe tratar el NA.

Límite del NA: en una variable que no tuvo NA al entrenar, LightGBM trata el NA como un 0 al
predecir, así que en el valor del mes el NA equivale al cero roto. Sí protege los lags y los deltas,
que tuvieron NA al entrenar (clientes nuevos). Por eso un mes roto sale con E5 (estrategias.py),
que reentrena sin las variables rotas.
"""
import numpy as np
import pandas as pd

from .alertas import Alerta


def perfil(df: pd.DataFrame, variables: list[str]) -> pd.DataFrame:
    """Por variable: fracción de valores distintos de cero, fracción de nulos y valores distintos."""
    filas = []
    for v in variables:
        x = df[v].to_numpy()
        nulo = np.isnan(x)
        filas.append((v, float(np.mean(~nulo & (x != 0))), float(nulo.mean()), int(len(np.unique(x[~nulo])))))
    return pd.DataFrame(filas, columns=['variable', 'no_cero', 'nulos', 'distintos']).set_index('variable')


def referencia(perfiles: dict[int, pd.DataFrame], cfg: dict) -> pd.DataFrame:
    """Valores habituales de cada variable a partir de varios meses. En dos pasadas, para que las
    celdas rotas no definan qué es normal: primero se compara contra el percentil 75 de los meses
    y después se toma la mediana de las celdas que quedaron sanas."""
    cubo = {c: pd.DataFrame({m: p[c] for m, p in perfiles.items()}) for c in ('no_cero', 'nulos', 'distintos')}
    primera = pd.DataFrame({'no_cero': cubo['no_cero'].quantile(0.75, axis=1),
                            'nulos': cubo['nulos'].quantile(0.25, axis=1),
                            'distintos': cubo['distintos'].quantile(0.75, axis=1)})
    sanas = pd.DataFrame({m: ~primera.index.isin(rotas(p, primera, cfg)) for m, p in perfiles.items()},
                         index=primera.index)
    return pd.DataFrame({c: cubo[c].where(sanas).median(axis=1).fillna(primera[c]) for c in cubo})


def rotas(perfil_mes: pd.DataFrame, ref: pd.DataFrame, cfg: dict) -> list[str]:
    """Variables rotas del mes comparando su perfil con la referencia."""
    r = ref.loc[perfil_mes.index]
    en_cero = (r.no_cero >= cfg['tipica_minima']) & (perfil_mes.no_cero < cfg['razon_rota'] * r.no_cero)
    nula = (r.nulos < 0.5) & (perfil_mes.nulos > cfg['nulos_rota'])
    constante = (r.distintos > cfg['distintos_minimos']) & (perfil_mes.distintos <= 1)
    return list(perfil_mes.index[en_cero | nula | constante])


def anular(df: pd.DataFrame, variables_rotas: list[str]) -> pd.DataFrame:
    """Copia del mes con las variables rotas en NA."""
    if not variables_rotas:
        return df
    out = df.copy()
    out[list(variables_rotas)] = np.float32(np.nan)
    return out


def evaluar_mes(n_filas: int, n_filas_anterior: int | None, variables_rotas: list[str],
                importancia: dict[str, float] | None, cfg: dict,
                mes_referencia: int | None = None) -> tuple[bool, list[Alerta]]:
    """(¿el mes está roto?, alertas). `importancia`: peso de cada variable en el modelo, suma 1.
    `n_filas_anterior`: clientes del último mes con una cantidad normal (`mes_referencia`)."""
    alertas, roto = [], False
    if n_filas_anterior:
        cambio = n_filas / n_filas_anterior - 1
        ref = f'de {mes_referencia}' if mes_referencia else 'del mes anterior'
        detalle = f'{n_filas:,} clientes contra {n_filas_anterior:,} {ref} ({cambio:+.1%})'
        if abs(cambio) > cfg['cambio_filas_roto']:
            roto = True
            alertas.append(Alerta('roto', 'cantidad_clientes', detalle,
                                  'mes roto: estrategia de respaldo y no se usa para reentrenar'))
        elif abs(cambio) > cfg['cambio_filas_alerta']:
            alertas.append(Alerta('alerta', 'cantidad_clientes', detalle, 'se sigue normalmente'))
    if variables_rotas:
        peso = sum((importancia or {}).get(v, 0.0) for v in variables_rotas)
        detalle = (f'{len(variables_rotas)} variables rotas ({peso:.1%} de la importancia del modelo): '
                   f'{variables_rotas[:15]}')
        if len(variables_rotas) > cfg['max_variables_rotas'] or peso > cfg['max_importancia_rota']:
            roto = True
            alertas.append(Alerta('roto', 'variables_rotas', detalle,
                                  'mes roto: estrategia de respaldo y no se usa para reentrenar'))
        else:
            alertas.append(Alerta('alerta', 'variables_rotas', detalle, 'se pasaron a NA'))
    return roto, alertas
