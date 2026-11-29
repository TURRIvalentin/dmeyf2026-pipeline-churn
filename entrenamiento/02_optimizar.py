"""Paso 02: optimización bayesiana (Optuna, TPE). Maximiza AUC en el mes de validación.

El estudio queda en datos/optuna/estudio.db: si se corta, al volver a correr sigue donde quedó.
El mes de test no se carga.

Uso: python entrenamiento/02_optimizar.py [--intentos N]
"""
import argparse
from time import time

import lightgbm as lgb
import optuna

import _comun as c
from churn import archivos, entrenar, fe, modelo

cfg = c.CFG
b, me = cfg['bayesiana'], cfg['meses']
ap = argparse.ArgumentParser()
ap.add_argument('--intentos', type=int, default=b['intentos'])
intentos = ap.parse_args().intentos

hist, variables = c.historia()
nombres = fe.nombres(variables)
fraccion = cfg['modelo']['fraccion_continua']
X, y = hist.entrenamiento(me['bo_entrenamiento'], fraccion, b['semilla'])
ids_v, X_v = hist.matriz(me['validacion'])
y_v = modelo.positivos(hist.clase(me['validacion'], ids_v))
print(f'entrena {me["bo_entrenamiento"]}: {len(X):,} filas ({int(y.sum()):,} positivas), valida {me["validacion"]}: '
      f'{len(X_v):,} filas, {len(nombres)} columnas', flush=True)
dtrain = entrenar.dataset(X, y, nombres)
dval = entrenar.dataset(X_v, y_v, nombres, dtrain)
del X, X_v


def objetivo(trial: optuna.Trial) -> float:
    params = {
        'num_leaves': trial.suggest_int('num_leaves', *b['num_leaves'], log=True),
        'learning_rate': trial.suggest_float('learning_rate', *b['learning_rate'], log=True),
        'min_data_in_leaf': trial.suggest_int('min_data_in_leaf', *b['min_data_in_leaf'], log=True),
        'feature_fraction': trial.suggest_float('feature_fraction', *b['feature_fraction']),
        'bagging_fraction': trial.suggest_float('bagging_fraction', *b['bagging_fraction']),
    }
    t0 = time()
    m = lgb.train({**entrenar.FIJOS, **params, 'seed': b['semilla']}, dtrain, num_boost_round=b['max_rondas'],
                  valid_sets=[dval], valid_names=['val'],
                  callbacks=[lgb.early_stopping(b['early_stopping'], verbose=False)])
    auc = m.best_score['val']['auc']
    trial.set_user_attr('arboles', int(m.best_iteration))
    print(f'intento {trial.number:3d}: AUC {auc:.5f} | {m.best_iteration:4d} árboles | {time() - t0:.0f}s', flush=True)
    return auc


c.config.OPTUNA.mkdir(parents=True, exist_ok=True)
optuna.logging.set_verbosity(optuna.logging.WARNING)
# el nombre incluye lo que define el problema: si cambia el esquema, no se mezclan estudios
nombre = f'val{me["validacion"]}_desde{me["bo_entrenamiento"][0]}_hasta{me["bo_entrenamiento"][-1]}_f{fraccion}'
estudio = optuna.create_study(direction='maximize', study_name=nombre, load_if_exists=True,
                              storage=f'sqlite:///{(c.config.OPTUNA / "estudio.db").as_posix()}',
                              sampler=optuna.samplers.TPESampler(seed=b['semilla']))
hechos = len([t for t in estudio.trials if t.state == optuna.trial.TrialState.COMPLETE])
print(f'estudio {nombre}: {hechos} intentos hechos, objetivo {intentos}', flush=True)
estudio.optimize(objetivo, n_trials=max(0, intentos - hechos))
mejor = estudio.best_trial
archivos.guardar_json({'estudio': nombre, 'intento': mejor.number, 'auc_validacion': mejor.value,
                       'arboles': mejor.user_attrs['arboles'], 'hiperparametros': mejor.params,
                       'intentos': len(estudio.trials)}, c.RESULTADOS / 'bayesiana.json')
print(f'mejor: intento {mejor.number}, AUC {mejor.value:.5f}, {mejor.params}')
