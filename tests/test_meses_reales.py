"""Meses reales de 2019 corrompidos a propósito. Se saltean si no están los datos locales
(requieren haber corrido entrenamiento/01_preparar_datos.py)."""
import numpy as np
import pandas as pd
import pytest

from churn import archivos, calidad, config, lectura

DEFINICION = archivos.leer_json(config.DATOS / 'definicion' / 'definicion.json')
pytestmark = pytest.mark.skipif(DEFINICION is None, reason='no hay datos locales de 2019')
MES = 201909


@pytest.fixture(scope='module')
def real():
    variables = DEFINICION['variables']
    df = pd.read_parquet(config.HISTORIA / f'{MES}.parquet')
    ref = pd.read_csv(config.DATOS / 'definicion' / 'referencia_calidad.csv').set_index('variable')
    return df, variables, ref


def procesar(df, tmp_path, real):
    _, variables, ref = real
    df.to_csv(tmp_path / f'{MES}.csv', index=False, lineterminator='\n')
    leido, alertas = lectura.leer_mes(tmp_path / f'{MES}.csv', MES, variables, 0.05)
    rotas = calidad.rotas(calidad.perfil(leido, variables), ref, config.CFG['calidad'])
    return leido, {a.codigo for a in alertas}, rotas


def test_mes_sano(tmp_path, real):
    leido, codigos, rotas = procesar(real[0], tmp_path, real)
    assert codigos == set() and rotas == [] and len(leido) == len(real[0])
    np.testing.assert_allclose(leido[real[1]].to_numpy(), real[0][real[1]].to_numpy(), rtol=1e-6)


def test_variables_en_cero_y_nulas(tmp_path, real):
    df = real[0].copy()
    df['ctrx_quarter'] = 0.0
    df['mcuentas_saldo'] = np.nan
    _, _, rotas = procesar(df, tmp_path, real)
    assert sorted(rotas) == ['ctrx_quarter', 'mcuentas_saldo']


def test_mes_truncado(tmp_path, real):
    leido, _, rotas = procesar(real[0].iloc[:50_000], tmp_path, real)
    roto, alertas = calidad.evaluar_mes(len(leido), len(real[0]), rotas, {}, config.CFG['calidad'])
    assert roto and alertas[0].codigo == 'cantidad_clientes'


def test_celdas_rotas_conocidas_de_2019():
    assert {'mrentabilidad', 'mactivos_margen', 'mcomisiones'} <= set(DEFINICION['rotas']['201905'])
    assert {'mrentabilidad', 'chomebanking_transacciones'} <= set(DEFINICION['rotas']['201910'])
    assert DEFINICION['rotas']['201909'] == []
