# Pipeline de churn — DMEyF 2026

Cada mes elige a qué clientes del paquete premium mandarles un estímulo de retención. Procesa el
archivo del mes en menos de 15 minutos, corre cuatro estrategias, entrega la lista de la oficial
(`output/churn_<yyyymm>.csv`) y actualiza un reporte de seguimiento.

- **Ganancia:** +1.072.500 por cada BAJA+2 estimulado y −27.500 por cada estímulo a otro cliente.
- **Reporte:** [copia estática del reporte de producción](https://turrivalentin.github.io/dmeyf2026-pipeline-churn/reporte/reporte.html)
  (GitHub Pages, desde `docs/reporte/`, con sus CSV). Se actualiza con `python infra/gcp.py copiar-reporte-al-repo`.
- **Estado al 07/12/2026:** último mes procesado en producción, **202006**.

## Cómo se opera

La app, sin terminal: local con **`app.bat`** (la primera vez, `pip install -r requirements-app.txt`) o
en Cloud Run, con el link con clave que se comparte en el equipo.

1. Arriba, el **modo**: arranca en **ENSAYO**, que no toca producción. Para pasar a **PRODUCCIÓN** hay
   que escribir `PRODUCCION`, y la pantalla pasa a rojo.
2. **Arrastrar el `<yyyymm>.csv`** del mes y tocar **Procesar**. La app prende la VM si hace falta,
   actualiza el código, sube el archivo a `input/`, corre el pipeline y baja la salida.
3. **Mirar el avance:** etapas y cronómetro contra 15:00.
4. **Resultado:** estado (ok, alerta, roto o rechazado, con el motivo), estrategia, envíos, tiempo y
   alertas en lenguaje claro. Desde ahí se descarga `churn_<mes>.csv` y se abre el reporte.
5. **Al terminar**, Apagar la VM.

![La app en modo ensayo](docs/img/app.png)

**Respaldo por terminal:** `python infra/gcp.py encender | actualizar-codigo | subir-input <archivo> |
correr | bajar-salida <mes> | apagar`. Todos aceptan `--ensayo`. Ver [docs/runbook.md](docs/runbook.md)
y, para ensayar, [docs/simulacro.md](docs/simulacro.md).

## Arquitectura

```
 app local (app.bat) ─┐                     GitHub: solo código (los datos nunca van al repo)
 app en Cloud Run ────┤ usan infra/gcp.py        │ git pull
 terminal ────────────┘        │                 ▼
                               ├──────────►  VM churn-vm (n2d-standard-8), apagada si no se usa
                               ▼                 │ baja el estado, procesa, sube
                  bucket de datos (privado) ◄────┘          bucket del reporte (privado)
                  producción: historia/ target/ catalogo/ produccion/ input/ output/
                  ensayo/: copia separada para simulacros
```

- **El bucket es la fuente de verdad.** Cada corrida baja el estado, procesa y lo vuelve a subir. La
  VM es descartable: se puede apagar o reemplazar, y cualquiera del equipo puede operar.
- **Sin credenciales en archivos.** La VM y la app usan cuentas de servicio con permisos acotados (la
  app solo puede prender y apagar esa VM). No hay claves guardadas.
- **Ensayo separado de producción:** prefijo `ensayo/` y otra carpeta en la VM. Una protección en el
  código y un test garantizan que el ensayo nunca escribe en producción.
- **App en Cloud Run:** de 0 a 1 instancia, así que sin uso no cuesta nada. El link lleva una clave.
  Los archivos suben directo al bucket con URL firmada, por el límite de 32 MB de Cloud Run. Se da de
  baja con `python infra/gcp.py baja-app --si`.

## Estrategias

Cada mes corren las cuatro. La salida es la de la oficial y las otras quedan como `prob_E1` a
`prob_E4` para compararlas en el reporte. Detalle en [docs/estrategias.md](docs/estrategias.md).

| | Qué hace | Rol | Test 201910: ganancia media (AUC) | Ganancia real acumulada 202001–202004 |
|---|---|---|---|---|
| **E1** | Los 5 modelos del catálogo (2019), tal cual | alternativa | 279,5M (0,9371) | 644,2M |
| **E2** | Reentrena cada mes con los últimos 10 meses con target completo (hasta t−2), sin meses rotos | **oficial** | **292,4M (0,9383)**; le gana a E1 en las 5 semillas | 647,5M |
| **E3** | E1 con los montos del mes deflactados por un índice de precios propio | alternativa | 274,6M (0,9374) | 639,8M |
| **E4** | Promedio de E1, E2 y E3 | respaldo en meses rotos | 283,0M (0,9380) | 650,8M |

La ganancia real llega dos meses después. De 202001–202006 hoy están medidos 202001–202004; 202005 y
202006 se miden al procesar 202007 y 202008. Lo máximo posible en esos 4 meses era 1.776,1M.

## Entrenamiento (solo con 2019)

- `01_preparar_datos.py`: historia por mes, target y celdas rotas de 2019.
- `02_optimizar.py`: optimización bayesiana (Optuna, 50 intentos) del AUC en 201908.
- `02b_elegir.py`: regla de tiempo. Elige la combinación de intento y semillas de E2 con mejor AUC que
  reentrena en 6 minutos medidos en la VM. Resultado: intento 35 (AUC 0,93387, 681 árboles) con 2
  semillas para E2.
- `03_evaluar.py`: corte en 201908 (**2,80% de los clientes**) y comparación de E1 a E4 en 201910.
- `04_modelo_final.py`: reentreno con 201901–201910 y catálogo versionado (`v001`).

| Etapa | Entrena | Hueco | Evalúa |
|---|---|---|---|
| Bayesiana y corte | 201901–201906 | 201907 | 201908 |
| Test (no elige nada) | 201901–201908 | 201909 | 201910 |
| Catálogo final | 201901–201910 | | |

Ver [docs/esquema_meses.md](docs/esquema_meses.md) y [docs/regla_tiempo.md](docs/regla_tiempo.md).

## Monitoreo y robustez

**El reporte** responde dos preguntas:
- **¿Hay que tocar algo?** "Para decidir en dos minutos" muestra semáforos con criterios explícitos:
  tiempo, estado del mes, drift de las 20 variables más importantes, distribución de scores contra
  201912, AUC real contra el test y si la oficial pierde contra una alternativa.
- **¿Cómo va el modelo?** La ganancia real y el AUC por estrategia, las curvas de ganancia contra
  corte (informativas: el corte no cambia) y lo que se sabe el mismo día: envíos, clientes nuevos,
  coincidencia y estabilidad de la lista, variables rotas, índice de precios y tiempos.

**Situaciones principales:**
- Archivo mal formado: se arregla lo que se puede y se avisa.
- Mes repetido o fuera de orden: se rechaza.
- Variables rotas: pasan a NA.
- Mes roto: se usa la estrategia de respaldo y el mes no entra al reentreno.
- Falla de una estrategia: se sigue con la siguiente.
- Falla general: sale una lista de emergencia.
- E2 sin tiempo: usa el modelo anterior, y se corta en el minuto 10.

**Lo que se probó:**
- la simulación 202001–202006 en la VM;
- 10 meses corrompidos a propósito;
- 8 formas de partir el crudo por `foto_mes` (awk, pandas, Excel, R, CRLF, sin encabezado…), que se
  leen todas con los mismos valores.

La tabla completa y los resultados están en [docs/robustez.md](docs/robustez.md).

## Resultados

Producción, procesada en la VM con `correr.sh`, igual que en clase.

| Mes | Clientes | Estado | Estrategia | Envíos | Minutos (con sincronización) | Ganancia real E2 | AUC E2 |
|---|---|---|---|---|---|---|---|
| 202001 | 142.929 | ok | E2 | 4.002 | 5,5 | 267,2M | 0,954 |
| 202002 | 146.184 | alerta | E2 | 4.093 | 5,0 | 35,9M | 0,965 |
| 202003 | 148.313 | ok | E2 | 4.153 | 4,9 | 160,8M | 0,959 |
| 202004 | 148.831 | alerta | E2 | 4.167 | 5,2 | 183,5M | 0,948 |
| 202005 | 150.267 | ok | E2 | 4.207 | 5,4 | llega con 202007 | |
| 202006 | 152.712 | roto (46 variables rotas) | E4 | 4.276 | 5,5 | llega con 202008 | |

Todos los meses quedaron por debajo del objetivo de 12 minutos. El reentreno de E2 tardó entre 4,2 y
4,8 minutos.

## Cómo cambiar una pieza

- **Sumar una estrategia:**
  1. Escribir la función en `src/churn/estrategias.py`.
  2. Agregarla a `ESTRATEGIAS` y a `config.toml` (`[produccion] estrategias`).
  3. Para que sea la oficial, cambiar `oficial`. Si falla, el pipeline sigue con las demás.
- **Cambiar el catálogo:** volver a correr `02b`, `03` y `04`, que crean una versión nueva (`v002`).
  Producción usa la última completa.
- **Cambiar un umbral:** todo está en `config.toml`. Por ejemplo, el mes roto en `[calidad]`, el
  drift en `[drift]` y los tiempos de E2 en `[produccion]`.
- **Correr los tests:** `python -m pytest`. Usan un gcloud falso y no tocan la nube.

## Limitaciones y próximos pasos

- **El corte es fijo, del 2,80%.** En 202002 el óptimo estaba alrededor del 1%, y en lo acumulado
  entre el 2,0% y el 2,5%. Las curvas del reporte lo muestran, pero las decisiones se tomaron con 2019.
- **E4 promedia probabilidades con niveles distintos.** E2 refleja la tasa de bajas de 2020, más baja,
  así que pesa menos en el promedio. Promediar el ranking sería mejor.
- **Una variable puesta toda en un valor común** (por ejemplo `Visa_status` en 0) no se detecta como
  rota. Solo la ve el drift.
- **Hay un solo mes de test en 2019 (201910)**, con 14 variables rotas: diferencias chicas entre
  estrategias pueden ser ruido.
- **El límite de 8 vCPU de la cuenta gratuita.** Con más cómputo, E2 usaría más semillas o los
  hiperparámetros de mejor AUC (el intento 39 llevaría ~28 minutos estimados con 5 semillas).

## Equipo

Valentín Turri, Nicolás Zarewsky y Ana Dominguez.
