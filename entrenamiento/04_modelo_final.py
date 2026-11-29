"""Paso 04: reentreno final con todos los meses etiquetados de 2019 y catálogo versionado.

El catálogo (datos/catalogo/vNNN/) es todo lo que producción necesita (ver src/churn/catalogo.py).
"""
import subprocess

import pandas as pd

import _comun as c
from churn import archivos, catalogo

cfg = c.CFG
me = cfg['meses']
bo = archivos.leer_json(c.RESULTADOS / 'eleccion.json')     # hiperparámetros elegidos por la regla de tiempo
ev = archivos.leer_json(c.RESULTADOS / 'evaluacion.json')
if bo is None or ev is None:
    raise SystemExit('Correr antes los pasos 02, 02b y 03')
hist, variables = c.historia()
git = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=c.config.RAIZ, capture_output=True, text=True)
destino = catalogo.construir(
    c.config.CATALOGO, hist, cfg, bo, ev, me['final'], me['definicion_hasta'],
    pd.read_csv(c.DEFINICION / 'referencia_calidad.csv').set_index('variable'),
    extra={'git_commit': git.stdout.strip() or None, 'definicion': archivos.leer_json(c.DEFINICION / 'definicion.json'),
           'semillas_e2': bo['semillas_e2'], 'eleccion': bo})
cat = catalogo.cargar(c.config.CATALOGO, destino.name)
print(f'catálogo {cat.version}: {len(cat.modelos)} modelos, corte {cat.corte:.2%}')

imp = pd.Series(cat.importancia)
print('\nvariables más importantes:')
print(imp.sort_values(ascending=False).head(10).round(4).to_string())
print('\npeso en el modelo de las variables rotas de cada mes de 2019 (para calibrar max_importancia_rota):')
for m, r in sorted(hist.rotas.items()):
    if r:
        print(f'  {m}: {len(r):2d} variables, {imp.reindex(r).fillna(0).sum():.1%}')
