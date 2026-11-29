"""Lectura defensiva del archivo del mes: lo que venga mal se arregla si se puede y se avisa.

Devuelve siempre la misma forma: numero_de_cliente (int64), foto_mes (int32) y las variables
esperadas en float32, en el orden esperado, ordenadas por cliente.
"""
import csv
from pathlib import Path

import numpy as np
import pandas as pd

from .alertas import Alerta
from .secuencia import ArchivoRechazado

ID, MES, CLASE = 'numero_de_cliente', 'foto_mes', 'clase_ternaria'
SEPARADORES = (',', ';', '\t', '|')


def _abrir(ruta: Path) -> tuple[str, str, str]:
    """(primera línea, separador, codificación)."""
    for codificacion in ('utf-8-sig', 'latin-1'):
        try:
            with open(ruta, encoding=codificacion, newline='') as f:
                primera = f.readline().rstrip('\r\n')
                f.read(1 << 20)
            break
        except UnicodeDecodeError:
            continue
    if not primera.strip():
        raise ArchivoRechazado('archivo_vacio', 'el archivo está vacío o la primera línea no tiene nada')
    sep = max(SEPARADORES, key=primera.count)
    if primera.count(sep) == 0:
        raise ArchivoRechazado('formato_invalido', 'no se reconoce un separador de columnas')
    return primera, sep, codificacion


def _es_numero(texto: str) -> bool:
    try:
        float(texto.replace(',', '.') or 'nan')
        return True
    except ValueError:
        return False


def _a_numero(s: pd.Series) -> tuple[pd.Series, int]:
    """Convierte a número. Devuelve la serie y cuántos valores no vacíos se perdieron."""
    if s.dtype.kind in 'ifub':
        return s.astype('float64'), 0
    texto = s.astype('string').str.strip()
    vacio = texto.isna() | texto.str.lower().isin(['', 'na', 'nan', 'null', 'none'])
    coma = texto.str.fullmatch(r'-?\d+,\d+').fillna(False)
    texto = texto.where(~coma, texto.str.replace(',', '.', regex=False))
    num = pd.to_numeric(texto, errors='coerce').astype('float64')
    return num, int((num.isna() & ~vacio).sum())


