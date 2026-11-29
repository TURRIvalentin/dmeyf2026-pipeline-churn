import numpy as np
from ayudas import VARIABLES, mes_sintetico

from churn import archivos, fe, target
from churn.conjunto import Historia


def test_lags_por_calendario_y_clientes_nuevos():
    t2 = mes_sintetico(201911, [1, 2, 3])
    t1 = mes_sintetico(201912, [3, 1])            # el 2 faltó este mes; orden distinto
    t0 = mes_sintetico(202001, [1, 2, 3, 4])      # el 4 es nuevo
    ids, X = fe.matriz_mes(t0, [t1, t2], VARIABLES)
    nombres = fe.nombres(VARIABLES)
    assert X.shape == (4, 5 * len(VARIABLES)) and len(nombres) == X.shape[1] and list(ids) == [1, 2, 3, 4]
    col = lambda n: X[:, nombres.index(n)]
    v = 'mcuentas_saldo'
    assert col(f'{v}_lag1')[0] == t1.set_index('numero_de_cliente')[v][1]
    assert col(f'{v}_lag1')[2] == t1.set_index('numero_de_cliente')[v][3]
    assert np.isnan(col(f'{v}_lag1')[1])          # faltó en t-1: NA, no hereda t-2
    assert col(f'{v}_lag2')[1] == t2.set_index('numero_de_cliente')[v][2]
    assert np.isnan(X[3, len(VARIABLES):]).all()  # cliente nuevo: sin historia
    assert col(f'{v}_delta2')[0] == col(v)[0] - col(f'{v}_lag2')[0]


def test_sin_meses_anteriores():
    _, X = fe.matriz_mes(mes_sintetico(201901, [1, 2]), [None, None], VARIABLES)
    assert np.isnan(X[:, len(VARIABLES):]).all()


def test_entrenamiento_y_produccion_calculan_lo_mismo(tmp_path):
    """Con toda la historia o solo con los tres meses necesarios: matrices idénticas."""
    meses = [201909, 201910, 201911, 201912]
    todo, solo = tmp_path / 'todo', tmp_path / 'solo'
    for m in meses:
        df = mes_sintetico(m, range(m % 100, 300 + m % 100))
        archivos.guardar_parquet(df, todo / f'{m}.parquet')
        if m != 201909:
            archivos.guardar_parquet(df, solo / f'{m}.parquet')
    rotas = {201911: ['mpayroll']}
    a = Historia(todo, tmp_path, VARIABLES, rotas)
    for m in meses:
        a.matriz(m)                      # como en entrenamiento, recorriendo mes por mes
    ids_a, X_a = a.matriz(201912)
    ids_b, X_b = Historia(solo, tmp_path, VARIABLES, rotas).matriz(201912)
    np.testing.assert_array_equal(ids_a, ids_b)
    np.testing.assert_array_equal(X_a, X_b)
    assert np.isnan(X_a[:, fe.nombres(VARIABLES).index('mpayroll_lag1')]).all()   # el mes roto tampoco entra por lag


def test_clase_ternaria():
    ids = np.array([1, 2, 3])
    m1, m2 = np.array([2, 3, 9]), np.array([3])
    assert list(target.clase_ternaria(ids, m1, m2)) == ['BAJA+1', 'BAJA+2', 'CONTINUA']
    assert list(target.clase_ternaria(ids, m1, None)) == ['BAJA+1', None, None]
    assert list(target.clase_ternaria(ids, None, None)) == [None, None, None]
