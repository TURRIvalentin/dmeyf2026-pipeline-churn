"""Paso 02b: elige los hiperparámetros con la regla de tiempo (docs/regla_tiempo.md).

Elige, entre las combinaciones (intento de la bayesiana, semillas de E2) cuyo reentreno E2 entra en
el presupuesto estimado para la VM, la de mayor AUC de validación; a igual AUC, la de más semillas.
Solo mira el AUC de validación y tiempos: el mes de test no se predice ni se evalúa.
Se corre en la VM (factor_vm = 1): la medición ya es en la máquina de producción.

Sale: datos/resultados/eleccion.json (lo usan los pasos 03 y 04) y eleccion_tiempos.csv.
"""
import os
from time import perf_counter

import _comun as c

t = c.CFG['tiempo']
os.environ['CHURN_HILOS'] = str(t['hilos_medicion'])   # antes de importar entrenar: los hilos de la VM

import lightgbm as lgb  # noqa: E402
import optuna  # noqa: E402
import pandas as pd  # noqa: E402

from churn import archivos, entrenar, fe  # noqa: E402

cfg = c.CFG
me = cfg['meses']
bo = archivos.leer_json(c.RESULTADOS / 'bayesiana.json')
if bo is None:
    raise SystemExit('Falta la bayesiana: correr antes entrenamiento/02_optimizar.py')
estudio = optuna.load_study(study_name=bo['estudio'],
                            storage=f'sqlite:///{(c.config.OPTUNA / "estudio.db").as_posix()}')
candidatos = sorted([x for x in estudio.trials if x.state == optuna.trial.TrialState.COMPLETE],
                    key=lambda x: x.value, reverse=True)

hist, variables = c.historia()
t0 = perf_counter()
X, y = hist.entrenamiento(me['final'], cfg['modelo']['fraccion_continua'], cfg['bayesiana']['semilla'])
dtrain = entrenar.dataset(X, y, fe.nombres(variables))
t_datos = perf_counter() - t0
filas = len(X)
del X
print(f'ventana de E2 ({len(me["final"])} meses, {filas:,} filas): matriz y dataset en {t_datos:.0f}s, '
      f'con {t["hilos_medicion"]} hilos', flush=True)

factor = t['factor_vm'] * t['factor_crecimiento']
medidos: dict[int, float] = {}


def segundos_por_arbol(intento) -> float:
    if intento.number not in medidos:
        n = min(t['arboles_medicion'], intento.user_attrs['arboles'])
        t1 = perf_counter()
        lgb.train({**entrenar.FIJOS, **intento.params, 'seed': cfg['bayesiana']['semilla']}, dtrain, num_boost_round=n)
        medidos[intento.number] = (perf_counter() - t1) / n
        print(f'  intento {intento.number:3d}: AUC {intento.value:.5f} | {intento.user_attrs["arboles"]:4d} árboles | '
              f'{medidos[intento.number]:.3f} s/árbol', flush=True)
    return medidos[intento.number]


def minutos_vm(intento, semillas: int) -> float:
    return (t_datos + segundos_por_arbol(intento) * intento.user_attrs['arboles'] * semillas) * factor / 60


# Regla (versión 2): entre todas las combinaciones (intento, semillas) que entran en el presupuesto,
# la de mayor AUC de validación; a igual AUC, la de más semillas. Se recorre de mayor a menor AUC:
# el primer intento que entra con alguna cantidad de semillas es el elegido (los anteriores no
# entran ni con la mínima), salvo empates exactos de AUC, que se siguen midiendo.
print(f'presupuesto de E2: {t["presupuesto_e2_minutos"]} min en la VM, semillas posibles '
      f'{t["semillas_e2_posibles"]}', flush=True)
posibles = []
for intento in candidatos:
    if posibles and intento.value < posibles[0][0].value:
        break
    for semillas in sorted(t['semillas_e2_posibles'], reverse=True):
        estimado = minutos_vm(intento, semillas)
        if estimado <= t['presupuesto_e2_minutos']:
            posibles.append((intento, semillas, estimado))
            break
if not posibles:
    raise SystemExit('Ningún intento entra en el presupuesto ni con '
                     f'{min(t["semillas_e2_posibles"])} semillas: hay que discutir una VM más grande')

intento, semillas, estimado = max(posibles, key=lambda x: (x[0].value, x[1]))
tabla = pd.DataFrame([{'intento': x.number, 'auc_validacion': x.value, 'arboles': x.user_attrs['arboles'],
                       'segundos_por_arbol': medidos[x.number],
                       **{f'minutos_vm_{s}_semillas': minutos_vm(x, s) for s in t['semillas_e2_posibles']}}
                      for x in candidatos if x.number in medidos])
archivos.guardar_csv(tabla, c.RESULTADOS / 'eleccion_tiempos.csv')
archivos.guardar_json({
    'regla': 'docs/regla_tiempo.md', 'estudio': bo['estudio'], 'intento': intento.number,
    'auc_validacion': intento.value, 'arboles': intento.user_attrs['arboles'], 'hiperparametros': intento.params,
    'semillas_e2': semillas, 'minutos_e2_vm_estimados': round(estimado, 2),
    'mejor_auc_bayesiana': {'intento': bo['intento'], 'auc_validacion': bo['auc_validacion'], 'arboles': bo['arboles'],
                            'minutos_e2_vm_estimados_5_semillas': round(minutos_vm(candidatos[0], 5), 2)},
    'medicion': {'filas': filas, 'segundos_datos': round(t_datos, 1), **t},
}, c.RESULTADOS / 'eleccion.json')
print(f'\nelegido: intento {intento.number}, AUC {intento.value:.5f} ({candidatos[0].value - intento.value:.5f} menos '
      f'que el mejor), {intento.user_attrs["arboles"]} árboles, {semillas} semillas para E2, '
      f'~{estimado:.1f} min estimados en la VM')
