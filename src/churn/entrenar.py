"""Entrenamiento de LightGBM, común al pipeline offline y al reentreno mensual."""
import os
from time import perf_counter

import lightgbm as lgb
import numpy as np

# deterministic + force_row_wise: la misma semilla da el mismo modelo.
# feature_pre_filter=False deja cambiar min_data_in_leaf sin rearmar el dataset en la bayesiana.
FIJOS = dict(objective='binary', metric='auc', bagging_freq=1, feature_pre_filter=False,
             deterministic=True, force_row_wise=True, verbosity=-1,
             num_threads=int(os.environ.get('CHURN_HILOS', '0')))


class TiempoAgotado(Exception):
    """El entrenamiento llegó a su hora límite y se interrumpió."""


def _corte(hora_limite: float):
    """Callback de LightGBM: se fija después de cada árbol si ya pasó la hora límite."""
    def callback(env):
        if perf_counter() > hora_limite:
            raise TiempoAgotado(f'cortado en el árbol {env.iteration + 1} de {env.end_iteration}')
    return callback


def dataset(X: np.ndarray, y: np.ndarray, nombres: list[str], referencia: lgb.Dataset | None = None) -> lgb.Dataset:
    """Se construye antes de entrenar y sin la semilla del modelo (los bins no dependen de ella)."""
    params = {k: FIJOS[k] for k in ('feature_pre_filter', 'verbosity', 'num_threads')}
    return lgb.Dataset(X, label=y, feature_name=nombres, reference=referencia, params=params,
                       free_raw_data=True).construct()


def semillerio(dtrain: lgb.Dataset, hiperparametros: dict, arboles: int, semillas: list[int],
               hora_limite: float | None = None) -> list[lgb.Booster]:
    """Un modelo por semilla. Con hora_limite (perf_counter), lanza TiempoAgotado si no llega."""
    callbacks = [_corte(hora_limite)] if hora_limite is not None else None
    return [lgb.train({**FIJOS, **hiperparametros, 'seed': s}, dtrain, num_boost_round=arboles, callbacks=callbacks)
            for s in semillas]
