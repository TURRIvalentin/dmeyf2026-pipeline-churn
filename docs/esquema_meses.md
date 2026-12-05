# Esquema de meses y pipeline de entrenamiento (aprobado el 29/11)

## Restricciones
- Todo se define con 201901–201912.
- La clase del mes t se conoce recién con los datos de t+2. Con 2019, hay target completo hasta
  201910; 201911 solo tiene BAJA+1 y 201912 no tiene clase.
- En producción, para puntuar el mes t se puede entrenar como mucho hasta t-2: entre el último mes
  de entrenamiento y el puntuado siempre queda **un mes de hueco**. La validación y el test
  respetan ese hueco.

## Esquema

| Etapa | Entrena | Hueco | Evalúa | Para qué |
|---|---|---|---|---|
| Bayesiana | 201901–201906 | 201907 | 201908 | AUC: elige hiperparámetros y cantidad de árboles |
| Corte | 201901–201906 | 201907 | 201908 | proporción de envíos que maximiza la ganancia media de las semillas |
| Test | 201901–201908 | 201909 | 201910 | compara; no elige nada |
| Final (catálogo) | 201901–201910 | — | — | el modelo que pasa a producción |

201911 y 201912 no se usan para entrenar; sus variables sí se usan como historia para los lags de
202001 y 202002, y 201912 sirve de referencia de la distribución de scores.

## Decisiones y por qué

| Decisión | Motivo | Alternativa descartada |
|---|---|---|
| Un solo mes de validación (201908) | deja el máximo de meses para entrenar y un test separado | validar en varios meses: quedan 3 o 4 meses de entrenamiento |
| Entrenar desde 201901 | usa todos los meses etiquetados. En 201901–02 los lags quedan en NA, como en un cliente nuevo | empezar en 201903 (todos los lags disponibles, 20% menos datos) |
| Celdas rotas en NA (45 en 2019) | un cero falso es una señal falsa; LightGBM maneja el NA en los lags y deltas (los tuvo al entrenar). En el valor del mes, si la variable nunca tuvo NA al entrenar, LightGBM trata el NA como 0: por eso un mes roto sale con E5, que reentrena sin esas variables | imputar con el mes anterior: inventa "sin cambios" |
| Target BAJA+1 y BAJA+2 | duplica los positivos; la ganancia se mide solo con BAJA+2 | solo BAJA+2 |
| Corte como proporción | la base crece (123.916 a 139.555 clientes en 2019) | cantidad fija de envíos |
| Corte sobre la curva promedio de 5 semillas | el máximo de un solo modelo es ruidoso | corte del mejor intento de la bayesiana |
| Se usa el 20% de las CONTINUA | entrenar unas 5 veces menos filas hace posible reentrenar en 15 minutos. La probabilidad se corrige después | todas las filas |
| Mismos hiperparámetros y árboles en el final | no queda un mes libre para volver a hacer early stopping | escalar la cantidad de árboles por la cantidad de filas |

## Limitaciones que conviene decir
- **Un solo mes de test, y particular:** 201910 tiene 14 variables rotas y es posterior a las PASO.
  La diferencia entre dos estrategias puede ser ruido de ese mes.
- **El test no puede comparar bien E1, E2 y E3.** Dentro de 2019 el modelo casi no envejece y la
  inflación acumulada es baja: no hay forma de reproducir lo que va a pasar en 2020. La elección de
  la estrategia oficial se va a apoyar en argumentos de diseño más que en una ganancia medida.
- **Conocimiento previo de 2020–2021.** La motivación de E3 viene de un experimento que usó esos
  años. La consigna pide definir con 2019: hay que decirlo y no usar esos números para elegir
  parámetros.
- El undersampling cambia el efecto de `min_data_in_leaf`: la bayesiana se hace con la misma
  fracción que se usa en producción.
