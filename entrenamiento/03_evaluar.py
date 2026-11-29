"""Paso 03: elige el corte en validación y compara las estrategias en test. El test no elige nada.

1. Validación: entrena con bo_entrenamiento (todas las semillas), predice el mes de validación y
   toma como corte la proporción que maximiza la curva de ganancia PROMEDIO de las semillas.
2. Test (201910), con ese corte. Dentro de 2019 se puede armar un análogo de cada estrategia:
     E1  modelo entrenado con 201901-201906 (el de validación), aplicado tal cual: 4 meses de edad
     E2  modelo reentrenado con 201901-201908 (lo último con target completo): 2 meses de edad
     E3  el modelo de E1 con los montos de 201910 deflactados por el índice propio de precios
     E4  promedio de las tres
   Mismas semillas en las cuatro: la comparación es pareada por semilla.

Sale: datos/resultados/evaluacion.json y las curvas en datos/resultados/curvas.csv.
"""
from time import perf_counter

import numpy as np
import pandas as pd

import _comun as c
from churn import archivos, catalogo, entrenar, fe, modelo, precios

cfg = c.CFG
me, semillas = cfg['meses'], cfg['modelo']['semillas']
fraccion = cfg['modelo']['fraccion_continua']
bo = archivos.leer_json(c.RESULTADOS / 'eleccion.json')     # hiperparámetros elegidos por la regla de tiempo
if bo is None:
    raise SystemExit('Falta la elección: correr antes entrenamiento/02_optimizar.py y 02b_elegir.py')
print(f'hiperparámetros del intento {bo["intento"]} ({bo["arboles"]} árboles), elegido por la regla de tiempo', flush=True)
hist, variables = c.historia()
nombres = fe.nombres(variables)
cortes = modelo.fracciones_de_corte(cfg['corte'])
g = cfg['ganancia']


def modelos_de(meses_train):
    t0 = perf_counter()
    X, y = hist.entrenamiento(meses_train, fraccion, cfg['bayesiana']['semilla'])
    d = entrenar.dataset(X, y, nombres)
    t1 = perf_counter()
    modelos = entrenar.semillerio(d, bo['hiperparametros'], bo['arboles'], semillas)
    print(f'{meses_train[0]}-{meses_train[-1]}: {len(X):,} filas | datos {t1 - t0:.0f}s | '
          f'{len(semillas)} semillas {perf_counter() - t1:.0f}s', flush=True)
    return modelos


# 1. corte en validación
modelos_val = modelos_de(me['bo_entrenamiento'])
ids_v, X_v = hist.matriz(me['validacion'])
clase_v = hist.clase(me['validacion'], ids_v)
curvas_v = np.array([modelo.curva_ganancia(m.predict(X_v), clase_v, cortes, g) for m in modelos_val])
i = int(np.argmax(curvas_v.mean(axis=0)))
corte = float(cortes[i])
print(f'corte elegido en {me["validacion"]}: {corte:.2%} de los clientes '
      f'(ganancia media {curvas_v.mean(axis=0)[i] / 1e6:.1f}M)', flush=True)
del X_v

# 2. estrategias en test
modelos_test = modelos_de(me['test_entrenamiento'])
ids_t, X_t = hist.matriz(me['test'])
clase_t = hist.clase(me['test'], ids_t)
y_t = modelo.positivos(clase_t)
ref = precios.referencia([hist.mes(m) for m in me['bo_entrenamiento']], variables)
factor, n_var = precios.factor(precios.medianas(hist.mes(me['test']), variables), ref, hist.rotas.get(me['test'], []))
X_d = precios.deflactar(X_t, nombres, factor)
print(f'índice de precios propio de {me["test"]} contra {me["bo_entrenamiento"][0]}-{me["bo_entrenamiento"][-1]}: '
      f'{factor:.3f} ({n_var} variables)', flush=True)

por_semilla = {'E1': [], 'E2': [], 'E3': [], 'E4': []}
for mv, mt in zip(modelos_val, modelos_test):
    p = {'E1': catalogo.predecir([mv], X_t, fraccion), 'E2': catalogo.predecir([mt], X_t, fraccion),
         'E3': catalogo.predecir([mv], X_d, fraccion)}
    p['E4'] = np.mean([p['E1'], p['E2'], p['E3']], axis=0)
    for k, v in p.items():
        por_semilla[k].append(v)

filas, curvas_t = [], {}
for k, lista in por_semilla.items():
    ganancias = np.array([modelo.curva_ganancia(v, clase_t, cortes, g)[i] for v in lista])
    ensamble = np.mean(lista, axis=0)
    curvas_t[k] = modelo.curva_ganancia(ensamble, clase_t, cortes, g)
    filas.append({'estrategia': k, 'ganancia_media': float(ganancias.mean()), 'desvio': float(ganancias.std(ddof=1)),
                  'ganancia_ensamble': float(curvas_t[k][i]), 'auc_ensamble': modelo.auc(y_t, ensamble),
                  'gana_a_E1_en': int((ganancias > np.array([modelo.curva_ganancia(v, clase_t, cortes, g)[i]
                                                             for v in por_semilla['E1']])).sum()),
                  'ganancias_por_semilla': ganancias.tolist()})
tabla = pd.DataFrame(filas)
e2 = tabla.set_index('estrategia').loc['E2']
resultado = {
    'corte': corte, 'validacion': me['validacion'], 'test': me['test'],
    'ganancia_validacion_media': float(curvas_v.mean(axis=0)[i]),
    'test_ganancia_media_semillas': e2.ganancia_media, 'test_desvio_semillas': e2.desvio,
    'test_ganancia_ensamble': e2.ganancia_ensamble, 'test_auc_ensamble': e2.auc_ensamble,
    'indice_precios_test': factor, 'estrategias_2019': filas,
}
archivos.guardar_json(resultado, c.RESULTADOS / 'evaluacion.json')
archivos.guardar_csv(pd.DataFrame({'fraccion': cortes, 'validacion_media': curvas_v.mean(axis=0),
                                   **{f'test_{k}': v for k, v in curvas_t.items()}}), c.RESULTADOS / 'curvas.csv')
print(tabla.drop(columns='ganancias_por_semilla').round(4).to_string(index=False))
