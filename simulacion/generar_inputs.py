"""Genera los archivos de entrada de la simulación: un CSV por mes, sin la clase, separado por comas
y con encabezado, como los que va a dar la cátedra. Quedan en datos/simulacion/ (no en input/:
la simulación los copia de a uno).

Uso: python simulacion/generar_inputs.py [--desde 202001] [--hasta 202006]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.stdout.reconfigure(encoding='utf-8')

import duckdb  # noqa: E402

from churn import config, meses  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--desde', type=int, default=202001)
ap.add_argument('--hasta', type=int, default=202006)
a = ap.parse_args()
destino = config.DATOS / 'simulacion'
destino.mkdir(parents=True, exist_ok=True)
con = duckdb.connect()
con.execute(f"""create table crudo as select * from read_csv_auto('{config.CRUDO.as_posix()}', sample_size=-1)
                where foto_mes between {a.desde} and {a.hasta}""")
columnas = [r[0] for r in con.execute('describe crudo').fetchall() if r[0] != 'clase_ternaria']
lista = ', '.join(f'"{c}"' for c in columnas)
for m in meses.rango(a.desde, a.hasta):
    ruta = destino / f'{m}.csv'
    con.execute(f"copy (select {lista} from crudo where foto_mes = {m} order by numero_de_cliente) "
                f"to '{ruta.as_posix()}' (header, delimiter ',')")
    print(f'{ruta}: {con.execute(f"select count(*) from crudo where foto_mes = {m}").fetchone()[0]:,} clientes')
