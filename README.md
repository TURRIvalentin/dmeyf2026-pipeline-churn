# Pipeline de churn — DMEyF 2026

Cada mes elige a qué clientes del paquete premium mandarles un estímulo de retención.
Ganancia: +1.072.500 por cada BAJA+2 estimulado, −27.500 por cada estímulo a otro cliente.

Hay dos pipelines:
- **Entrenamiento:** offline, solo con 2019.
- **Producción:** procesa un mes por corrida, en menos de 15 minutos. Corre cuatro estrategias (y una
  quinta en los meses rotos), entrega la lista de la oficial y actualiza un reporte de seguimiento.

## Operarlo: la app (sin terminal)

**Doble clic en `app.bat`** (la primera vez: `python -m pip install -r requirements-app.txt`). En Mac o
Linux, lo mismo es `./app.sh` (la primera vez: `python3 -m pip install -r requirements-app.txt`). Se abre
en el navegador, en `http://localhost:8501`. Corre solo en esta PC: no se publica.

1. Arriba, **en grande, el modo**: arranca en **ENSAYO** (prefijo `ensayo/`, no toca producción).
   Pasar a **PRODUCCIÓN** pide escribir `PRODUCCION` para confirmar.
2. **VM:** muestra su estado, con botones Prender y Apagar.
3. **Reiniciar ensayo** (solo en modo ensayo): deja el ensayo igual al estado de producción actual.
4. **Arrastrar el `<yyyymm>.csv` y tocar Procesar.** La app:
   1. prende la VM si hace falta;
   2. actualiza el código;
   3. sube el archivo a `input/`;
   4. corre el pipeline;
   5. baja la salida.

   Muestra el avance por etapas y un cronómetro contra los 15 minutos.
5. **Resultado:**
   - el mes y el estado (ok, alerta, roto o rechazado, con el motivo);
   - la estrategia usada, los envíos y el tiempo;
   - el botón para descargar `churn_<mes>.csv` y el link al reporte.
6. **Abajo:**
   - los meses ya procesados según el registro;
   - la salida cruda de gcloud, en un desplegable cerrado.

La app no tiene lógica propia: usa las funciones de `infra/gcp.py` (a través de `app/operacion.py`).
Los comandos de la terminal siguen disponibles como respaldo ([docs/runbook.md](docs/runbook.md)).

### La misma app en Cloud Run (para el equipo, por un tiempo)

`python infra/gcp.py deploy-app` la despliega y muestra el **link con clave** para compartir:
`https://…run.app/?clave=…`. Sin la clave no muestra nada ni consulta el proyecto. No hay login.

| Tema | Cómo |
|---|---|
| Permisos | Cuenta de servicio propia, `churn-app`, sin claves en archivos. Tiene objetos de los buckets, prender y apagar **solo** `churn-vm`, SSH a la VM (como el usuario `valen`, con clave temporal de 8 h), firmar URLs y lectura de Compute. La lista está en `gcp.permisos_app()` |
| Archivos de 90 MB | Cloud Run acepta pedidos de hasta 32 MB. Por eso el navegador sube el archivo directo al bucket de subidas con una URL firmada de 30 min (`app/subida/`). La app lo trae y sigue igual que en local. El bucket borra todo lo que tiene más de un día |
| Igual que la local | Misma pantalla, misma confirmación para producción, misma separación ensayo/producción y la misma protección. Además hay un candado: un mes a la vez, aunque haya varias personas |
| Datos | Nunca entran a la imagen: `.gcloudignore` excluye `datos/`, salidas y CSV (hay un test con la lista real de lo que se sube) |
| Costo | Mínimo 0 y máximo 1 instancia: sin uso no cuesta nada. Con uso, ~0,08 USD por hora de instancia, cubiertas por la capa gratuita, y ~0,07 USD por mes de imagen. Aparte, la VM como siempre |
| Cambiar la clave | `python infra/gcp.py deploy-app --nueva-clave` (el link viejo deja de andar) |
| Dar de baja | `python infra/gcp.py baja-app --si`: borra el servicio, la imagen, el bucket de subidas, la cuenta y sus permisos, y las claves SSH que dejó en la VM. No toca datos ni estados |

