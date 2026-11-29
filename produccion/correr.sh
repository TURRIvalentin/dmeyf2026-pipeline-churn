#!/usr/bin/env bash
# Corrida de producción en la VM: baja el estado del bucket, procesa el mes y sube todo de vuelta.
# El bucket es la fuente de verdad: cualquiera del grupo puede operar desde cualquier VM.
# Uso: bash produccion/correr.sh            (los argumentos se pasan a procesar.py)
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="${CHURN_PYTHON:-$HOME/venv/bin/python}"
leer() { "$PY" -c "import tomllib,sys; print(tomllib.load(open('$REPO/config.toml','rb'))['gcp'][sys.argv[1]])" "$1"; }
# Producción por defecto. El entorno de ensayo (infra/gcp.py --ensayo) pasa CHURN_BUCKET, CHURN_REPORTE
# y CHURN_DATOS con el prefijo ensayo/ y otra carpeta local.
BUCKET="${CHURN_BUCKET:-gs://$(leer bucket_datos)}"
REPORTE="${CHURN_REPORTE:-gs://$(leer bucket_reporte)}"
export CHURN_DATOS="${CHURN_DATOS:-$HOME/datos}"
mkdir -p "$CHURN_DATOS"
inicio=$(date +%s)
# --exclude es UNA regex (con una lista separada por comas solo vale la última: probado en la VM).
# ensayo/ queda fuera: producción nunca baja ni sube el entorno de ensayo.
EXCLUIR='^(crudo|prueba_corrupta|ensayo)/'

echo "== bajando el estado de $BUCKET"
if ! gcloud storage rsync --recursive --exclude="$EXCLUIR" "$BUCKET" "$CHURN_DATOS"; then
    echo "ERROR: no se pudo bajar el estado del bucket; no se procesa nada"
    exit 4
fi

"$PY" "$REPO/produccion/procesar.py" "$@"
codigo=$?

echo "== subiendo resultados"
gcloud storage rsync --recursive --exclude="$EXCLUIR" "$CHURN_DATOS" "$BUCKET" \
    || echo "ATENCION: no se pudieron subir los resultados al bucket (quedaron en $CHURN_DATOS)"
gcloud storage cp "$CHURN_DATOS"/reporte/* "$REPORTE/" \
    || echo "ATENCION: no se pudo publicar el reporte"
echo "== total con sincronización: $(( $(date +%s) - inicio )) s (código $codigo)"
exit $codigo
