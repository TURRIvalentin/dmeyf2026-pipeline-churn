"""Ganancia real de un mes ya etiquetado (llega con dos meses de atraso), por estrategia."""
import numpy as np
import pandas as pd

from . import modelo


def medir(scores: pd.DataFrame, clase: np.ndarray, corte: float, cfg: dict) -> list[dict]:
    """`scores`: numero_de_cliente y una columna prob_<estrategia> por estrategia."""
    g = cfg['ganancia']
    ids = scores.numero_de_cliente.to_numpy()
    baja2 = np.asarray(clase) == 'BAJA+2'
    valor = np.where(baja2, g['acierto'], -g['estimulo'])
    fracciones = modelo.fracciones_de_corte(cfg['corte'])
    filas = []
    for col in [c for c in scores.columns if c.startswith('prob_')]:
        p = scores[col].to_numpy(dtype='float64')
        if np.isnan(p).all():
            continue
        enviar = modelo.enviar(ids, p, corte).astype(bool)
        curva = modelo.curva_ganancia(p, clase, fracciones, g)
        filas.append({
            'estrategia': col[5:], 'ganancia': int(valor[enviar].sum()),
            'ganancia_maxima_posible': int(baja2.sum() * g['acierto']),
            'ganancia_mejor_corte': int(curva.max()), 'mejor_corte': float(fracciones[int(np.argmax(curva))]),
            'auc': modelo.auc(modelo.positivos(clase), p), 'baja2': int(baja2.sum()),
            'baja2_capturadas': int((baja2 & enviar).sum()), 'enviados': int(enviar.sum()),
        })
    return filas


def curvas(scores: pd.DataFrame, clase: np.ndarray, cfg: dict) -> pd.DataFrame:
    """Curva de ganancia contra corte (fracción de clientes enviados), por estrategia.
    Los empates se resuelven igual que en `enviar`: el valor en el corte del catálogo es la ganancia medida."""
    ids = scores.numero_de_cliente.to_numpy()
    fracciones = modelo.fracciones_de_corte(cfg['corte'])
    partes = []
    for col in [c for c in scores.columns if c.startswith('prob_')]:
        p = scores[col].to_numpy(dtype='float64')
        if np.isnan(p).all():
            continue
        partes.append(pd.DataFrame({'estrategia': col[5:], 'fraccion': fracciones,
                                    'ganancia': modelo.curva_ganancia(p, clase, fracciones, cfg['ganancia'], ids)}))
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=['estrategia', 'fraccion', 'ganancia'])