`app.bat` sigue funcionando igual en local.

## Arquitectura

```
GitHub (código)        datos del banco: NUNCA en el repo
     │ git pull
     ▼
VM Compute Engine ───── lee y escribe con su cuenta de servicio (sin claves en archivos)
 n2d-standard-8              │
 apagada salvo al usarla     ▼
                    bucket de datos (privado)          bucket del reporte (privado)
                    historia/ target/ catalogo/        reporte.html + CSV
                    input/ output/ produccion/         lectura solo para cuentas autorizadas
```

- **El bucket es la fuente de verdad.** Cada corrida baja el estado, procesa y lo vuelve a subir.
  La VM se puede apagar, borrar o reemplazar, y cualquiera del grupo puede operar.
- **Infraestructura:** todo se maneja con `python infra/gcp.py <comando>`, que muestra cada comando
  de gcloud antes de correrlo. La guía para la clase está en [docs/runbook.md](docs/runbook.md).

## Estructura

| Carpeta | Qué tiene |
|---|---|
| `config.toml` | todas las decisiones numéricas: meses, semillas, rangos, umbrales, estrategias y recursos de GCP |
| `src/churn/` | código común. Las features se calculan **solo** en `fe.py`, igual en entrenamiento y en producción |
| `entrenamiento/` | pasos 01 a 04 (solo 2019) |
| `produccion/` | `procesar.py` (el pipeline) y `correr.sh` (la corrida en la VM con el bucket) |
| `simulacion/` | genera los meses 202001–202006, simula la secuencia y prueba meses corrompidos |
| `infra/` | `gcp.py` (buckets, VM, correr, reporte, entorno de ensayo) y `preparar_vm.sh` |
| `app/` y `app.bat` | la app local de Streamlit para operar sin terminal (usa `infra/gcp.py`) |
| `tests/` | unitarios, meses reales corrompidos y producción de punta a punta con datos sintéticos |
| `docs/` | [esquema de meses](docs/esquema_meses.md), [estrategias](docs/estrategias.md), [runbook](docs/runbook.md) |

## Entrenamiento (una vez, sin límite de tiempo)

```
pip install -r requirements.txt     # Python 3.11 o superior
# bajar competencia_02_crudo.csv.gz a datos/crudo/:
#   https://storage.googleapis.com/open-courses/dmeyf2026-9c6f/competencia_02_crudo.csv.gz
python entrenamiento/01_preparar_datos.py   # historia por mes, target y celdas rotas de 2019
python entrenamiento/02_optimizar.py        # bayesiana (Optuna); si se corta, sigue donde quedó
python entrenamiento/02b_elegir.py          # hiperparámetros con la regla de tiempo (docs/regla_tiempo.md)
python entrenamiento/03_evaluar.py          # corte en 201908; E1-E4 comparadas en 201910
python entrenamiento/04_modelo_final.py     # reentreno 201901-201910 y catálogo vNNN
python -m pytest
```

| Etapa | Entrena | Hueco | Evalúa |
|---|---|---|---|
| Bayesiana (AUC) y corte | 201901–201906 | 201907 | 201908 |
| Test (no elige nada) | 201901–201908 | 201909 | 201910 |
| Catálogo final | 201901–201910 | | |

El hueco de un mes reproduce producción, donde la clase de t se conoce recién con t+2. El detalle
y los motivos están en [docs/esquema_meses.md](docs/esquema_meses.md).

**Catálogo** (`datos/catalogo/vNNN/`):
- los modelos y sus hiperparámetros;
- el corte, como proporción de clientes;
- las columnas y la importancia de cada variable;
- las referencias para detectar variables rotas y drift, y el índice de precios de E3;
- el commit de git y las versiones de las librerías.

Producción usa siempre la última versión completa.

## Producción (cada mes)

```
python produccion/procesar.py       # local, con la carpeta datos/
bash produccion/correr.sh           # en la VM: además baja y sube el estado del bucket
python produccion/procesar.py --resultados   # docs/resultados.md: 2019, producción mes a mes y ganancia real
```

