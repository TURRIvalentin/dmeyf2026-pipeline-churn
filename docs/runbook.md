# Runbook: día de la clase (202007, 202008 y 202009, de a uno)

Necesitás una de estas dos cosas:
- **gcloud** con la sesión iniciada (`gcloud auth login`) y el repo clonado;
- la **Cloud Shell** de la consola de Google Cloud, que ya trae todo: botón `>_` arriba a la
  derecha y `git clone` del repo.

Todos los comandos se corren desde la carpeta del repo. Para ensayar sin tocar producción, ver
[simulacro.md](simulacro.md) (entorno de ensayo con `--ensayo`).

## Antes de la clase (5 minutos)
```
python infra/gcp.py encender
python infra/gcp.py actualizar-codigo
python infra/gcp.py estado              # tiene que decir RUNNING
```
La VM tarda alrededor de un minuto en aceptar conexiones.

## Por cada mes que nos dan
1. Guardar el archivo con el nombre exacto `<yyyymm>.csv` (ej. `202007.csv`).
2. Subirlo y correr:
   ```
   python infra/gcp.py subir-input 202007.csv
   python infra/gcp.py correr
   ```
   Al final muestra el estado del mes, la estrategia usada, los envíos y el tiempo total.
3. Bajar la salida y abrir el reporte:
   ```
   python infra/gcp.py bajar-salida 202007
   python infra/gcp.py link-reporte
   ```

| Código de `correr` | Qué significa | Qué hacer |
|---|---|---|
| 0 | procesado (o no había nada para procesar) | mirar el reporte |
| 2 | falla inesperada: salió igual una lista de emergencia con E1 | entregar esa salida; revisar el log con `python infra/gcp.py ssh` |
| 3 | el archivo se rechazó (nombre, orden, repetido o ilegible) | leer el motivo en pantalla o en el reporte, corregir y volver a subir |
| 4 | la VM no pudo leer el bucket | revisar que la VM esté encendida y reintentar |

**Si el archivo llega mal:** el pipeline arregla y avisa lo que puede, como columnas de más o de
menos, otro separador o variables rotas. Rechaza lo que no se puede usar: un mes repetido o fuera
de orden, o un archivo ilegible. Si el mes está "roto", entrega igual la lista con la estrategia de
respaldo y lo marca en la salida y en el reporte.

## Al terminar
```
python infra/gcp.py apagar
python infra/gcp.py estado              # tiene que decir TERMINATED
```
Por las dudas, la VM se apaga sola a las 6 horas de encendida.

## Si algo falla
- **No responde el SSH:** esperar un minuto después de encender; probar `python infra/gcp.py ssh`.
- **Hay que reprocesar un mes porque cambió el código:** pedirle a quien conozca el pipeline que
  borre el mes de `produccion/registro.json` en el bucket. No hace falta para un archivo nuevo: un
  archivo con otro contenido se rechaza solo si su mes ya se procesó.
- **Sin acceso a la VM:** el pipeline corre igual en cualquier PC con Python:
  ```
  gcloud storage rsync -r gs://<bucket_datos> datos
  python produccion/procesar.py
  gcloud storage rsync -r datos gs://<bucket_datos>
  ```
