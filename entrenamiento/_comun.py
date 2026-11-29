"""Arranque común de los scripts de entrenamiento."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.stdout.reconfigure(encoding='utf-8')

from churn import archivos, config  # noqa: E402
from churn.conjunto import Historia  # noqa: E402

CFG = config.CFG
DEFINICION = config.DATOS / 'definicion'     # lo que sale del paso 01
RESULTADOS = config.DATOS / 'resultados'


def historia() -> tuple[Historia, list[str]]:
    d = archivos.leer_json(DEFINICION / 'definicion.json')
    if d is None:
        raise SystemExit('Falta datos/definicion: correr antes entrenamiento/01_preparar_datos.py')
    return Historia(config.HISTORIA, config.TARGET, d['variables'], d['rotas']), d['variables']
