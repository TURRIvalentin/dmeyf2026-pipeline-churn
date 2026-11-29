"""Paso 01: del crudo a la historia por mes, el target y las variables rotas. SOLO 2019.

Sale: datos/historia/<mes>.parquet, datos/target/<mes>.parquet y datos/definicion/ (variables,
variables rotas por mes y valores habituales de cada variable).
"""
from time import time

import duckdb
import numpy as np
import pandas as pd

import _comun as c
from churn import archivos, calidad, meses, target

cfg = c.CFG
desde, hasta = cfg['meses']['definicion_desde'], cfg['meses']['definicion_hasta']
if not c.config.CRUDO.exists():
    raise SystemExit(f'No está el crudo en {c.config.CRUDO} (ver README)')
t0 = time()
con = duckdb.connect()
# el filtro por mes se aplica acá: nada posterior a 2019 llega a las definiciones
con.execute(f"""create table crudo as select * from read_csv_auto('{c.config.CRUDO.as_posix()}', sample_size=-1)
                where foto_mes between {desde} and {hasta}""")
columnas = [r[0] for r in con.execute('describe crudo').fetchall()]
variables = [x for x in columnas if x not in ('numero_de_cliente', 'foto_mes', 'clase_ternaria')]
lista = meses.rango(desde, hasta)
print(f'crudo leído en {time() - t0:.0f}s: {len(variables)} variables', flush=True)

ids, perfiles = {}, {}
seleccion = ', '.join(f'cast("{v}" as float) as "{v}"' for v in variables)
for m in lista:
    df = con.execute(f"""select cast(numero_de_cliente as bigint) as numero_de_cliente,
                         cast(foto_mes as integer) as foto_mes, {seleccion}
                         from crudo where foto_mes = {m} order by 1""").df()
    assert len(df) and not df.numero_de_cliente.duplicated().any(), f'{m}: sin filas o clientes repetidos'
    archivos.guardar_parquet(df, c.config.HISTORIA / f'{m}.parquet')
    ids[m] = df.numero_de_cliente.to_numpy()
    perfiles[m] = calidad.perfil(df, variables)
    print(f'  {m}: {len(df):,} clientes', flush=True)

resumen = []
for m in lista:
    clase = target.clase_ternaria(ids[m], ids.get(meses.sumar(m, 1)), ids.get(meses.sumar(m, 2)))
    t = pd.DataFrame({'numero_de_cliente': ids[m], 'clase_ternaria': clase})
    archivos.guardar_parquet(t, c.config.TARGET / f'{m}.parquet')
    n = t.clase_ternaria.value_counts(dropna=False)
    resumen.append({'foto_mes': m, **{str(k): int(v) for k, v in n.items()}})
resumen = pd.DataFrame(resumen).fillna(0)
print(resumen.to_string(index=False))

ref = calidad.referencia(perfiles, cfg['calidad'])
rotas = {str(m): calidad.rotas(perfiles[m], ref, cfg['calidad']) for m in lista}
archivos.guardar_csv(ref.reset_index(), c.DEFINICION / 'referencia_calidad.csv')
archivos.guardar_csv(resumen, c.DEFINICION / 'clase_por_mes.csv')
archivos.guardar_json({'variables': variables, 'rotas': rotas, 'crudo_sha256': archivos.sha256(c.config.CRUDO),
                       'filas': {str(m): int(len(ids[m])) for m in lista}}, c.DEFINICION / 'definicion.json')
print('\nvariables rotas por mes:')
for m, r in rotas.items():
    print(f'  {m}: {len(r):2d} {r}')
completos = [m for m in lista if np.isin(m, cfg['meses']['final'])]
for m in completos:
    t = pd.read_parquet(c.config.TARGET / f'{m}.parquet')
    assert t.clase_ternaria.notna().all(), f'{m} está en config como etiquetado y no tiene target completo'
print(f'listo en {time() - t0:.0f}s')
