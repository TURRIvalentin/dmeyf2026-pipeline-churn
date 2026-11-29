"""Prueba con meses corrompidos a propósito a partir de los reales (202001 a 202006).

Corre sobre una COPIA del estado (datos/prueba_corrupta/), así no toca la producción real.
Para cada escenario escribe el archivo en input/, corre el pipeline y anota qué detectó y qué hizo.
Sale una tabla en pantalla y en datos/resultados/prueba_corrupta.md.

Uso: python simulacion/corromper.py   (necesita el catálogo y simulacion/generar_inputs.py)
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.stdout.reconfigure(encoding='utf-8')

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from churn import archivos, catalogo, config, produccion  # noqa: E402

ORIGEN = config.DATOS
PRUEBA = config.DATOS / 'prueba_corrupta'
if PRUEBA.exists():
    shutil.rmtree(PRUEBA)
for carpeta in ('historia', 'target', 'catalogo', 'definicion'):
    for f in (ORIGEN / carpeta).rglob('*'):
        if f.is_file() and not (carpeta in ('historia', 'target') and int(f.stem) > 201912):
            (PRUEBA / f.relative_to(ORIGEN)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, PRUEBA / f.relative_to(ORIGEN))
rutas = config.rutas(PRUEBA)
rutas.input.mkdir(parents=True)
cfg = config.CFG
importantes = pd.Series(catalogo.cargar(rutas.catalogo).importancia).sort_values(ascending=False)


def real(mes: int) -> pd.DataFrame:
    return pd.read_csv(ORIGEN / 'simulacion' / f'{mes}.csv', low_memory=False)


def escribir(df: pd.DataFrame, nombre: str, **opciones) -> str:
    df.to_csv(rutas.input / nombre, index=False, lineterminator='\n', **opciones)
    return nombre


def formato_sucio(df):
    df = df.drop(columns=['cliente_vip', 'Visa_cadelantosefectivo']).assign(columna_nueva=1)
    df['ctrx_quarter'] = df['ctrx_quarter'].astype(object)
    df.loc[df.index[:500], 'ctrx_quarter'] = 'sin dato'
    return pd.concat([df, df.iloc[:30]])


def importantes_en_cero(df):
    df = df.copy()
    df[list(importantes.index[:3])] = 0
    return df


def muchas_nulas(df):
    df = df.copy()
    df[[c for c in df.columns if c not in ('numero_de_cliente', 'foto_mes')][-40:]] = np.nan
    return df


ESCENARIOS = [
    ('Nombre inválido', lambda: escribir(real(202001), 'enero_2020.csv')),
    ('Llega 202002 antes que 202001', lambda: escribir(real(202002), '202002.csv')),
    ('202001 con separador ";", 2 columnas faltantes, 1 extra, texto en una numérica y 30 clientes duplicados',
     lambda: escribir(formato_sucio(real(202001)), '202001.csv', sep=';')),
    ('Nueva corrida sin archivo nuevo (202002 estaba esperando)', lambda: None),
    ('Se reenvía 202001 modificado', lambda: escribir(real(202001).assign(mpayroll=1.0), '202001.csv')),
    ('202003 truncado al 60% de los clientes', lambda: escribir(real(202003).sample(frac=0.6, random_state=1)
                                                                 .sort_values('numero_de_cliente'), '202003.csv')),
    ('202004 idéntico a 202003 (contenido repetido)',
     lambda: shutil.copy(rutas.input / '202003.csv', rutas.input / '202004.csv')),
    (f'202004 con las 3 variables más importantes en cero ({", ".join(importantes.index[:3])})',
     lambda: escribir(importantes_en_cero(real(202004)), '202004.csv')),
    ('202005 con 40 variables completamente nulas', lambda: escribir(muchas_nulas(real(202005)), '202005.csv')),
    ('202006 sin encabezado', lambda: escribir(real(202006), '202006.csv', header=False)),
]

filas = []
for descripcion, preparar in ESCENARIOS:
    print(f'\n### {descripcion}', flush=True)
    preparar()
    antes = len(rutas.alertas.read_text(encoding='utf-8').splitlines()) if rutas.alertas.exists() else 0
    mensajes = []
    codigo = produccion.procesar_pendientes(rutas, cfg, salida=lambda x: (mensajes.append(x), print(x, flush=True)))
    nuevas = [json.loads(x) for x in rutas.alertas.read_text(encoding='utf-8').splitlines()[antes:]] \
        if rutas.alertas.exists() else []
    detecto = '; '.join(f'{a["codigo"]}: {a["detalle"][:90]}' for a in nuevas if a['nivel'] != 'info') or '—'
    hizo = '; '.join(dict.fromkeys(a['accion'] for a in nuevas if a['nivel'] != 'info')) or '—'
    ultimo = [x for x in mensajes if x.startswith('20')]
    filas.append({'escenario': descripcion, 'código': codigo,
                  'resultado': ultimo[-1] if ultimo else (mensajes[-1] if mensajes else ''),
                  'qué detectó': detecto, 'qué hizo': hizo})

tabla = pd.DataFrame(filas)
archivos.guardar_csv(tabla, config.DATOS / 'resultados' / 'prueba_corrupta.csv')
print('\n' + tabla[['escenario', 'código', 'resultado']].to_string(index=False))
print(f'\nDetalle en {config.DATOS / "resultados" / "prueba_corrupta.csv"} y reporte en {rutas.reporte / "reporte.html"}')
