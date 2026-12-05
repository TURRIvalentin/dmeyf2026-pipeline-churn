"""Procesa el mes que corresponde de la carpeta input/ (ver README).

Uso: python produccion/procesar.py               # procesa el próximo mes
     python produccion/procesar.py --reporte     # solo regenera el reporte
     python produccion/procesar.py --resultados  # escribe docs/resultados.md (cifras agregadas, se commitea)
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.stdout.reconfigure(encoding='utf-8')

from churn import config, produccion, reporte, resultados  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--reporte', action='store_true', help='solo regenera el reporte')
ap.add_argument('--resultados', nargs='?', const=str(config.RAIZ / 'docs' / 'resultados.md'), metavar='ARCHIVO',
                help='escribe el resumen de resultados (por defecto docs/resultados.md) y termina')
a = ap.parse_args()
if a.reporte:
    print(reporte.generar(config.RUTAS, config.CFG))
    sys.exit(0)
if a.resultados:
    destino = Path(a.resultados)
    destino.write_text(resultados.markdown(config.RUTAS, config.CFG) + '\n', encoding='utf-8')
    print(destino)
    sys.exit(0)
sys.exit(produccion.procesar_pendientes())
