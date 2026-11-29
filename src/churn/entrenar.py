"""Entrenamiento de LightGBM, común al pipeline offline y al reentreno mensual."""
import os

import lightgbm as lgb
import numpy as np

# deterministic + force_row_wise: la misma semilla da el mismo modelo.
# feature_pre_filter=False deja cambiar min_data_in_leaf sin rearmar el dataset en la bayesiana.
FIJOS = dict(objective='binary', metric='auc', bagging_freq=1, feature_pre_filter=False,
             deterministic=True, force_row_wise=True, verbosity=-1,
             num_threads=int(os.environ.get('CHURN_HILOS', '0')))


def dataset(X: np.ndarray, y: np.ndarray, nombres: list[str], referencia: lgb.Dataset | None = None) -> lgb.Dataset:
    """Se construye antes de entrenar y sin la semilla del modelo (los bins no dependen de ella)."""
    params = {k: FIJOS[k] for k in ('feature_pre_filter', 'verbosity', 'num_threads')}
    return lgb.Dataset(X, label=y, feature_name=nombres, reference=referencia, params=params,
                       free_raw_data=True).construct()


def semillerio(dtrain: lgb.Dataset, hiperparametros: dict, arboles: int, semillas: list[int]) -> list[lgb.Booster]:
    return [lgb.train({**FIJOS, **hiperparametros, 'seed': s}, dtrain, num_boost_round=arboles) for s in semillas]
