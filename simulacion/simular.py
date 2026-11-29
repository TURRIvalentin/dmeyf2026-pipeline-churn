"""Simulación de producción: copia a input/ los meses de a uno, corre el pipeline y cronometra cada
mes contra el límite de 15 minutos (desde que el archivo está en input/ hasta la salida y el reporte).

Uso: python simulacion/simular.py [--desde 202001] [--hasta 202006] [--comando "bash produccion/correr.sh"]
"""
import argparse
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.stdout.reconfigure(encoding='utf-8')

import pandas as pd  # noqa: E402

from churn import archivos, config, meses  # noqa: E402

RAIZ = config.RAIZ
ap = argparse.ArgumentParser()
ap.add_argument('--desde', type=int, default=202001)
ap.add_argument('--hasta', type=int, default=202006)
ap.add_argument('--comando', default=f'"{sys.executable}" produccion/procesar.py')
a = ap.parse_args()
rutas = config.RUTAS
limite = config.CFG['produccion']['limite_minutos'] * 60
filas = []
for m in meses.rango(a.desde, a.hasta):
    origen = config.DATOS / 'simulacion' / f'{m}.csv'
    if not origen.exists():
        raise SystemExit(f'Falta {origen}: correr antes simulacion/generar_inputs.py')
    rutas.input.mkdir(parents=True, exist_ok=True)
    shutil.copy(origen, rutas.input / f'{m}.csv')
    t0 = perf_counter()
    proc = subprocess.run(shlex.split(a.comando, posix=sys.platform != 'win32'), cwd=RAIZ)
    total = perf_counter() - t0
    r = archivos.leer_json(rutas.produccion / 'meses' / str(m) / 'resumen.json', {})
    filas.append({'mes': m, 'codigo': proc.returncode, 'estado': r.get('estado'), 'estrategia': r.get('estrategia'),
                  'clientes': r.get('clientes'), 'enviados': r.get('enviados'),
                  'segundos_pipeline': r.get('tiempos', {}).get('total_segundos'), 'segundos_total': round(total, 1),
                  'dentro_del_limite': total < limite})
    print(f'== {m}: {total / 60:.1f} min, código {proc.returncode}', flush=True)
tabla = pd.DataFrame(filas)
archivos.guardar_csv(tabla, config.DATOS / 'resultados' / 'simulacion_tiempos.csv')
print(tabla.to_string(index=False))
