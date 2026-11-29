# Estrategias

Cada mes se corren las cuatro y se entrega **una** lista: la de la estrategia oficial. Las otras
quedan en el archivo de salida (columnas `prob_E1` a `prob_E4`) y se comparan en el reporte cuando
llega la ganancia real, dos meses después.

| | Qué hace | Por qué | Qué la puede hacer fallar |
|---|---|---|---|
| **E1** Baseline | Los 5 modelos del catálogo (entrenados con 201901–201910), tal cual | Es la referencia: lo que pasa si no se hace nada | Envejece: los clientes, la economía y los montos en pesos cambian |
| **E2** Reentreno mensual (**oficial**) | Al llegar el mes t, reentrena con los mismos hiperparámetros y los últimos 10 meses con target completo (hasta t-2), sin meses rotos ni targets dudosos | La consigna lo permite. Es lo único que incorpora cómo se comportan los clientes ahora. En el experimento de inflación, con reentreno frecuente ninguna corrección le ganó al modelo reentrenado | Un mes reciente raro (pandemia, aguinaldo) entra al entrenamiento. Si no hay tiempo de empezar a reentrenar (minuto 8), usa el modelo E2 del mes anterior. Si en el minuto 10 sigue entrenando, se corta y el mes sale sin E2 ([regla de tiempo](regla_tiempo.md)) |
| **E3** Deflactar al predecir | Los modelos de E1, con todos los montos del mes divididos por un índice de precios **sacado de los propios datos**: la mediana, entre variables en pesos, de cuánto subió la mediana de cada una desde el entrenamiento | Los árboles cortan en pesos y la inflación mueve esos umbrales. Usa solo el mes que llega: no depende del IPC, que se publica tarde | Variables que no siguen la inflación (límites por escalones) quedan "deflactadas" de más. Si el modelo se reentrena seguido, la corrección casi no aporta |
| **E4** Ensamble | Promedio de las probabilidades de E1, E2 y E3 | Promediar modelos distintos reduce el riesgo de que un error puntual domine la lista | Hereda los problemas de las tres, diluidos |

## Estrategia oficial: E2

Por diseño:

1. **Sin reentrenar, el modelo envejece.** Entre 202001 y 202009 el modelo de E1 queda cada vez
   más lejos de su entrenamiento. E2 siempre usa información de dos meses atrás.
2. **E3 corrige solo los montos.** Un cambio de comportamiento que no sea de precios no lo arregla.
3. **Se puede medir dentro de 2019**, con el paso 03: modelos con distinta "edad" aplicados a
   201910. Los números están en `datos/resultados/evaluacion.json` y en el README.

Lo que **no** se puede medir con 2019: cómo se comportan las estrategias con mucha inflación
acumulada. Dentro de 2019 el modelo envejece pocos meses. E3 queda como alternativa justificada por
diseño. Ningún parámetro sale de 2020–2021: la idea viene de un experimento colaborativo que usó
esos años, y se declara.

## Estrategia de respaldo: E4

Se usa cuando el mes está roto (ver `docs/esquema_meses.md` y la tabla de robustez del README).
Con datos dudosos, ningún modelo es confiable por sí solo, y el promedio de tres modelos distintos
es menos sensible a que una variable rota domine el puntaje. Si E4 falla, se sigue el orden de
`orden_si_falla` en `config.toml`.

## Cómo agregar o cambiar una estrategia

1. Escribir una función `def e5(ctx, previas) -> np.ndarray` en `src/churn/estrategias.py`. `ctx`
   trae el mes, los clientes (`ctx.ids`), la matriz de features (`ctx.X`), el catálogo y la
   historia. `previas` trae las probabilidades de las estrategias que ya corrieron.
2. Agregarla a `ESTRATEGIAS` con un nombre y una descripción.
3. Agregar el nombre en `config.toml`, `[produccion] estrategias`. Para que sea la oficial,
   cambiar `oficial`.
4. Correr `python -m pytest`.

Si una estrategia falla, el pipeline sigue con las demás y lo avisa: una estrategia nueva nunca
deja al mes sin salida.
