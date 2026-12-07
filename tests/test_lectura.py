import csv

import numpy as np
import pandas as pd
import pytest
from ayudas import VARIABLES, escribir, mes_sintetico

from churn import lectura
from churn.secuencia import ArchivoRechazado

MES = 202001


@pytest.fixture
def base():
    return mes_sintetico(MES, range(1000, 1200))


def leer(ruta):
    df, alertas = lectura.leer_mes(ruta, MES, VARIABLES, 0.05)
    assert list(df.columns) == ['numero_de_cliente', 'foto_mes', *VARIABLES]
    assert df.numero_de_cliente.is_unique and df.numero_de_cliente.is_monotonic_increasing
    return df, {a.codigo for a in alertas}


def codigo_rechazo(ruta):
    with pytest.raises(ArchivoRechazado) as e:
        lectura.leer_mes(ruta, MES, VARIABLES, 0.05)
    return e.value.codigo


def test_archivo_sano(tmp_path, base):
    escribir(base, tmp_path / 'a.csv')
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == set() and len(df) == 200
    np.testing.assert_allclose(df[VARIABLES], base[VARIABLES])


def test_columnas_faltantes_extra_y_en_otro_orden(tmp_path, base):
    sucio = base.drop(columns='mpayroll').assign(nueva=1)
    escribir(sucio[sucio.columns[::-1]], tmp_path / 'a.csv')
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == {'columnas_faltantes', 'columnas_extra'}
    assert df.mpayroll.isna().all() and 'nueva' not in df


def test_punto_y_coma_con_coma_decimal(tmp_path, base):
    escribir(base, tmp_path / 'a.csv', sep=';', decimal=',')
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == {'separador'}
    np.testing.assert_allclose(df.mcuentas_saldo, base.mcuentas_saldo, rtol=1e-6)


def test_sin_encabezado(tmp_path, base):
    escribir(base, tmp_path / 'a.csv', header=False)
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == {'sin_encabezado'} and len(df) == 200
    escribir(base.drop(columns='mpayroll'), tmp_path / 'b.csv', header=False)
    assert codigo_rechazo(tmp_path / 'b.csv') == 'sin_encabezado'


def test_tipos_cambiados(tmp_path, base):
    sucio = base.astype({'ctrx_quarter': object})
    sucio.loc[:9, 'ctrx_quarter'] = 'error'
    escribir(sucio, tmp_path / 'a.csv')
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == {'tipos_invalidos'} and df.ctrx_quarter.isna().sum() == 10


def test_duplicados_clase_y_otro_mes(tmp_path, base):
    sucio = base.assign(clase_ternaria='CONTINUA')
    identica = sucio.iloc[[0]]
    distinta = sucio.iloc[[1]].assign(mpayroll=999.0)
    otro_mes = sucio.iloc[[2]].assign(foto_mes=201912, numero_de_cliente=5)
    escribir(__import__('pandas').concat([sucio, identica, distinta, otro_mes]), tmp_path / 'a.csv')
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == {'trae_clase', 'filas_repetidas', 'clientes_duplicados', 'filas_de_otro_mes'}
    assert len(df) == 200 and 5 not in set(df.numero_de_cliente)


def test_ids_invalidos(tmp_path, base):
    sucio = base.astype({'numero_de_cliente': object})
    sucio.loc[:3, 'numero_de_cliente'] = ''
    escribir(sucio, tmp_path / 'a.csv')
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == {'ids_invalidos'} and len(df) == 196
    sucio.loc[:50, 'numero_de_cliente'] = ''
    escribir(sucio, tmp_path / 'b.csv')
    assert codigo_rechazo(tmp_path / 'b.csv') == 'ids_invalidos'


def test_linea_con_campos_de_mas(tmp_path, base):
    escribir(base, tmp_path / 'a.csv')
    with open(tmp_path / 'a.csv', 'a', encoding='utf-8') as f:
        f.write('1,2,3,4,5,6,7,8,9,10,11\n')
    df, codigos = leer(tmp_path / 'a.csv')
    assert codigos == {'lineas_descartadas'} and len(df) == 200


