"""Paso 03: elige el corte en validación y mide en test. El test no elige nada.

1. Validación: entrena con bo_entrenamiento (todas las semillas), predice el mes de validación y
   toma como corte la proporción que maximiza la curva de ganancia PROMEDIO de las semillas.
2. Test: entrena con test_entrenamiento, predice el mes de test y mide con ese corte.

Sale: datos/resultados/evaluacion.json y las curvas en datos/resultados/curvas.csv.
"""
import numpy as np
import pandas as pd

import _comun as c
from churn import archivos, entrenar, fe, modelo

cfg = c.CFG
me, semillas = cfg['meses'], cfg['modelo']['semillas']
fraccion = cfg['modelo']['fraccion_continua']
bo = archivos.leer_json(c.RESULTADOS / 'bayesiana.json')
if bo is None:
    raise SystemExit('Falta la bayesiana: correr antes entrenamiento/02_optimizar.py')
hist, variables = c.historia()
nombres = fe.nombres(variables)
cortes = modelo.fracciones_de_corte(cfg['corte'])


def medir(meses_train: list[int], mes_eval: int):
    X, y = hist.entrenamiento(meses_train, fraccion, cfg['bayesiana']['semilla'])
    modelos = entrenar.semillerio(entrenar.dataset(X, y, nombres), bo['hiperparametros'], bo['arboles'], semillas)
    del X
    ids, X_e = hist.matriz(mes_eval)
    clase = hist.clase(mes_eval, ids)
    probas = [m.predict(X_e) for m in modelos]
    curvas = np.array([modelo.curva_ganancia(p, clase, cortes, cfg['ganancia']) for p in probas])
    ensamble = np.mean(probas, axis=0)
    return curvas, modelo.curva_ganancia(ensamble, clase, cortes, cfg['ganancia']), ensamble, probas, clase


curvas_v, ens_v, *_ = medir(me['bo_entrenamiento'], me['validacion'])
i = int(np.argmax(curvas_v.mean(axis=0)))
corte = float(cortes[i])
print(f'corte elegido en {me["validacion"]}: {corte:.2%} de los clientes '
      f'(ganancia media {curvas_v.mean(axis=0)[i] / 1e6:.1f}M)', flush=True)

curvas_t, ens_t, p_ens, probas, clase = medir(me['test_entrenamiento'], me['test'])
y = modelo.positivos(clase)
por_semilla = curvas_t[:, i]
resultado = {
    'corte': corte, 'validacion': me['validacion'], 'test': me['test'],
    'ganancia_validacion_media': float(curvas_v.mean(axis=0)[i]),
    'test_ganancia_media_semillas': float(por_semilla.mean()),
    'test_desvio_semillas': float(por_semilla.std(ddof=1)) if len(semillas) > 1 else 0.0,
    'test_ganancia_ensamble': float(ens_t[i]),
    'test_ganancia_maxima_ensamble': float(ens_t.max()),
    'test_corte_maximo_ensamble': float(cortes[int(np.argmax(ens_t))]),
    'test_auc_ensamble': modelo.auc(y, p_ens),
    'test_auc_semillas': [modelo.auc(y, p) for p in probas],
}
archivos.guardar_json(resultado, c.RESULTADOS / 'evaluacion.json')
archivos.guardar_csv(pd.DataFrame({'fraccion': cortes, 'validacion_media': curvas_v.mean(axis=0),
                                   'test_media': curvas_t.mean(axis=0), 'test_ensamble': ens_t}),
                     c.RESULTADOS / 'curvas.csv')
for k, v in resultado.items():
    print(f'  {k}: {v}')