**Resultados en el repo.** Los datos y el reporte viven en buckets privados, así que la evidencia de
que el pipeline corrió (la evaluación de 2019, la secuencia 202001–202006 y la ganancia medida) se
deja en `docs/resultados.md`. Solo tiene cifras agregadas por mes y estrategia, sin clientes: se
genera con el estado de producción en la carpeta de datos y se commitea después de cada secuencia.

| Etapa | Qué hace |
|---|---|
| Secuencia | El archivo tiene que ser `<yyyymm>.csv` del mes siguiente al último procesado. Rechaza un mes repetido, fuera de orden o con el mismo contenido que otro |
| Lectura | Lee el archivo en forma defensiva (tabla de robustez, abajo) |
| Calidad | Variables rotas, cantidad de clientes y criterio de mes roto |
| Historia y target | Guarda el mes. Calcula el target completo de t-2 y el parcial de t-1, que sirven para medir y para reentrenar |
| Features | Solo del mes nuevo, con los dos meses anteriores para los lags. Un cliente nuevo queda con los lags en NA |
| Drift | PSI de cada variable contra el entrenamiento, con semáforo y foco en las 20 más importantes |
| Estrategias | E1, E2, E3 y E4, y E5 si el mes está roto ([docs/estrategias.md](docs/estrategias.md)). Si una falla, siguen las demás |
| Salida | `output/churn_<yyyymm>.csv` (abajo) |
| Medición | Ganancia real de los meses que ya tienen target completo, por estrategia |
| Reporte | `reporte/reporte.html` y CSV, regenerados desde cero |

Cada etapa se cronometra. El total se compara contra los 15 minutos en el reporte. Todas las
escrituras son atómicas, así que una corrida cortada no deja archivos a medias. Un mes recién se
marca como procesado cuando la salida y el reporte quedaron escritos.

**Salida** (`output/churn_<yyyymm>.csv`, ordenada por ranking):

| Columna | Qué es |
|---|---|
| `numero_de_cliente`, `probabilidad`, `enviar` | obligatorias. La probabilidad es la de la estrategia usada, corregida por el undersampling |
| `ranking` | 1 = el cliente con más riesgo |
| `estrategia` | qué estrategia definió la lista (la oficial, el respaldo o la de emergencia) |
| `prob_E1` a `prob_E4` | las alternativas (y `prob_E5`, en un mes roto) |
| `observacion` | cliente nuevo sin historia, o mes con datos dudosos |

## Robustez

| Situación | Qué hace el pipeline |
|---|---|
| Nombre inválido, mes repetido, fuera de orden o contenido idéntico a otro mes | no lo procesa y registra el motivo. Un mes que llega antes de tiempo espera su turno |
| Columnas faltantes / extra / en otro orden | crea en NA / ignora / reordena, y avisa |
| Otro separador, coma decimal, sin encabezado | lo interpreta y avisa (sin encabezado solo si la cantidad de columnas coincide) |
| Valores no numéricos, infinitos | NA y aviso |
| Filas repetidas, clientes duplicados, filas de otro mes, ids inválidos | deja una fila por cliente y avisa. Si más del 5% de los ids son inválidos, rechaza el archivo |
| Variable rota (casi toda en cero, nula o constante cuando normalmente no lo está) | pasa a NA ese mes, también como lag de los meses siguientes. En 2019 hay 45 celdas rotas reales, por ejemplo en 201905 y 201910. Ojo: si la variable no tuvo NA al entrenar, LightGBM trata el NA como un 0, así que el NA protege los lags y los deltas, pero no el valor del mes |
| **Mes roto:** más de 30 variables rotas, rotas que suman más del 20% de la importancia del modelo, o una cantidad de clientes que cambia más del 20% | usa la estrategia de respaldo: E5, que reentrena sin las variables rotas, y si no puede, E4. Lo marca en la salida y en el reporte, y no lo usa para reentrenar. Si la cantidad de clientes es anómala, los targets que dependen de ese mes tampoco se usan. En el dato real, 202006 es un mes roto (46 variables) |
| Lags que vienen de un mes roto (los dos meses siguientes) | puntúa igual y avisa (`lags_de_mes_roto`): para el modelo, esas columnas son las de un cliente sin historia. 202007 hereda las de 202006 |
| Probabilidad NaN o fuera de [0, 1] | queda en 0 (no se envía) o se recorta, y avisa |
| Falla una estrategia | sigue con las demás y usa la siguiente según `orden_si_falla` |
| Falla inesperada del pipeline | sale igual una lista de emergencia con E1 y el error queda en el log y en el reporte |
| No queda tiempo para reentrenar (minuto 8) | E2 usa el modelo del mes anterior y avisa |
| E2 sigue entrenando en el minuto 10 | el entrenamiento se corta, E2 queda como fallida y el mes sale con E4 (E1 + E3) o E1, marcado en la salida, la alerta `e2_cortado` y el reporte |

