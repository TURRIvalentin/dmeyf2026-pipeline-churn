# Robustez: qué hace el pipeline cuando algo viene mal, y qué se probó

## Qué hace en cada situación

| Situación | Qué hace el pipeline |
|---|---|
| Nombre inválido, mes repetido, fuera de orden o con el mismo contenido que otro mes | No lo procesa y registra el motivo. Un mes que llega antes de tiempo espera su turno |
| Columnas faltantes, de más o en otro orden | Las faltantes se crean en NA, las de más se ignoran y el orden se rearma. En los tres casos avisa |
| Otro separador, coma decimal, BOM, CRLF o sin encabezado | Lo interpreta y avisa. Sin encabezado, solo si la cantidad de columnas coincide |
| Columna `clase_ternaria` (o cualquier target) en el input | La descarta sin usarla y avisa (`trae_clase`). Lo leído es idéntico a si no viniera |
| Ids en notación científica o con `.0` (el crudo trae `4.8e+07`) | Los lee como enteros: `48000000`. En la salida siempre son enteros |
| Valores no numéricos o infinitos | Pasan a NA y avisa |
| Filas repetidas, clientes duplicados, filas de otro mes o ids inválidos | Deja una fila por cliente y avisa. Si más del 5% de los ids son inválidos, rechaza el archivo |
| Variable rota (casi toda en cero, nula o constante cuando normalmente no lo está) | Pasa a NA ese mes, también como lag de los meses siguientes. En 2019 hay 45 celdas rotas reales |
| **Mes roto:** más de 30 variables rotas, rotas que suman más del 20% de la importancia, o cantidad de clientes que cambia más del 20% | Usa la estrategia de respaldo (E4), lo marca en la salida y en el reporte, y no lo usa para reentrenar. La cantidad se compara contra el último mes con una cantidad normal |
| Probabilidad NaN o fuera de [0, 1] | Queda en 0 (no se envía) o se recorta, y avisa |
| Falla una estrategia | Sigue con las demás y usa la siguiente de `orden_si_falla` |
| Falla inesperada del pipeline | Sale igual una lista de emergencia con E1. El error queda en el log y en el reporte |
| No hay tiempo para empezar a reentrenar (minuto 8) | E2 usa el modelo del mes anterior y avisa |
| E2 sigue entrenando en el minuto 10 | El entrenamiento se corta, E2 queda como fallida y el mes sale con E4 (E1 + E3) o E1. Queda la alerta `e2_cortado` |
| Dos personas procesan a la vez (app compartida) | Un candado deja procesar un mes por vez |

Todas las escrituras son atómicas. Un mes recién queda registrado cuando la salida y el reporte están
escritos. Las alertas van a `produccion/alertas.jsonl` (qué se detectó y qué hizo el pipeline) y al
reporte.

**Umbrales de calidad** (`config.toml`, `[calidad]`): salen de 2019. En el peor mes de 2019 hubo 14
variables rotas, que pesaron menos del 5% de la importancia. Por eso el límite de mes roto es de 30
variables o del 20% de la importancia.

## Entorno de ensayo y protecciones

- **Ensayo separado:** usa `ensayo/` en los buckets y `~/datos_ensayo` en la VM.
  - `reiniciar-ensayo` solo **lee** producción.
  - Todo lo que escribe o borra pasa por `solo_ensayo()`, que corta si la ruta no es del ensayo.
  - `tests/test_ensayo.py` corre `correr.sh` de verdad con un gcloud falso y verifica que no
    aparezca ninguna dirección de producción.
- **Producción en la app:** para pasar a producción hay que escribir `PRODUCCION`. El acento, el
  borde y el botón pasan a rojo.
- **Reinicio del ensayo:** hay que escribir `REINICIAR`.
  - La confirmación se borra después de cada uso.
  - La pantalla avisa qué meses del ensayo se pierden.
  - Cada reinicio deja `ensayo/REINICIO.json` (cuándo, quién y desde dónde).
  - Se agregó después de un incidente: la confirmación anterior, una casilla, quedaba marcada.
- **Botones:** se verifican también en el servidor, no solo deshabilitados en la pantalla.

## Qué se probó

### Simulación 202001–202006 (en la VM, con `correr.sh`, igual que en clase)
Los seis meses terminaron con código 0, en entre 4,9 y 5,5 minutos cada uno, contando la
sincronización con el bucket. E2 nunca se cortó. El 202006 real viene roto (46 variables rotas) y
salió con E4. Los detalles están en el [README](../README.md#resultados).

### Meses corrompidos a propósito (`simulacion/corromper.py`, sobre una copia del estado)

| Escenario | Qué detectó | Qué hizo |
|---|---|---|
| Nombre inválido (`enero_2020.csv`) | `nombre_invalido` | Lo rechazó (código 3) |
| 202002 llega antes que 202001 | Que no era su turno | Lo dejó esperando y lo procesó después |
| 202001 con `;`, 2 columnas faltantes, 1 extra, texto en una numérica y 30 filas repetidas | `separador`, `columnas_faltantes`, `columnas_extra`, `tipos_invalidos`, `filas_repetidas` | Lo leyó con `;`, creó las faltantes en NA, ignoró la extra, pasó el texto a NA y dejó una fila de cada repetida. Salió con E2 |
| 202001 reenviado con cambios | `repetido` | Lo rechazó |
| 202003 truncado al 60% | `cantidad_clientes` (−39%) y `target_no_confiable` | Mes roto: E4. No se usa para reentrenar ni para medir |
| 202004 idéntico a 202003 | `contenido_repetido` | Lo rechazó |
| 202004 con las 3 variables más importantes en cero | `variables_rotas` (`ctrx_quarter`, `mcaja_ahorro`: 30% de la importancia) | Mes roto: E4 |
| 202005 con 40 variables nulas | 40 variables rotas | Mes roto: E4 |
| 202006 sin encabezado | `sin_encabezado` | Asumió el orden habitual |

Limitación conocida: una variable puesta toda en un valor que ya es muy común, como `Visa_status` en
0, no se detecta como rota. La ve el semáforo de drift.

### Formas de partir el crudo por `foto_mes` (consigna de la clase)
Sobre 202007 real se probaron la lectura y la validación con 8 variantes:
- corte directo con awk, con y sin encabezado;
- CRLF;
- pandas `to_csv()` con índice y sin índice (ids con `.0`);
- otro orden de columnas;
- Excel en español (`;`, coma decimal, CRLF, BOM);
- R `write.csv` (comillas, `NA`, nombres de fila).

**Todas pasan, con los mismos valores que el corte directo** (0 celdas distintas) y sin mes roto.
Solo cambian los avisos de forma (`sin_encabezado`, `columnas_extra`, `separador`). Quedaron como
tests de regresión en `tests/test_lectura.py`, junto con el caso del id `4.8e+07` en la salida
(`tests/test_produccion.py`).

### Tests automáticos
`python -m pytest`: unitarios, meses reales corrompidos, producción de punta a punta con datos
sintéticos, ensayo, la app (con el `AppTest` de Streamlit) y la versión en Cloud Run. Todo con un
gcloud falso, sin conectarse a la nube.
