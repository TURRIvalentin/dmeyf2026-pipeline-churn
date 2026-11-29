# Simulacro de clase (entorno de ensayo)

El ensayo usa `ensayo/` en los dos buckets y `~/datos_ensayo` en la VM. **No toca nunca el estado de
producción** (lo prueba `tests/test_ensayo.py`): `reiniciar-ensayo` solo lee producción y la copia a
`ensayo/`. Los resultados de los simulacros **no se usan para cambiar ninguna decisión** (corte,
estrategias ni modelos).

Todos los comandos se tipean en PowerShell, desde `C:\dev\dmeyf2026-pipeline-churn`.

| Simulacro | Carpeta | Qué tiene |
|---|---|---|
| 1 | `datos/simulacros/simulacro_1/` | 202007, 202008 y 202009 tal cual vienen del crudo |
| 2 | `datos/simulacros/simulacro_2/` | los mismos meses, con uno o dos problemas realistas. Las respuestas están en `datos/simulacros/soluciones_simulacro_2.md`: abrirlo al final |
| 3 | `datos/simulacros/simulacro_3/` | los meses sanos y `202008 (1).csv`, una copia con nombre inválido. Para equivocarse a propósito con el orden y las repeticiones |

Los meses vienen del dato real: el pipeline puede marcar alertas que no son del simulacro.

## 1. Arranque (una vez por simulacro)
```
python infra/gcp.py encender
python infra/gcp.py actualizar-codigo
python infra/gcp.py reiniciar-ensayo
python infra/gcp.py estado --ensayo
```
- `estado --ensayo` tiene que decir **RUNNING** y **"ENSAYO: último mes procesado 202006"**.
- `reiniciar-ensayo` borra el ensayo anterior y deja una copia limpia del estado de producción. Puede avisar "no se encontraron objetos" la primera vez: es normal.

## 2. Por cada mes (cambiar `N` por 1, 2 o 3 y el mes que toque)
```
python infra/gcp.py subir-input --ensayo datos/simulacros/simulacro_N/202007.csv
python infra/gcp.py correr --ensayo
python infra/gcp.py link-reporte --ensayo
python infra/gcp.py bajar-salida --ensayo 202007
```
- Para una ruta con espacios, va entre comillas: `"datos/simulacros/simulacro_3/202008 (1).csv"`.
- **`correr`** procesa **un** mes por corrida: el siguiente al último procesado. Al final muestra el estado del mes, la estrategia, los envíos y el código:

  | Código | Qué significa |
  |---|---|
  | 0 | procesado, o no había nada para procesar |
  | 2 | salida de emergencia |
  | 3 | archivo rechazado |
  | 4 | no se pudo leer el bucket |

- **`link-reporte --ensayo`** da el reporte del ensayo, distinto del de producción. Se abre con tu cuenta de Google.
- **`bajar-salida --ensayo`** deja `churn_<mes>.csv` en `salidas_ensayo/`.
- **El tiempo que cuenta para los 15 minutos** es el de `correr`: desde que el archivo está en `input/` hasta la salida y el reporte. En el ensayo tarda unos 10 segundos más que en producción, porque cada corrida vuelve a bajar el estado entero.

### Qué mirar en el reporte después de cada mes
1. **"Para decidir en dos minutos":** qué semáforos están en rojo y qué sugiere.
2. **La tabla mes a mes:** estado, estrategia usada, variables rotas, drift y minutos.
3. **"Alertas y qué hizo el pipeline":** qué detectó y qué decidió.
4. **Curvas de ganancia:** cada mes procesado completa el target de dos meses atrás. Al procesar 202007 aparece la curva de 202005; con 202008, la de 202006; con 202009, la de 202007.

## 3. Simulacro 3: errores a propósito
`subir-input` copia el archivo a `input/` con su nombre (si ya hay uno igual, lo reemplaza). `correr` decide:

| Si hacés esto | El pipeline |
|---|---|
| Subís `202008 (1).csv` | lo rechaza por nombre inválido (código 3) y no lo vuelve a avisar en las corridas siguientes |
| Subís 202009 antes que 202008 | no lo rechaza: espera su turno ("Esperan su turno"). Se procesa cuando ya esté 202008 |
| Volvés a subir un mes ya procesado, idéntico | lo ignora: "No hay nada para procesar" (código 0) |
| Subís un mes ya procesado con otro contenido | lo rechaza como repetido (código 3) |
| Subís un mes con el contenido de otro | lo rechaza por contenido repetido (código 3) |
| Corrés `correr` sin subir nada nuevo | "No hay nada para procesar" (código 0) |

## 4. Al terminar
```
python infra/gcp.py apagar
python infra/gcp.py estado
```
`estado` tiene que decir **TERMINATED** y **"producción: último mes procesado 202006"**: el estado de producción no cambió.

## Tiempo y costo por simulacro

| Paso | Minutos |
|---|---|
| Encender, actualizar y reiniciar el ensayo | ~3 |
| 3 meses × ~5,5 min de `correr` | ~17 |
| Mirar el reporte y bajar la salida, ~3 min por mes | ~9 |
| Simulacro 3: cada corrida que solo rechaza o espera, ~40 s | ~3–5 |
| **Total con la VM prendida** | **~30 min (simulacros 1 y 2), ~35 min (simulacro 3)** |

La VM (`n2d-standard-8`) cuesta ~0,34 USD por hora encendida:
- **por simulacro:** ~0,20 USD;
- **los tres:** ~0,60 USD;
- **la copia del estado en `ensayo/`:** ~0,6 GB, ~0,01 USD por mes.

La VM se apaga sola a las 6 horas de encendida.

## Para borrar el entorno de ensayo
```
python infra/gcp.py encender
python infra/gcp.py borrar-ensayo
python infra/gcp.py apagar
```
- `borrar-ensayo` borra `ensayo/` de los dos buckets y, si la VM está encendida, `~/datos_ensayo`.
- Con la VM apagada, borra solo los buckets. La carpeta queda en el disco de la VM, sin uso.
- Producción no se toca.
