# Runbook: día de la clase (202007, 202008 y 202009, de a uno)

## Con la app (recomendado)

Hay dos formas de abrirla. Las dos son la misma app y se operan igual:

- **Desde el navegador, sin instalar nada:** el **link con clave** que se comparte en el grupo
  (`https://…run.app/?clave=…`). Si alguien lo pierde: `python infra/gcp.py deploy-app` lo vuelve a
  mostrar.
  - El archivo se arrastra igual que en la versión local: sube directo al bucket, con su barra de
    avance.
  - Si otra persona está procesando un mes, el botón Procesar queda deshabilitado hasta que termine.
  - No cerrar la pestaña mientras procesa.
- **En esta PC:** doble clic en **`app.bat`**, en la raíz del repo. En Mac o Linux: `./app.sh`.
  - La primera vez hay que instalar las dependencias: `python -m pip install -r requirements-app.txt`
    (en Mac, `python3`).
  - Se abre en `http://localhost:8501` y corre solo en esta PC.
  - Fuera de Windows, gcloud entra a la VM con OpenSSH en lugar de PuTTY: no hace falta nada más.

**Antes de la clase:**
1. Cambiar el modo a **PRODUCCIÓN**: elegirlo, escribir `PRODUCCION` y confirmar. El cartel de
   arriba tiene que decir **MODO PRODUCCIÓN** en rojo.
2. Tocar **Prender**, esperar a que el estado diga **RUNNING** y tocar **Actualizar estado**.

**Por cada mes que nos dan:**
1. Guardar el archivo con el nombre exacto `<yyyymm>.csv` (ej. `202007.csv`).
2. Arrastrarlo a la zona de archivos y tocar **Procesar en PRODUCCIÓN**.
3. Mirar el avance: las etapas y el cronómetro contra 15:00.
4. En **Resultado**, revisar:
   - el estado (ok, alerta, roto o rechazado, con el motivo);
   - la estrategia y los envíos;
   - el tiempo.

   Después: **Descargar churn_<mes>.csv** y **Abrir el reporte**.

**Al terminar:** tocar **Apagar** y verificar que el estado diga **TERMINATED**.

| Estado en la app | Qué significa | Qué hacer |
|---|---|---|
| ok / alerta | procesado. "alerta" trae avisos, que aparecen en la tabla de alertas | entregar la salida y mirar el reporte |
| roto | procesado con la estrategia de respaldo (E4). La salida viene marcada | entregar la salida y explicar qué se rompió (alertas) |
| rechazado | el archivo no se procesó (nombre, orden, repetido o ilegible). El motivo aparece en pantalla | corregir y volver a arrastrar |
| en espera | llegó un mes posterior al que toca | subir primero el mes que falta |
| sin cambios | ese mismo archivo ya estaba procesado | nada |
| error o emergencia | falla inesperada. Si llegó a correr, hay una lista de emergencia con E1 | entregar esa salida y abrir "Salida cruda de gcloud" |

Para ensayar sin tocar producción: modo **ENSAYO**, más **Reiniciar ensayo**. El detalle está en
[simulacro.md](simulacro.md).

## Con la terminal (respaldo)

Necesitás una de estas dos cosas:
- **gcloud** con la sesión iniciada (`gcloud auth login`) y el repo clonado;
- la **Cloud Shell** de la consola de Google Cloud, que ya trae todo: botón `>_` arriba a la
  derecha y `git clone` del repo.

Todos los comandos se corren desde la carpeta del repo. Para ensayar, agregar `--ensayo` (ver
[simulacro.md](simulacro.md)).

### Antes de la clase (5 minutos)
```
python infra/gcp.py encender
python infra/gcp.py actualizar-codigo
python infra/gcp.py estado              # tiene que decir RUNNING y el último mes procesado
```
La VM tarda alrededor de un minuto en aceptar conexiones.

### Por cada mes que nos dan
```
python infra/gcp.py subir-input 202007.csv
python infra/gcp.py correr
python infra/gcp.py bajar-salida 202007    # queda en salidas/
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

### Al terminar
```
python infra/gcp.py apagar
python infra/gcp.py estado              # tiene que decir TERMINATED
```
Por las dudas, la VM se apaga sola a las 6 horas de encendida.

## Que lo pueda operar cualquiera del grupo

La consigna pide que el equipo opere el pipeline sin depender de una sola persona. Antes de la clase,
cada integrante tiene que haber hecho al menos esto:

| Para | Qué hace falta | Cómo probarlo |
|---|---|---|
| Operar con la app de Cloud Run | solo el link con clave | procesar un mes en modo **ENSAYO** (simulacro 1 de [simulacro.md](simulacro.md)) |
| Ver el reporte | que quien administra el proyecto de GCP corra `python infra/gcp.py compartir-reporte persona@gmail.com` | abrir el link de `link-reporte` con esa cuenta |
| Operar con la terminal | gcloud instalado, `gcloud auth login` con una cuenta con acceso al proyecto | `python infra/gcp.py estado` |
| Correr sin la VM | lo anterior y Python con `requirements.txt` | el procedimiento de "Sin acceso a la VM", más abajo |

Si el proyecto de GCP o la VM no responden el día de la clase, el plan B es correr
`produccion/procesar.py` en una PC con el estado bajado del bucket ("Sin acceso a la VM"). Conviene
haberlo probado una vez en modo ensayo, en una máquina que no sea la de quien armó el pipeline.

## Después de la cursada: dar de baja la app de Cloud Run
```
python infra/gcp.py baja-app --si
```
Borra el servicio, la imagen, el bucket de subidas, la cuenta `churn-app` con sus permisos y las
claves SSH que la app dejó en la VM. No toca la VM, los datos ni los estados. Si el link se filtra
antes: `python infra/gcp.py deploy-app --nueva-clave` cambia la clave y el link viejo deja de andar.

## Si algo falla
- **No responde el SSH:** esperar un minuto después de encender; probar `python infra/gcp.py ssh`.
- **PuTTY pregunta por la clave del host (Windows):** la app y `gcp.py` le pasan a PuTTY la huella
  de la clave, leída por la API de Compute. Para eso, la VM tiene que publicarla:
  `python infra/gcp.py publicar-clave-host` (una sola vez; toma efecto al prender la VM).
- **Hay que reprocesar un mes porque cambió el código:** pedirle a quien conozca el pipeline que
  borre el mes de `produccion/registro.json` en el bucket. No hace falta para un archivo nuevo: un
  archivo con otro contenido se rechaza solo si su mes ya se procesó.
- **Sin acceso a la VM:** el pipeline corre igual en cualquier PC con Python:
  ```
  gcloud storage rsync -r gs://<bucket_datos> datos
  python produccion/procesar.py
  gcloud storage rsync -r datos gs://<bucket_datos>
  ```