@pytest.mark.parametrize('texto, codigo', [
    ('', 'archivo_vacio'),
    ('numero_de_cliente,foto_mes\n', 'sin_filas'),
    ('hola\n', 'formato_invalido'),
    ('foto_mes,mpayroll\n202001,1\n', 'sin_id'),
    ('numero_de_cliente,foto_mes\n1,201912\n', 'mes_no_coincide'),
])
def test_rechazos(tmp_path, texto, codigo):
    (tmp_path / 'a.csv').write_text(texto, encoding='utf-8')
    assert codigo_rechazo(tmp_path / 'a.csv') == codigo


# ---- "cualquier slice del dataset de un mes, como viene en crudo" (consigna de la clase) ----
# El crudo: coma, sin comillas, punto decimal, LF, 154 columnas, sin columna de clase, y un cliente cuyo
# id viene en notación científica (4.8e+07 = 48000000). Variantes reales de partirlo por foto_mes.

def _como_crudo(base):
    """Texto como el crudo: el primer cliente con el id en notación científica."""
    d = base.copy().astype({'numero_de_cliente': object})
    d.loc[0, 'numero_de_cliente'] = '4.8e+07'
    return d


VARIANTES = {
    'corte_directo': lambda d, p: d.to_csv(p, index=False, lineterminator='\n'),
    'sin_encabezado': lambda d, p: d.to_csv(p, index=False, header=False, lineterminator='\n'),
    'crlf': lambda d, p: d.to_csv(p, index=False, lineterminator='\r\n'),
    'pandas_con_indice': lambda d, p: d.to_csv(p, lineterminator='\n'),
    'ids_con_punto_cero': lambda d, p: d.assign(numero_de_cliente=pd.to_numeric(d.numero_de_cliente).astype(float))
                                        .to_csv(p, index=False, lineterminator='\n'),
    'otro_orden': lambda d, p: d[list(d.columns[::-1])].to_csv(p, index=False, lineterminator='\n'),
    'excel_es_ar': lambda d, p: d.to_csv(p, sep=';', decimal=',', index=False, lineterminator='\r\n',
                                         encoding='utf-8-sig'),
    'r_write_csv': lambda d, p: d.set_axis(d.index.astype(str)).to_csv(p, quoting=csv.QUOTE_NONNUMERIC,
                                                                       na_rep='NA', lineterminator='\n'),
}


@pytest.mark.parametrize('variante', VARIANTES)
def test_partir_el_crudo_por_mes(tmp_path, base, variante):
    """Cualquier forma razonable de partir el crudo se lee con los mismos valores y no se rechaza."""
    d = _como_crudo(base.assign(mpayroll=base.mpayroll.where(base.index % 7 != 0)))   # con faltantes
    VARIANTES['corte_directo'](d, tmp_path / 'ref.csv')
    VARIANTES[variante](d, tmp_path / 'a.csv')
    ref, _ = leer(tmp_path / 'ref.csv')
    df, codigos = leer(tmp_path / 'a.csv')
    assert 48_000_000 in set(ref.numero_de_cliente)                     # el id en notación científica
    assert ref.equals(df)                                               # mismos clientes, mismos valores
    assert codigos <= {'sin_encabezado', 'columnas_extra', 'separador'}  # solo avisos de forma


def test_la_clase_se_descarta_y_no_cambia_nada(tmp_path, base):
    """Si el archivo trae clase_ternaria (con cualquier valor), se descarta y lo leído es idéntico."""
    escribir(base, tmp_path / 'sin.csv')
    ref, _ = leer(tmp_path / 'sin.csv')
    for valor in ('BAJA+2', 'CONTINUA', None):
        escribir(base.assign(clase_ternaria=valor), tmp_path / 'con.csv')
        df, codigos = leer(tmp_path / 'con.csv')
        assert 'clase_ternaria' not in df.columns and ref.equals(df) and 'trae_clase' in codigos
