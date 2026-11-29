"""Escrituras atómicas: se escribe a un temporal en la misma carpeta y se renombra.
Si la corrida se corta a la mitad, el archivo final queda como estaba (o no existe)."""
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pandas as pd


@contextmanager
def escritura_atomica(destino: Path):
    """Entrega una ruta temporal; solo si el bloque termina bien reemplaza al destino."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=destino.parent, prefix=f'.{destino.name}.', suffix='.tmp')
    os.close(fd)
    tmp = Path(tmp)
    try:
        yield tmp
        os.replace(tmp, destino)
    finally:
        tmp.unlink(missing_ok=True)


def guardar_parquet(df: pd.DataFrame, destino: Path) -> None:
    with escritura_atomica(destino) as tmp:
        df.to_parquet(tmp, index=False)


def guardar_csv(df: pd.DataFrame, destino: Path) -> None:
    with escritura_atomica(destino) as tmp:
        df.to_csv(tmp, index=False, lineterminator='\n')


def guardar_json(obj, destino: Path) -> None:
    with escritura_atomica(destino) as tmp:
        tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding='utf-8')


def leer_json(ruta: Path, defecto=None):
    ruta = Path(ruta)
    if not ruta.exists():
        return defecto
    return json.loads(ruta.read_text(encoding='utf-8'))


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, 'rb') as f:
        for bloque in iter(lambda: f.read(1 << 20), b''):
            h.update(bloque)
    return h.hexdigest()
