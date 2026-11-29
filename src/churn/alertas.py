"""Alertas estructuradas: qué se detectó y qué hizo el pipeline. Una línea JSON por alerta."""
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

# info: se registra. alerta: se sigue, pero hay que mirarlo. roto: el mes pasa a la estrategia de
# respaldo. rechazo: el archivo no se procesa. error: falla inesperada del pipeline (sale igual una
# salida de emergencia con E1).
NIVELES = ('info', 'alerta', 'roto', 'rechazo', 'error')


@dataclass
class Alerta:
    nivel: str
    codigo: str        # corto y estable, para filtrar (ej. 'columnas_faltantes')
    detalle: str       # qué se detectó
    accion: str        # qué hizo el pipeline

    def __post_init__(self):
        assert self.nivel in NIVELES, self.nivel


def registrar(ruta: Path, mes, alertas: list[Alerta]) -> None:
    """Agrega al final del log (el log es acumulativo y no se reescribe)."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat(timespec='seconds')
    with open(ruta, 'a', encoding='utf-8') as f:
        for a in alertas:
            f.write(json.dumps({'ts': ts, 'mes': mes, **asdict(a)}, ensure_ascii=False) + '\n')
