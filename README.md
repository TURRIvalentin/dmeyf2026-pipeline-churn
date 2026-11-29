# Pipeline de churn — DMEyF 2026

Cada mes elige a qué clientes del paquete premium mandarles un estímulo de retención.
Ganancia: +1.072.500 por cada BAJA+2 estimulado, −27.500 por cada estímulo a otro cliente.

**Estado:** en construcción. Está el código común (lectura, validaciones, features, target, drift)
y el pipeline de entrenamiento. Faltan producción, estrategias, reporte y la infraestructura en GCP.

## Estructura

| Carpeta | Qué tiene |
|---|---|
| `config.toml` | meses, semillas, rangos y umbrales |
| `src/churn/` | código común a entrenamiento y producción; las features están solo en `fe.py` |
| `entrenamiento/` | pasos 01 a 04, solo con 2019 |
| `tests/` | datos sintéticos y meses reales de 2019 corrompidos |
| `docs/` | decisiones |
| `datos/` | datos y modelos; **no se versiona** |

## Cómo correrlo

Python 3.11 o superior.

```
pip install -r requirements.txt
```

Bajar `competencia_02_crudo.csv.gz` de
`https://storage.googleapis.com/open-courses/dmeyf2026-9c6f/competencia_02_crudo.csv.gz`
a `datos/crudo/` (o apuntar `CHURN_DATOS` a otra carpeta de datos).

```
python entrenamiento/01_preparar_datos.py    # historia por mes, target y variables rotas
python entrenamiento/02_optimizar.py         # bayesiana; si se corta, vuelve a correrse y sigue
python entrenamiento/03_evaluar.py           # corte en 201908 y medición en 201910
python entrenamiento/04_modelo_final.py      # reentreno con 201901-201910 y catálogo vNNN
python -m pytest
```

El esquema de meses y sus motivos están en [docs/esquema_meses.md](docs/esquema_meses.md).

## Cómo se manejan los datos defectuosos

| Situación | Qué hace |
|---|---|
| Nombre inválido, mes repetido, salteado o contenido repetido | no se procesa y queda el motivo |
| Falta una columna / sobra una columna | se crea en NA / se ignora, y se avisa |
| Otro separador, coma decimal o sin encabezado | se interpreta y se avisa |
| Valores no numéricos | NA y aviso |
| Clientes duplicados | se deja la primera aparición y se avisa |
| Variable casi toda en cero, nula o constante | NA ese mes (también como lag de los siguientes) |
| Cantidad de clientes muy distinta, o demasiadas variables rotas | mes roto: estrategia de respaldo y no se reentrena con él (la estrategia está pendiente) |