def leer_mes(ruta: Path, mes: int, variables: list[str], max_ids_invalidos: float) -> tuple[pd.DataFrame, list[Alerta]]:
    ruta = Path(ruta)
    alertas: list[Alerta] = []
    primera, sep, codificacion = _abrir(ruta)
    if sep != ',':
        alertas.append(Alerta('alerta', 'separador', f'separador {sep!r} en lugar de coma', 'se leyó con ese separador'))

    esperadas = [ID, MES, *variables]
    campos = next(csv.reader([primera], delimiter=sep))
    sin_encabezado = all(_es_numero(c.strip()) for c in campos)
    if sin_encabezado and len(campos) != len(esperadas):
        raise ArchivoRechazado('sin_encabezado', f'no hay encabezado y tiene {len(campos)} columnas en vez de '
                                                 f'{len(esperadas)}: no se puede saber qué es cada una')
    opciones = dict(sep=sep, encoding=codificacion, low_memory=False, on_bad_lines='skip')
    try:
        if sin_encabezado:
            df = pd.read_csv(ruta, header=None, names=esperadas, **opciones)
            alertas.append(Alerta('alerta', 'sin_encabezado', 'el archivo no trae encabezado',
                                  'se asumió el orden de columnas habitual'))
        else:
            df = pd.read_csv(ruta, **opciones)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as e:
        raise ArchivoRechazado('formato_invalido', f'no se pudo leer el CSV: {e}') from e
    if len(df) == 0:
        raise ArchivoRechazado('sin_filas', 'el archivo tiene encabezado pero ninguna fila')

    with open(ruta, 'rb') as f:
        lineas = sum(bloque.count(b'\n') for bloque in iter(lambda: f.read(1 << 20), b''))
    descartadas = lineas - len(df) - (0 if sin_encabezado else 1)
    if descartadas > 0:
        alertas.append(Alerta('alerta', 'lineas_descartadas', f'{descartadas} líneas vacías o mal formadas',
                              'se descartaron'))

    # nombres: sin espacios y sin distinguir mayúsculas
    canon = {c.lower(): c for c in esperadas + [CLASE]}
    df = df.rename(columns={c: canon.get(str(c).strip().lower(), str(c).strip()) for c in df.columns})
    df = df.loc[:, ~df.columns.duplicated()]
    if ID not in df.columns:
        raise ArchivoRechazado('sin_id', f'falta la columna {ID}: no se puede puntuar a nadie')
    if CLASE in df.columns:
        alertas.append(Alerta('alerta', 'trae_clase', f'el archivo trae la columna {CLASE}', 'se descartó sin usarla'))
    extra = [c for c in df.columns if c not in esperadas and c != CLASE]
    if extra:
        alertas.append(Alerta('alerta', 'columnas_extra', f'{len(extra)} columnas no esperadas: {extra[:10]}',
                              'se ignoraron'))
    faltan = [c for c in variables if c not in df.columns]
    if faltan:
        alertas.append(Alerta('alerta', 'columnas_faltantes', f'{len(faltan)} columnas: {faltan[:10]}',
                              'se crearon en NA'))

    # identificador de cliente
    ids, _ = _a_numero(df[ID])
    validos = ids.notna() & (ids == np.floor(ids)) & (ids > 0)
    if (~validos).mean() > max_ids_invalidos:
        raise ArchivoRechazado('ids_invalidos', f'{(~validos).mean():.0%} de las filas sin {ID} válido')
    if (~validos).any():
        alertas.append(Alerta('alerta', 'ids_invalidos', f'{int((~validos).sum())} filas sin {ID} válido',
                              'se descartaron'))
    df, ids = df[validos], ids[validos]

    # el mes del contenido tiene que ser el del nombre
    if MES in df.columns:
        foto, _ = _a_numero(df[MES])
        propias = foto == mes
        if not propias.any():
            raise ArchivoRechazado('mes_no_coincide', f'el nombre dice {mes} pero {MES} trae '
                                                      f'{sorted(foto.dropna().unique().astype(int))[:5]}')
        if not propias.all():
            alertas.append(Alerta('alerta', 'filas_de_otro_mes', f'{int((~propias).sum())} filas con otro {MES}',
                                  'se descartaron'))
            df, ids = df[propias], ids[propias]
    else:
        alertas.append(Alerta('alerta', 'sin_foto_mes', f'falta la columna {MES}', 'se usó el mes del nombre'))

    columnas, perdidos = {}, {}
    for v in variables:
        if v not in df.columns:
            columnas[v] = np.full(len(df), np.nan, dtype='float32')
            continue
        num, n = _a_numero(df[v])
        num = num.replace([np.inf, -np.inf], np.nan)
        columnas[v] = num.to_numpy(dtype='float32')
        if n:
            perdidos[v] = n
    if perdidos:
        peor = dict(sorted(perdidos.items(), key=lambda x: -x[1])[:10])
        alertas.append(Alerta('alerta', 'tipos_invalidos', f'valores no numéricos en {len(perdidos)} columnas: {peor}',
                              'se pasaron a NA'))

    out = pd.DataFrame({ID: ids.to_numpy(dtype='int64'), MES: np.int32(mes), **columnas})
    identicas = out.duplicated()
    if identicas.any():
        alertas.append(Alerta('alerta', 'filas_repetidas', f'{int(identicas.sum())} filas idénticas repetidas',
                              'se dejó una'))
        out = out[~identicas]
    conflicto = out.duplicated(ID)
    if conflicto.any():
        alertas.append(Alerta('alerta', 'clientes_duplicados', f'{int(conflicto.sum())} filas de más para clientes '
                              'repetidos con datos distintos', 'se usó la primera aparición'))
        out = out[~conflicto]
    return out.sort_values(ID, kind='stable').reset_index(drop=True), alertas
