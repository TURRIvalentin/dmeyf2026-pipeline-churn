"""Nombre del archivo, orden de los meses y registro de lo ya procesado (idempotencia)."""
import re
from datetime import datetime, timezone
from pathlib import Path

from . import archivos, meses

PATRON = re.compile(r'^(20\d{2}(?:0[1-9]|1[0-2]))\.csv$')


class ArchivoRechazado(Exception):
    """El archivo no se procesa. `codigo` es estable; el mensaje explica qué hacer."""

    def __init__(self, codigo: str, motivo: str):
        super().__init__(motivo)
        self.codigo, self.motivo = codigo, motivo


def mes_del_nombre(nombre: str) -> int:
    m = PATRON.match(nombre)
    if not m:
        raise ArchivoRechazado('nombre_invalido', f'"{nombre}" no respeta el formato <yyyymm>.csv (ej. 202001.csv)')
    return int(m.group(1))


def leer_registro(ruta: Path, ultimo_inicial: int) -> dict:
    """`ultimo_inicial` es el último mes de la historia con la que arranca producción (201912)."""
    return archivos.leer_json(ruta, {'ultimo_mes': ultimo_inicial, 'procesados': {}})


def validar(ruta_archivo: Path, registro: dict) -> int:
    """Devuelve el mes si el archivo es el que corresponde procesar; si no, ArchivoRechazado."""
    ruta_archivo = Path(ruta_archivo)
    mes = mes_del_nombre(ruta_archivo.name)
    esperado = meses.sumar(registro['ultimo_mes'], 1)
    if str(mes) in registro['procesados']:
        raise ArchivoRechazado('repetido', f'{mes} ya se procesó el {registro["procesados"][str(mes)]["ts"]}')
    if mes < esperado:
        raise ArchivoRechazado('fuera_de_orden', f'llegó {mes}, pero el último procesado es '
                                                 f'{registro["ultimo_mes"]}: se esperaba {esperado}')
    if mes > esperado:
        raise ArchivoRechazado('mes_salteado', f'llegó {mes} y falta {esperado}: procesar primero {esperado}')
    huella = archivos.sha256(ruta_archivo)
    for otro, datos in registro['procesados'].items():
        if datos['sha256'] == huella:
            raise ArchivoRechazado('contenido_repetido', f'el contenido es idéntico al del mes {otro} ya procesado')
    return mes


def marcar(ruta: Path, registro: dict, mes: int, ruta_archivo: Path, estado: str) -> dict:
    """Se llama al final, cuando la salida y el reporte ya quedaron escritos."""
    nuevo = {**registro, 'ultimo_mes': mes, 'procesados': dict(registro['procesados'])}
    nuevo['procesados'][str(mes)] = {
        'archivo': Path(ruta_archivo).name, 'sha256': archivos.sha256(ruta_archivo), 'estado': estado,
        'ts': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    archivos.guardar_json(nuevo, ruta)
    return nuevo
