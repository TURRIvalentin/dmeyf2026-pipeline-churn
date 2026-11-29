"""Paso 04: reentreno final con todos los meses etiquetados y catálogo versionado.

El catálogo (datos/catalogo/vNNN/) es todo lo que producción necesita: modelos, hiperparámetros,
corte, columnas, y las referencias para detectar variables rotas, drift y cambios en los scores.
"""
import platform
import subprocess
from datetime import datetime, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd

import _comun as c
from churn import archivos, drift, entrenar, fe, modelo

cfg = c.CFG
me, semillas = cfg['meses'], cfg['modelo']['semillas']
fraccion = cfg['modelo']['fraccion_continua']
bo = archivos.leer_json(c.RESULTADOS / 'bayesiana.json')
ev = archivos.leer_json(c.RESULTADOS / 'evaluacion.json')
if bo is None or ev is None:
    raise SystemExit('Correr antes los pasos 02 y 03')
hist, variables = c.historia()
nombres = fe.nombres(variables)

previas = [int(p.name[1:]) for p in c.config.CATALOGO.glob('v[0-9][0-9][0-9]')] if c.config.CATALOGO.exists() else []
version = f'v{max(previas, default=0) + 1:03d}'
destino = c.config.CATALOGO / version
(destino / 'modelos').mkdir(parents=True)

X, y = hist.entrenamiento(me['final'], fraccion, cfg['bayesiana']['semilla'])
filas = len(X)
modelos = entrenar.semillerio(entrenar.dataset(X, y, nombres), bo['hiperparametros'], bo['arboles'], semillas)
del X
for s, m in zip(semillas, modelos):
    with archivos.escritura_atomica(destino / 'modelos' / f'lgbm_{s}.txt') as tmp:
        tmp.write_text(m.model_to_string(), encoding='utf-8', newline='\n')

# importancia por variable original: junta su nivel, lags y deltas
ganancias = np.mean([m.feature_importance('gain') / m.feature_importance('gain').sum() for m in modelos], axis=0)
imp = pd.Series(ganancias, index=nombres).groupby(lambda n: n.split('_lag')[0].split('_delta')[0]).sum()
archivos.guardar_csv(imp.sort_values(ascending=False).rename('importancia').rename_axis('variable').reset_index(),
                     destino / 'importancias.csv')

# referencia de drift: los meses del reentreno, ya sin las celdas rotas
niveles = {v: [] for v in variables}
for m in me['final']:
    df = hist.mes(m)
    for v in variables:
        niveles[v].append(df[v].to_numpy())
archivos.guardar_json({v: drift.referencia(np.concatenate(x)) for v, x in niveles.items()},
                      destino / 'referencia_drift.json')
archivos.guardar_csv(pd.read_csv(c.DEFINICION / 'referencia_calidad.csv'), destino / 'referencia_calidad.csv')

# referencia de scores: el último mes de 2019, que ningún modelo usó para entrenar
_, X_ref = hist.matriz(me['definicion_hasta'])
crudas = [m.predict(X_ref) for m in modelos]
# control: lo que producción va a leer del disco tiene que predecir igual que lo recién entrenado
for s, p_memoria in zip(semillas, crudas):
    guardado = lgb.Booster(model_file=str(destino / 'modelos' / f'lgbm_{s}.txt'))
    assert np.allclose(guardado.predict(X_ref), p_memoria), f'el modelo guardado de la semilla {s} no predice igual'
p = modelo.calibrar(np.mean(crudas, axis=0), fraccion)
niveles_q = [0, .001, .01, .05, .1, .25, .5, .75, .9, .95, .99, .999, 1]
referencia_scores = {'mes': me['definicion_hasta'], 'cuantiles': niveles_q,
                     'valores': np.quantile(p, niveles_q).tolist(), 'media': float(p.mean())}

git = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=c.config.RAIZ, capture_output=True, text=True)
archivos.guardar_json({
    'version': version, 'creado': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    'git_commit': git.stdout.strip() or None, 'meses_entrenamiento': me['final'], 'filas': filas,
    'fraccion_continua': fraccion, 'semillas': semillas, 'hiperparametros': bo['hiperparametros'],
    'arboles': bo['arboles'], 'corte': ev['corte'], 'evaluacion': ev, 'variables': variables, 'columnas': nombres,
    'referencia_scores': referencia_scores, 'definicion': archivos.leer_json(c.DEFINICION / 'definicion.json'),
    'versiones': {'python': platform.python_version(), 'lightgbm': lgb.__version__, 'numpy': np.__version__},
    'config': cfg,
}, destino / 'catalogo.json')   # se escribe último: un catálogo sin este archivo está incompleto

print(f'catálogo {version}: {len(modelos)} modelos, {filas:,} filas, corte {ev["corte"]:.2%}')
print('\npeso en el modelo de las variables rotas de cada mes de 2019 (para calibrar max_importancia_rota):')
for m, r in sorted(hist.rotas.items()):
    if r:
        print(f'  {m}: {len(r):2d} variables, {imp.reindex(r).fillna(0).sum():.1%}')
