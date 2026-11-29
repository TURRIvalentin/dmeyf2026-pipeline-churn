"""Lo que hace la app al procesar un mes, sin Streamlit (para poder testearlo).

Toda la operación sobre la VM y los buckets la hace infra/gcp.py: acá solo se ordenan los pasos, se
avisa el avance y se interpreta el resultado. El sha y el nombre del archivo se validan con el mismo
código del pipeline (src/churn).
"""
import importlib.util
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'src'))
if 'gcp' not in sys.modules:                                   # el mismo módulo para la app y los tests
    _spec = importlib.util.spec_from_file_location('gcp', RAIZ / 'infra' / 'gcp.py')
    sys.modules['gcp'] = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(sys.modules['gcp'])
gcp = sys.modules['gcp']

from churn.archivos import sha256  # noqa: E402
from churn.secuencia import ArchivoRechazado, mes_del_nombre  # noqa: E402

LIMITE_SEGUNDOS = 15 * 60
# Archivos que la app recibe por la pantalla: quedan acá solo mientras se suben (datos/ no va al repo).
CARPETA_SUBIDAS = RAIZ / 'datos' / 'app_subidas'

ETAPAS = {
    'vm': 'Prender la VM',
    'codigo': 'Actualizar el código',
    'subir': 'Subir el archivo a input/',
    'bajando': 'Bajar el estado del bucket',
    'procesando': 'Procesar el mes',
    'subiendo': 'Subir resultados y reporte',
    'salida': 'Bajar la salida',
}
# Líneas de correr.sh y del pipeline que marcan en qué etapa está la corrida en la VM.
MARCAS = [('== bajando el estado', 'bajando'), ('Procesando ', 'procesando'), ('RECHAZADO ', 'procesando'),
          ('No hay nada para procesar', 'procesando'), ('Esperan su turno', 'procesando'),
          ('== subiendo resultados', 'subiendo')]


def etapa_de_linea(linea: str) -> str | None:
    return next((etapa for marca, etapa in MARCAS if marca in linea), None)


@dataclass
class Resultado:
    archivo: str
    ensayo: bool
    estado: str = 'sin procesar'      # ok, alerta, roto, error, rechazado, en espera, sin cambios, sin procesar
    motivo: str = ''
    mes: int | None = None
    estrategia: str | None = None
    enviados: int | None = None
    clientes: int | None = None
    segundos: float | None = None     # desde que se sube el archivo hasta que terminó la corrida
    codigo: int | None = None
    salida_local: Path | None = None
    alertas: list = field(default_factory=list)


def interpretar(nombre: str, sha: str, antes: dict | None, despues: dict | None, lineas: list[str],
                codigo: int | None) -> Resultado:
    """Qué pasó con el archivo, mirando el registro antes y después de correr (no la salida de texto,
    salvo para el caso de un mes que espera su turno)."""
    r = Resultado(archivo=nombre, ensayo=False, codigo=codigo)
    antes, despues = antes or {}, despues or {}
    rechazo = despues.get('rechazos', {}).get(nombre)
    if rechazo and rechazo.get('sha256') == sha:
        r.estado, r.motivo = 'rechazado', rechazo.get('motivo', '')
        return r
    try:
        r.mes = mes_del_nombre(nombre)
    except ArchivoRechazado as e:
        r.estado, r.motivo = 'rechazado', e.motivo
        return r
    hecho = despues.get('procesados', {}).get(str(r.mes))
    if hecho and hecho.get('sha256') == sha:
        previo = antes.get('procesados', {}).get(str(r.mes))
        if previo and previo.get('sha256') == sha:
            r.estado, r.motivo = 'sin cambios', 'ese mismo archivo ya estaba procesado: no se vuelve a procesar'
        else:
            r.estado = hecho.get('estado', 'ok')
        return r
    espera = next((x for x in lineas if 'Esperan su turno' in x and nombre in x), None)
    if espera:
        r.estado, r.motivo = 'en espera', espera.strip()
        return r
    r.motivo = next((x for x in reversed(lineas) if x.strip() and not x.startswith('$')), '') or \
        gcp.CODIGOS.get(codigo, f'código {codigo}')
    return r


