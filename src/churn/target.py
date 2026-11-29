"""clase_ternaria a partir de qué clientes aparecen en los dos meses siguientes."""
import numpy as np

SIN_CLASE = None


def clase_ternaria(ids: np.ndarray, ids_m1: np.ndarray | None, ids_m2: np.ndarray | None) -> np.ndarray:
    """Clase del mes t. BAJA+1: no está en t+1. BAJA+2: está en t+1 pero no en t+2. CONTINUA: está en
    ambos. Lo que todavía no se puede saber queda en None (con solo t+1 se conoce quién es BAJA+1)."""
    clase = np.full(len(ids), SIN_CLASE, dtype=object)
    if ids_m1 is None:
        return clase
    en_m1 = np.isin(ids, ids_m1)
    clase[~en_m1] = 'BAJA+1'
    if ids_m2 is None:
        return clase
    en_m2 = np.isin(ids, ids_m2)
    clase[en_m1 & en_m2] = 'CONTINUA'
    clase[en_m1 & ~en_m2] = 'BAJA+2'
    return clase
