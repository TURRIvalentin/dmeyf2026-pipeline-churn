"""Lectura de config.toml y rutas.

Todas las rutas cuelgan de una carpeta de datos (CHURN_DATOS, o ./datos por defecto), que es la
misma estructura que tiene el bucket. Los tests usan otra carpeta con `rutas(tmp)`.
"""
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DATOS = Path(os.environ.get('CHURN_DATOS', RAIZ / 'datos'))

with open(RAIZ / 'config.toml', 'rb') as f:
    CFG = tomllib.load(f)


@dataclass(frozen=True)
class Rutas:
    base: Path

    @property
    def crudo(self): return self.base / CFG['datos']['crudo']
    @property
    def historia(self): return self.base / 'historia'        # un parquet por mes, tal como llegó (validado)
    @property
    def target(self): return self.base / 'target'            # clase_ternaria por mes, a medida que se completa
    @property
    def definicion(self): return self.base / 'definicion'    # variables y celdas rotas de 2019
    @property
    def resultados(self): return self.base / 'resultados'    # bayesiana y evaluación
    @property
    def optuna(self): return self.base / 'optuna'
    @property
    def catalogo(self): return self.base / 'catalogo'        # modelos versionados
    @property
    def produccion(self): return self.base / 'produccion'    # estado de producción
    @property
    def input(self): return self.base / 'input'
    @property
    def output(self): return self.base / 'output'
    @property
    def reporte(self): return self.base / 'reporte'
    @property
    def registro(self): return self.produccion / 'registro.json'
    @property
    def estado(self): return self.produccion / 'meses.json'
    @property
    def alertas(self): return self.produccion / 'alertas.jsonl'


def rutas(base=None) -> Rutas:
    return Rutas(Path(base) if base else DATOS)


RUTAS = rutas()
# nombres que usan los scripts de entrenamiento
CRUDO, HISTORIA, TARGET, CATALOGO, OPTUNA = RUTAS.crudo, RUTAS.historia, RUTAS.target, RUTAS.catalogo, RUTAS.optuna
