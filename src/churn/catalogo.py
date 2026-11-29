"""Catálogo versionado (datos/catalogo/vNNN/): todo lo que producción necesita de un entrenamiento.

modelos/lgbm_<semilla>.txt   modelos LightGBM
importancias.csv             peso de cada variable original (nivel + lags + deltas)
referencia_calidad.csv       valores habituales de cada variable (para detectar variables rotas)
referencia_drift.json        bordes y fracciones para el PSI de cada variable
referencia_precios.json      mediana de cada variable en pesos en el entrenamiento (para E3)
catalogo.json                hiperparámetros, corte, columnas, meses, evaluación y versiones.
                             Se escribe último: una carpeta sin este archivo está incompleta.
"""
import platform
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import archivos, drift, entrenar, fe, modelo, precios

CUANTILES = [0, .001, .01, .05, .1, .25, .5, .75, .9, .95, .99, .999, 1]


def predecir(modelos: list[lgb.Booster], X: np.ndarray, fraccion: float) -> np.ndarray:
    """Promedio de las semillas, corregido por el undersampling."""
    return modelo.calibrar(np.mean([m.predict(X) for m in modelos], axis=0), fraccion)


def _versiones(raiz: Path) -> list[Path]:
    return sorted(p for p in Path(raiz).glob('v[0-9][0-9][0-9]') if (p / 'catalogo.json').exists())


def construir(raiz: Path, hist, cfg: dict, bo: dict, ev: dict, meses_final: list[int], mes_referencia: int,
              ref_calidad: pd.DataFrame, extra: dict | None = None) -> Path:
    """Entrena el modelo final con `meses_final` y escribe una versión nueva del catálogo."""
    variables = hist.variables
    columnas = fe.nombres(variables)
    fraccion = cfg['modelo']['fraccion_continua']
    semillas = cfg['modelo']['semillas']
    raiz = Path(raiz)
    previas = [int(p.name[1:]) for p in raiz.glob('v[0-9][0-9][0-9]')] if raiz.exists() else []
    destino = raiz / f'v{max(previas, default=0) + 1:03d}'
    (destino / 'modelos').mkdir(parents=True)

    X, y = hist.entrenamiento(meses_final, fraccion, cfg['bayesiana']['semilla'])
    filas = len(X)
    modelos = entrenar.semillerio(entrenar.dataset(X, y, columnas), bo['hiperparametros'], bo['arboles'], semillas)
    del X
    for s, m in zip(semillas, modelos):
        with archivos.escritura_atomica(destino / 'modelos' / f'lgbm_{s}.txt') as tmp:
            tmp.write_text(m.model_to_string(), encoding='utf-8', newline='\n')

    # control: lo que producción va a leer del disco tiene que predecir igual que lo recién entrenado
    _, X_ref = hist.matriz(mes_referencia)
    crudas = [m.predict(X_ref) for m in modelos]
    for s, p_memoria in zip(semillas, crudas):
        guardado = lgb.Booster(model_file=str(destino / 'modelos' / f'lgbm_{s}.txt'))
        assert np.allclose(guardado.predict(X_ref), p_memoria), f'el modelo guardado de la semilla {s} no predice igual'
    p_ref = modelo.calibrar(np.mean(crudas, axis=0), fraccion)

    # importancia por variable original: junta su nivel, lags y deltas
    g = np.mean([m.feature_importance('gain') / max(m.feature_importance('gain').sum(), 1e-12) for m in modelos], axis=0)
    imp = pd.Series(g, index=columnas).groupby(precios.base).sum().reindex(variables).fillna(0)
    archivos.guardar_csv(imp.sort_values(ascending=False).rename('importancia').rename_axis('variable').reset_index(),
                         destino / 'importancias.csv')

    # referencias de drift y de precios: los meses del entrenamiento final, sin las celdas rotas
    limpios = [hist.mes(m) for m in meses_final]
    archivos.guardar_json({v: drift.referencia(np.concatenate([d[v].to_numpy() for d in limpios])) for v in variables},
                          destino / 'referencia_drift.json')
    archivos.guardar_json(precios.referencia(limpios, variables), destino / 'referencia_precios.json')
    archivos.guardar_csv(ref_calidad.reset_index(), destino / 'referencia_calidad.csv')

    archivos.guardar_json({
        'version': destino.name, 'creado': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'meses_entrenamiento': meses_final, 'filas': filas, 'fraccion_continua': fraccion, 'semillas': semillas,
        'hiperparametros': bo['hiperparametros'], 'arboles': bo['arboles'], 'corte': ev['corte'], 'evaluacion': ev,
        'variables': variables, 'columnas': columnas,
        'referencia_scores': {'mes': mes_referencia, 'cuantiles': CUANTILES,
                              'valores': np.quantile(p_ref, CUANTILES).tolist(), 'media': float(p_ref.mean()),
                              'drift': drift.referencia(p_ref)},
        'versiones': {'python': platform.python_version(), 'lightgbm': lgb.__version__, 'numpy': np.__version__},
        'config': cfg, **(extra or {}),
    }, destino / 'catalogo.json')
    return destino


@dataclass
class Catalogo:
    ruta: Path
    meta: dict
    modelos: list
    importancia: dict
    ref_calidad: pd.DataFrame
    ref_drift: dict
    ref_precios: dict

    @property
    def variables(self): return self.meta['variables']
    @property
    def columnas(self): return self.meta['columnas']
    @property
    def corte(self): return float(self.meta['corte'])
    @property
    def fraccion(self): return float(self.meta['fraccion_continua'])
    @property
    def semillas(self): return list(self.meta['semillas'])
    @property
    def version(self): return self.meta['version']


def cargar(raiz: Path, version: str | None = None) -> Catalogo:
    disponibles = _versiones(raiz)
    if version:
        disponibles = [p for p in disponibles if p.name == version]
    if not disponibles:
        raise FileNotFoundError(f'no hay un catálogo completo en {raiz} (correr entrenamiento/04_modelo_final.py)')
    ruta = disponibles[-1]
    meta = archivos.leer_json(ruta / 'catalogo.json')
    modelos = [lgb.Booster(model_file=str(ruta / 'modelos' / f'lgbm_{s}.txt')) for s in meta['semillas']]
    imp = pd.read_csv(ruta / 'importancias.csv').set_index('variable').importancia.to_dict()
    return Catalogo(ruta, meta, modelos, imp, pd.read_csv(ruta / 'referencia_calidad.csv').set_index('variable'),
                    archivos.leer_json(ruta / 'referencia_drift.json'), archivos.leer_json(ruta / 'referencia_precios.json'))
