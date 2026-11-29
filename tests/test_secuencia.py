import pytest

from churn import secuencia
from churn.secuencia import ArchivoRechazado


def archivo(carpeta, nombre, texto='a,b\n1,2\n'):
    ruta = carpeta / nombre
    ruta.write_text(texto, encoding='utf-8')
    return ruta


def rechazo(ruta, registro):
    with pytest.raises(ArchivoRechazado) as e:
        secuencia.validar(ruta, registro)
    return e.value.codigo


@pytest.mark.parametrize('nombre', ['20201.csv', '202013.csv', '202001.txt', '202001 (1).csv', 'enero.csv',
                                    '202001.CSV.bak', '199912.csv'])
def test_nombres_invalidos(tmp_path, nombre):
    reg = secuencia.leer_registro(tmp_path / 'reg.json', 201912)
    assert rechazo(archivo(tmp_path, nombre), reg) == 'nombre_invalido'


def test_secuencia_completa(tmp_path):
    ruta_reg = tmp_path / 'reg.json'
    reg = secuencia.leer_registro(ruta_reg, 201912)
    assert rechazo(archivo(tmp_path, '202002.csv'), reg) == 'mes_salteado'
    assert rechazo(archivo(tmp_path, '201912.csv'), reg) == 'fuera_de_orden'
    enero = archivo(tmp_path, '202001.csv', 'x\n1\n')
    assert secuencia.validar(enero, reg) == 202001
    secuencia.marcar(ruta_reg, reg, 202001, enero, 'ok')
    reg = secuencia.leer_registro(ruta_reg, 201912)
    assert rechazo(enero, reg) == 'repetido'
    copia = archivo(tmp_path, '202002.csv', 'x\n1\n')
    assert rechazo(copia, reg) == 'contenido_repetido'
    assert secuencia.validar(archivo(tmp_path, '202002.csv', 'x\n2\n'), reg) == 202002