def guardar_subida(nombre: str, contenido: bytes) -> Path:
    """Guarda el archivo arrastrado a la pantalla con su nombre original (sin carpetas)."""
    CARPETA_SUBIDAS.mkdir(parents=True, exist_ok=True)
    ruta = CARPETA_SUBIDAS / Path(nombre).name
    ruta.write_bytes(contenido)
    return ruta


def procesar(ruta: Path, ensayo: bool, evento: Callable[[str, object], None], confirmado_produccion: bool = False,
             borrar_local: bool = True) -> Resultado:
    """Prende la VM si hace falta, actualiza el código, sube el archivo a input/, corre y baja la salida.
    `evento(tipo, valor)`: ('etapa', (clave, estado)), ('log', línea), ('cronometro', inicio)."""
    if not ensayo and not confirmado_produccion:
        raise PermissionError('Producción necesita una confirmación explícita')
    ruta = Path(ruta)
    sha, lineas = sha256(ruta), []

    def etapa(clave, estado):
        evento('etapa', (clave, estado))

    def linea(texto):
        lineas.append(texto)
        evento('log', texto)
        if (e := etapa_de_linea(texto)) is not None:
            evento('linea_etapa', e)

    anterior, gcp.salida = gcp.salida, linea
    try:
        etapa('vm', 'en curso')
        if gcp.estado_vm() == 'RUNNING':
            etapa('vm', 'ya estaba prendida')
        else:
            gcp.encender()
            if not gcp.esperar_ssh():
                raise RuntimeError('La VM no aceptó SSH después de prenderla')
            etapa('vm', 'ok')
        etapa('codigo', 'en curso')
        gcp.actualizar_codigo()
        etapa('codigo', 'ok')
        antes = gcp.registro(ensayo)
        if antes is None and ensayo:
            raise RuntimeError('El ensayo no está preparado: tocar "Reiniciar ensayo"')
        inicio = time.time()
        evento('cronometro', inicio)
        etapa('subir', 'en curso')
        gcp.subir_archivo(ruta, ensayo)
        etapa('subir', 'ok')
        codigo = gcp.correr_mes(ensayo)
        segundos = time.time() - inicio
        r = interpretar(ruta.name, sha, antes, gcp.registro(ensayo), lineas, codigo)
        r.ensayo, r.segundos = ensayo, segundos
        if r.estado in ('ok', 'alerta', 'roto', 'error', 'emergencia', 'sin cambios') and r.mes:
            resumen = gcp.resumen_mes(r.mes, ensayo) or {}
            r.estrategia, r.enviados, r.clientes = resumen.get('estrategia'), resumen.get('enviados'), \
                resumen.get('clientes')
            r.alertas = [a for a in resumen.get('alertas', []) if a.get('nivel') != 'info']
            if r.estado != 'sin cambios':
                r.motivo = resumen.get('motivo', '')
            etapa('salida', 'en curso')
            r.salida_local = gcp.bajar_archivo_salida(r.mes, ensayo)
            etapa('salida', 'ok')
        return r
    finally:
        gcp.salida = anterior
        if borrar_local and ruta.parent == CARPETA_SUBIDAS:
            ruta.unlink(missing_ok=True)            # la copia de la pantalla ya está en el bucket


def meses_del_registro(reg: dict | None) -> list[dict]:
    """Tabla para la pantalla: meses procesados y archivos rechazados."""
    if not reg:
        return []
    filas = [{'mes / archivo': m, 'estado': v.get('estado'), 'archivo': v.get('archivo'),
              'cuándo (UTC)': (v.get('ts') or '')[:16].replace('T', ' ')}
             for m, v in sorted(reg.get('procesados', {}).items(), reverse=True) if re.fullmatch(r'\d{6}', m)]
    filas += [{'mes / archivo': n, 'estado': f'rechazado: {v.get("motivo", "")}', 'archivo': n,
               'cuándo (UTC)': (v.get('ts') or '')[:16].replace('T', ' ')}
              for n, v in sorted(reg.get('rechazos', {}).items())]
    return filas
