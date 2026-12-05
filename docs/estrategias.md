# Estrategias

Cada mes se corren las cuatro primeras (E5, solo si el mes está roto) y se entrega **una** lista: la
de la estrategia oficial, o la de respaldo en un mes roto. Las otras quedan en el archivo de salida
(columnas `prob_E1` a `prob_E5`) y se comparan en el reporte cuando llega la ganancia real, dos meses
después.

| | Qué hace | Por qué | Qué la puede hacer fallar |
|---|---|---|---|
| **E1** Baseline | Los 5 modelos del catálogo (entrenados con 201901–201910), tal cual | Es la referencia: lo que pasa si no se hace nada | Envejece: los clientes, la economía y los montos en pesos cambian |
| **E2** Reentreno mensual (**oficial**) | Al llegar el mes t, reentrena con los mismos hiperparámetros y los últimos 10 meses con target completo (hasta t-2), sin meses rotos ni targets dudosos | La consigna lo permite. Es lo único que incorpora cómo se comportan los clientes ahora. En el experimento de inflación, con reentreno frecuente ninguna corrección le ganó al modelo reentrenado | Un mes reciente raro (pandemia, aguinaldo) entra al entrenamiento. Si no hay tiempo de empezar a reentrenar (minuto 8), usa el modelo E2 del mes anterior. Si en el minuto 10 sigue entrenando, se corta y el mes sale sin E2 ([regla de tiempo](regla_tiempo.md)) |
| **E3** Deflactar al predecir | Los modelos de E1, con todos los montos del mes divididos por un índice de precios **sacado de los propios datos**: la mediana, entre variables en pesos, de cuánto subió la mediana de cada una desde el entrenamiento | Los árboles cortan en pesos y la inflación mueve esos umbrales. Usa solo el mes que llega: no depende del IPC, que se publica tarde | Variables que no siguen la inflación (límites por escalones) quedan "deflactadas" de más. Si el modelo se reentrena seguido, la corrección casi no aporta |
| **E4** Ensamble | Promedio de las probabilidades de E1, E2 y E3 | Promediar modelos distintos reduce el riesgo de que un error puntual domine la lista | Hereda los problemas de las tres, diluidos |
| **E5** Reentreno sin las variables rotas (**solo en meses rotos**, primer respaldo) | Con la ventana, los hiperparámetros, las semillas y el corte duro de E2, reentrena sin las variables rotas del mes (ni sus lags ni sus deltas). Ese mes E2 usa su modelo anterior, así el reentreno no se hace dos veces | Pasar una variable rota a NA no la saca del modelo: si no tuvo NA al entrenar, LightGBM trata el NA como un 0 (ver abajo). E1 a E4 siguen viendo la señal falsa; E5 no la ve | Si el mes está roto por la cantidad de clientes y no por variables, no aplica. Si se corta por tiempo, el mes sale con E4 |

## Estrategia oficial: E2

Por diseño:

1. **Sin reentrenar, el modelo envejece.** Entre 202001 y 202009 el modelo de E1 queda cada vez
   más lejos de su entrenamiento. E2 siempre usa información de dos meses atrás.
2. **E3 corrige solo los montos.** Un cambio de comportamiento que no sea de precios no lo arregla.
3. **Se puede medir dentro de 2019**, con el paso 03: modelos con distinta "edad" aplicados a
   201910. Los números están en `datos/resultados/evaluacion.json` y, para citarlos, en
   `docs/resultados.md` (`python produccion/procesar.py --resultados`). Esa es la evidencia con 2019
   para defender la elección si se pregunta por el experimento de inflación, que usó 2020 y 2021.

Lo que **no** se puede medir con 2019: cómo se comportan las estrategias con mucha inflación
acumulada. Dentro de 2019 el modelo envejece pocos meses. E3 queda como alternativa justificada por
diseño. Ningún parámetro sale de 2020–2021: la idea viene de un experimento colaborativo que usó
esos años, y se declara.

## Estrategias de respaldo: E5 y después E4

Se usan cuando el mes está roto (ver `docs/esquema_meses.md` y la tabla de robustez del README), en
el orden de `respaldo` en `config.toml`: la primera que haya corrido.

**Por qué E5 primero.** Una variable rota pasa a NA, pero LightGBM trata un NA como un 0 cuando esa
variable no tuvo NA en el entrenamiento (verificado con lightgbm 4.7.0: la predicción con NA es
idéntica a la predicción con 0). Para el saldo o los consumos, que nunca tuvieron NA en 2019, el
modelo sigue viendo "saldo 0" para todos los clientes, que es justo la señal falsa que se quería
evitar. El NA sí sirve en los lags y los deltas, que tuvieron NA al entrenar (clientes nuevos). E5 es
la única estrategia que no mira las variables rotas.

En el dato real, 202006 es un mes roto: 46 variables casi todas en cero, entre ellas el saldo de las
cuentas, los consumos de Visa y Master y las transacciones con débito.

**E4 después.** Si E5 no aplica o falla, con datos dudosos ningún modelo es confiable por sí solo, y
el promedio de tres modelos distintos es menos sensible a que una variable rota domine el puntaje.
Si también falla, se sigue el orden de `orden_si_falla`.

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
