"""Lectura de config.toml y rutas."""
import os
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DATOS = Path(os.environ.get('CHURN_DATOS', RAIZ / 'datos'))

with open(RAIZ / 'config.toml', 'rb') as f:
    CFG = tomllib.load(f)

CRUDO = DATOS / CFG['datos']['crudo']
HISTORIA = DATOS / 'historia'       # un parquet por mes, tal como llegó (ya validado)
TARGET = DATOS / 'target'           # clase_ternaria por mes, a medida que se completa
CATALOGO = DATOS / 'catalogo'       # modelos versionados
OPTUNA = DATOS / 'optuna'
