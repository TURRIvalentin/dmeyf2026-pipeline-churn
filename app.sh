#!/usr/bin/env bash
# Abre la app del pipeline en Mac o Linux (lo mismo que app.bat en Windows). Corre solo en esta PC:
# http://localhost:8501. Uso: ./app.sh   (o: bash app.sh)
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if ! "$PY" -c "import streamlit" 2>/dev/null; then
    echo "Falta Streamlit. Instalarlo una vez con:  $PY -m pip install -r requirements-app.txt"
    exit 1
fi
exec "$PY" -m streamlit run app/app.py
