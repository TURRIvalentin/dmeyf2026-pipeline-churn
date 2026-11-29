import numpy as np
from ayudas import VARIABLES, mes_sintetico

from churn import calidad, config, drift

CFG = config.CFG['calidad']


def referencia_con_meses_rotos():
    perfiles = {}
    for i, m in enumerate(range(201901, 201911)):
        df = mes_sintetico(m, range(3000))
        if i < 6:                      # rota en la mayoría de los meses: no tiene que definir lo normal
            df['mpayroll'] = np.float32(0)
        perfiles[m] = calidad.perfil(df, VARIABLES)
    return calidad.referencia(perfiles, CFG)


def test_detecta_cero_nulo_y_constante():
    ref = referencia_con_meses_rotos()
    assert ref.no_cero['mpayroll'] > 0.4
    df = mes_sintetico(202001, range(3000))
    assert calidad.rotas(calidad.perfil(df, VARIABLES), ref, CFG) == []
    df['mpayroll'] = np.float32(0)
    df['mcuentas_saldo'] = np.float32(np.nan)
    df['cliente_edad'] = np.float32(40)
    rotas = calidad.rotas(calidad.perfil(df, VARIABLES), ref, CFG)
    assert sorted(rotas) == ['cliente_edad', 'mcuentas_saldo', 'mpayroll']
    limpio = calidad.anular(df, rotas)
    assert limpio[rotas].isna().all().all() and (df.mpayroll == 0).all()   # no modifica el original


def test_mes_roto_por_filas_y_por_importancia():
    roto, alertas = calidad.evaluar_mes(1000, 1010, [], None, CFG)
    assert not roto and alertas == []
    roto, alertas = calidad.evaluar_mes(900, 1000, [], None, CFG)
    assert not roto and alertas[0].nivel == 'alerta'
    roto, alertas = calidad.evaluar_mes(500, 1000, [], None, CFG)
    assert roto and alertas[0].nivel == 'roto'
    imp = {'ctrx_quarter': 0.5, 'mpayroll': 0.05}
    assert not calidad.evaluar_mes(1000, 1000, ['mpayroll'], imp, CFG)[0]
    assert calidad.evaluar_mes(1000, 1000, ['ctrx_quarter'], imp, CFG)[0]
    muchas = [f'v{i}' for i in range(CFG['max_variables_rotas'] + 1)]
    assert calidad.evaluar_mes(1000, 1000, muchas, {}, CFG)[0]


def test_psi():
    rng = np.random.default_rng(1)
    x = rng.normal(100, 10, 50_000)
    ref = drift.referencia(x)
    assert drift.psi(ref, rng.normal(100, 10, 50_000)) < 0.01
    assert drift.psi(ref, rng.normal(130, 10, 50_000)) > 0.25
    assert drift.psi(ref, np.full(1000, np.nan)) > 0.25
    assert drift.psi(drift.referencia(np.zeros(100)), np.zeros(100)) < 1e-6
    assert drift.semaforo(0.05, 0.1, 0.25) == 'verde' and drift.semaforo(0.3, 0.1, 0.25) == 'rojo'
