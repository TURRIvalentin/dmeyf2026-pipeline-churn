@echo off
rem Abre la app del pipeline (doble clic). Corre solo en esta PC: http://localhost:8501
cd /d "%~dp0"
python -c "import streamlit" 2>nul || (
    echo Falta Streamlit. Instalarlo una vez con:  python -m pip install -r requirements-app.txt
    pause
    exit /b 1
)
python -m streamlit run app\app.py
if errorlevel 1 pause
