import numpy as np
import pytest

from churn import archivos, config, modelo


def test_muestra_no_depende_del_orden_y_deja_todas_las_bajas():
    ids = np.arange(100_000) + 29_000_000
    clase = np.where(ids % 100 == 0, 'BAJA+2', 'CONTINUA').astype(object)
    a = modelo.muestra(ids, clase, 201903, 0.2, 7)
    orden = np.random.default_rng(0).permutation(len(ids))
    np.testing.assert_array_equal(modelo.muestra(ids[orden], clase[orden], 201903, 0.2, 7), a[orden])
    assert a[clase == 'BAJA+2'].all()
    assert abs(a[clase == 'CONTINUA'].mean() - 0.2) < 0.01
    assert (a != modelo.muestra(ids, clase, 201904, 0.2, 7)).any()      # cada mes sortea distinto
    assert modelo.muestra(ids, clase, 201903, 1.0, 7).all()


def test_semillerio_se_corta_a_la_hora_limite():
    from time import perf_counter

    from churn import entrenar
    rng = np.random.default_rng(0)
    X, y = rng.normal(size=(500, 3)), rng.integers(0, 2, 500)
    d = entrenar.dataset(X, y, ['a', 'b', 'c'])
    hp = {'num_leaves': 4, 'learning_rate': 0.1, 'min_data_in_leaf': 5}
    assert len(entrenar.semillerio(d, hp, 5, [1, 2], hora_limite=perf_counter() + 600)) == 2
    with pytest.raises(entrenar.TiempoAgotado, match='árbol 1 de'):
        entrenar.semillerio(d, hp, 5, [1, 2], hora_limite=perf_counter())


def test_curvas_coinciden_con_enviar_aun_con_empates():
    import pandas as pd

    from churn import medicion
    cfg = config.CFG
    rng = np.random.default_rng(1)
    n = 2000
    ids = rng.permutation(np.arange(10_000, 10_000 + n))
    p = rng.choice([0.1, 0.2, 0.3, 0.9], size=n)                # muchos empates
    clase = rng.choice(np.array(['BAJA+2', 'CONTINUA'], dtype=object), size=n, p=[0.05, 0.95])
    curvas = medicion.curvas(pd.DataFrame({'numero_de_cliente': ids, 'prob_E1': p, 'prob_E2': p[::-1]}), clase, cfg)
    assert set(curvas.estrategia) == {'E1', 'E2'}
    valor = np.where(clase == 'BAJA+2', cfg['ganancia']['acierto'], -cfg['ganancia']['estimulo'])
    for f in (0.01, 0.028, 0.05):
        en_curva = curvas.query('estrategia == "E1"').set_index('fraccion').ganancia.loc[round(f, 6)]
        assert en_curva == valor[modelo.enviar(ids, p, f).astype(bool)].sum()


def test_calibrar():
    p = np.array([0.01, 0.5, 0.99])
    q = modelo.calibrar(p, 0.2)
    assert (q < p).all() and (np.diff(q) > 0).all()
    assert q[1] == pytest.approx(0.1 / 0.6)
    np.testing.assert_array_equal(modelo.calibrar(p, 1.0), p)


def test_sanear():
    p, alertas = modelo.sanear([0.2, np.nan, np.inf, -0.1, 1.5])
    assert list(p) == [0.2, 0.0, 0.0, 0.0, 1.0]
    assert {a.codigo for a in alertas} == {'probabilidad_nan', 'probabilidad_fuera_de_rango'}


def test_envios_y_ganancia():
    ids = np.array([4, 3, 2, 1])
    p = np.array([0.9, 0.5, 0.5, 0.1])
    assert list(modelo.enviar(ids, p, 0.5)) == [1, 0, 1, 0]            # empate: menor número de cliente
    clase = np.array(['BAJA+2', 'BAJA+1', 'CONTINUA', 'BAJA+2'], dtype=object)
    g = modelo.curva_ganancia(p, clase, np.array([0.0, 0.25, 0.5, 1.0]), config.CFG['ganancia'])
    assert list(g) == [0, 1_072_500, 1_045_000, 2_090_000]
    assert modelo.auc(np.array([1, 0, 1, 0]), np.array([0.9, 0.1, 0.8, 0.2])) == 1.0


def test_escritura_atomica_no_deja_archivos_a_medias(tmp_path):
    destino = tmp_path / 'salida.json'
    archivos.guardar_json({'v': 1}, destino)
    with pytest.raises(RuntimeError):
        with archivos.escritura_atomica(destino) as tmp:
            tmp.write_text('a medio escribir', encoding='utf-8')
            raise RuntimeError('corte')
    assert archivos.leer_json(destino) == {'v': 1}
    assert [p.name for p in tmp_path.iterdir()] == ['salida.json']


def test_lightgbm_trata_el_na_como_cero_si_la_variable_no_tuvo_na_al_entrenar():
    """El motivo de E5: pasar a NA una variable rota no la saca del modelo si no tuvo NA al entrenar."""
    import lightgbm as lgb
    rng = np.random.default_rng(0)
    saldo, otra = rng.lognormal(10, 1, 5_000), rng.normal(0, 1, 5_000)     # sin NA al entrenar
    y = (saldo < np.quantile(saldo, 0.2)).astype(int)
    m = lgb.train({'objective': 'binary', 'verbosity': -1, 'num_leaves': 8}, lgb.Dataset(np.column_stack([saldo, otra]), y), 30)
    con_na = m.predict(np.column_stack([np.full(10, np.nan), otra[:10]]))
    np.testing.assert_array_equal(con_na, m.predict(np.column_stack([np.zeros(10), otra[:10]])))
