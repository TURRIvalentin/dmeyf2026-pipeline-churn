"""Procesa el mes que corresponde de la carpeta input/ (ver README).

Uso: python produccion/procesar.py              # procesa el próximo mes
     python produccion/procesar.py --reporte    # solo regenera el reporte
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.stdout.reconfigure(encoding='utf-8')

from churn import config, produccion, reporte  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--reporte', action='store_true', help='solo regenera el reporte')
if ap.parse_args().reporte:
    print(reporte.generar(config.RUTAS, config.CFG))
    sys.exit(0)
sys.exit(produccion.procesar_pendientes())