- **Log:** las alertas van a `produccion/alertas.jsonl` (una línea por alerta: qué se detectó y qué
  hizo el pipeline) y al reporte.
- **Pruebas:** `tests/` y `simulacion/corromper.py` prueban estos casos con datos sintéticos y con
  meses reales corrompidos.

## Reporte de seguimiento

Es un HTML autocontenido, regenerado en cada corrida, con los datos en `series.csv`,
`medicion.csv`, `curvas.csv`, `corte_en_sombra.csv` y `alertas.csv`.

| Sección | Qué muestra |
|---|---|
| **Para decidir en dos minutos** | semáforos con criterios explícitos: tiempo, estado del mes, drift de las 20 variables más importantes, distribución de scores contra 201912, AUC real contra el test de 2019 y si la oficial pierde contra alguna alternativa. Termina con una sugerencia (seguir o revisar el catálogo) |
| **Ganancia real** (llega con dos meses de atraso) | por estrategia y mes: ganancia, porcentaje de la máxima posible, AUC y BAJA+2 capturadas. Además, el **corte recalibrado en sombra**: cuánto hubiera ganado la oficial enviando a la proporción que mejor anduvo en el último mes ya medido (dos meses antes o más). No cambia lo enviado: sirve para decidir con datos si conviene recalibrar el corte, que hoy es el de 2019 |
| **Lo que se sabe el mismo día** | envíos, corte, clientes nuevos, probabilidades, coincidencia entre estrategias, estabilidad de la lista, drift, variables rotas, índice de precios y tiempos |
| **Alertas** | todas, con lo que hizo el pipeline |

Se publica en un bucket privado. Para darle acceso a alguien:
`python infra/gcp.py compartir-reporte persona@gmail.com`.

## Decisiones y limitaciones

- **Uso de los datos:** todo se define con 2019. Los meses de 2020 solo entran como meses de
  producción, para reentrenar y medir.
- **Hiperparámetros elegidos por tiempo:** la combinación de intento de la bayesiana y semillas de
  E2 (5, 3 o 2) con mejor AUC de validación entre las que hacen entrar a E2 en 6 minutos medidos en
  la VM ([docs/regla_tiempo.md](docs/regla_tiempo.md)). La regla se fijó antes de correr el test.
- **20% de las CONTINUA:** se entrena con todas las BAJA y el 20% de las CONTINUA, para que
  reentrenar entre en 15 minutos. La probabilidad se corrige después y el corte es una proporción
  de clientes.
- **Un solo mes de test (201910):** con 14 variables rotas y posterior a las PASO. Las diferencias
  chicas entre estrategias pueden ser ruido.
- **2019 no puede mostrar mucha inflación acumulada.** E3 queda justificada por diseño.
- **Umbrales de calidad y de mes roto:** salen de 2019 (el peor mes tuvo 14 variables rotas que
  pesan ~10% del modelo). La secuencia 202001–202006 los prueba con un mes roto real: en 202006 hay 46
  variables rotas (más de 30), entre ellas el saldo y los consumos de tarjeta, y la regla lo marca roto.
  202002 trae 6 (los descuentos) y queda como alerta.
