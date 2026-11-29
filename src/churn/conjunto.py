"""Arma matrices de entrenamiento y de puntuación a partir de la historia guardada por mes."""
from pathlib import Path

import numpy as np
import pandas as pd

from . import calidad, fe, meses, modelo


class Historia:
    """Meses guardados en parquet. Cada lectura aplica las variables rotas de ese mes, así los
    lags que salen de un mes roto también quedan en NA."""

    def __init__(self, carpeta: Path, carpeta_target: Path, variables: list[str], rotas: dict[int, list[str]]):
        self.carpeta, self.carpeta_target = Path(carpeta), Path(carpeta_target)
        self.variables, self.rotas = list(variables), {int(m): v for m, v in rotas.items()}
        self._cache: dict[int, pd.DataFrame | None] = {}

    def mes(self, mes: int) -> pd.DataFrame | None:
        if mes not in self._cache:
            ruta = self.carpeta / f'{mes}.parquet'
            df = pd.read_parquet(ruta) if ruta.exists() else None
            self._cache[mes] = None if df is None else calidad.anular(df, self.rotas.get(mes, []))
            if len(self._cache) > 4:      # en memoria quedan solo los últimos meses usados
                self._cache.pop(next(iter(self._cache)))
        return self._cache[mes]

    def matriz(self, mes: int) -> tuple[np.ndarray, np.ndarray]:
        actual = self.mes(mes)
        if actual is None:
            raise FileNotFoundError(f'no está el mes {mes} en {self.carpeta}')
        anteriores = [self.mes(meses.sumar(mes, -k)) for k in fe.ORDENES]
        return fe.matriz_mes(actual, anteriores, self.variables)

    def clase(self, mes: int, ids: np.ndarray) -> np.ndarray:
        t = pd.read_parquet(self.carpeta_target / f'{mes}.parquet')
        pos = pd.Index(t.numero_de_cliente).get_indexer(ids)
        assert (pos >= 0).all(), f'el target de {mes} no tiene a todos los clientes'
        return t.clase_ternaria.to_numpy(dtype=object)[pos]

    def entrenamiento(self, lista: list[int], fraccion: float, semilla: int) -> tuple[np.ndarray, np.ndarray]:
        """(X, y) de varios meses, con undersampling de CONTINUA. Exige target completo."""
        bloques, etiquetas = [], []
        for m in lista:
            ids, X = self.matriz(m)
            clase = self.clase(m, ids)
            assert pd.notna(clase).all(), f'{m} no tiene el target completo: no se puede entrenar'
            filas = modelo.muestra(ids, clase, m, fraccion, semilla)
            bloques.append(X[filas])
            etiquetas.append(modelo.positivos(clase[filas]))
            del X
        return np.concatenate(bloques), np.concatenate(etiquetas)
