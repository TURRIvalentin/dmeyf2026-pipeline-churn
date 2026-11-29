import numpy as np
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
