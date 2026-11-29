"""Presentación de la app: CSS propio y piezas de HTML. Sin Streamlit y sin recursos externos.

Los colores semánticos salen de src/churn/paleta.py, los mismos del reporte: ok verde, alerta ámbar,
roto rojo, rechazado gris, en espera azul. El acento de la pantalla depende del modo (azul ensayo,
rojo producción).
"""
import html

from churn import paleta

FONDO, PANEL, TARJETA, BORDE, TEXTO, TENUE = '#0a0f1c', '#0f1729', '#131d33', '#24324f', '#e7ecf5', '#8d9ab0'
PASOS = [('vm', 'Prender'), ('codigo', 'Actualizar'), ('subir', 'Subir'), ('procesar', 'Procesar'),
         ('salida', 'Bajar'), ('reporte', 'Reporte')]
SUBETAPA = {'bajando': 'bajando el estado', 'procesando': 'procesando el mes', 'subiendo': 'subiendo resultados'}
LIMITE_SEG, OBJETIVO_SEG = 15 * 60, 12 * 60

ALERTAS = {
    'separador': 'El archivo venía con otro separador',
    'sin_encabezado': 'El archivo no traía encabezado',
    'lineas_descartadas': 'Había líneas que no se pudieron leer',
    'trae_clase': 'El archivo traía la clase (no debería)',
    'columnas_extra': 'Llegaron columnas que no se esperaban',
    'columnas_faltantes': 'Faltaban columnas',
    'ids_invalidos': 'Había clientes sin un número válido',
    'filas_de_otro_mes': 'Había filas de otro mes',
    'sin_foto_mes': 'Faltaba la columna del mes',
    'tipos_invalidos': 'Había texto en columnas numéricas',
    'filas_repetidas': 'Había filas repetidas',
    'clientes_duplicados': 'Había clientes duplicados',
    'variables_rotas': 'Llegaron variables rotas (casi todo en cero, vacío o constante)',
    'cantidad_clientes': 'La cantidad de clientes cambió mucho',
    'target_no_confiable': 'Un mes anterior no sirve para medir ni para reentrenar',
    'sin_mes_anterior': 'Falta el mes anterior en la historia',
    'estrategia_fallida': 'Una estrategia falló',
    'estrategia_no_oficial': 'Se usó una estrategia distinta de la oficial',
    'e2_sin_reentreno': 'No hubo tiempo para reentrenar E2',
    'e2_cortado': 'El reentreno de E2 se cortó por tiempo',
    'tiempo_excedido': 'El mes tardó más de 15 minutos',
    'probabilidad_nan': 'Había probabilidades vacías',
    'probabilidad_fuera_de_rango': 'Había probabilidades fuera de rango',
    'error_inesperado': 'Falla inesperada del pipeline',
}


def e(x) -> str:
    return html.escape('' if x is None else str(x))


def _hex_rgba(color: str, alfa: float) -> str:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return f'rgba({r},{g},{b},{alfa})'


def color_estado(estado: str | None) -> str:
    return paleta.ESTADO.get(estado or '', paleta.GRIS)


def acento(ensayo: bool) -> str:
    return paleta.ENSAYO if ensayo else paleta.PRODUCCION


def css(ensayo: bool) -> str:
    a = acento(ensayo)
    borde_app = f'box-shadow: inset 0 0 0 3px {a};' if not ensayo else ''
    return f"""<style>
:root {{ --cp-acento:{a}; --cp-acento-suave:{_hex_rgba(a, .14)}; --cp-fondo:{FONDO}; --cp-panel:{PANEL};
  --cp-tarjeta:{TARJETA}; --cp-borde:{BORDE}; --cp-texto:{TEXTO}; --cp-tenue:{TENUE}; }}
html, body {{ font-family: "Inter", "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, Roboto,
  "Helvetica Neue", Arial, sans-serif; }}
.stApp {{ background: radial-gradient(1100px 520px at 8% -12%, {_hex_rgba(a, .16)}, transparent 60%),
  radial-gradient(900px 500px at 100% 0%, rgba(120,140,190,.07), transparent 60%), {FONDO}; {borde_app} }}
.stApp::before {{ content:""; position:fixed; inset:0 0 auto 0; height:{'3px' if ensayo else '6px'};
  background:{a}; z-index:999999; {'' if ensayo else f'box-shadow:0 0 18px {_hex_rgba(a, .8)};'} }}
header[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 2.4rem; padding-bottom: 3rem; max-width: 1320px; }}
h1, h2, h3, h4 {{ letter-spacing: -.01em; }}
/* widgets nativos con el acento del modo */
.stButton > button, .stDownloadButton > button, .stLinkButton > a {{ border-radius: 10px; font-weight: 600;
  border: 1px solid {BORDE}; transition: all .15s ease; }}
.stButton > button:hover, .stLinkButton > a:hover {{ border-color: {a}; color: {TEXTO}; }}
.stButton > button[kind="primary"], .stDownloadButton > button[kind="primary"] {{ background: {a};
  border-color: {a}; color: #fff; box-shadow: 0 6px 20px {_hex_rgba(a, .35)}; }}
.stButton > button[kind="primary"]:hover, .stDownloadButton > button[kind="primary"]:hover {{
  filter: brightness(1.12); color:#fff; }}
.stButton > button[kind="primary"]:disabled {{ background: {_hex_rgba(a, .25)}; box-shadow:none; color:#ffffff99; }}
[data-testid="stFileUploaderDropzone"] {{ background: {TARJETA}; border: 1.5px dashed {_hex_rgba(a, .55)};
  border-radius: 14px; }}
[data-testid="stExpander"] details {{ background: {PANEL}; border: 1px solid {BORDE}; border-radius: 12px; }}
[data-testid="stVerticalBlockBorderWrapper"] {{ border-radius: 14px; }}
div[data-testid="stRadio"] label p {{ font-weight: 600; }}
/* piezas propias */
.cp-head {{ display:flex; align-items:center; justify-content:space-between; gap:24px; padding:20px 26px;
  background: linear-gradient(135deg, {PANEL}, {TARJETA}); border:1px solid {BORDE}; border-radius:18px;
  box-shadow: 0 10px 30px rgba(0,0,0,.35); margin-bottom: 14px; }}
.cp-marca {{ display:flex; align-items:center; gap:16px; }}
.cp-logo {{ width:46px; height:46px; border-radius:12px; display:grid; place-items:center; font-weight:800;
  font-size:20px; color:#fff; background: linear-gradient(135deg, {a}, {_hex_rgba(a, .55)});
  box-shadow: 0 6px 18px {_hex_rgba(a, .45)}; }}
.cp-titulo {{ font-size:1.45rem; font-weight:750; color:{TEXTO}; line-height:1.1; }}
.cp-sub {{ color:{TENUE}; font-size:.86rem; margin-top:4px; }}
.cp-derecha {{ display:flex; align-items:center; gap:18px; }}
.cp-modo {{ padding:10px 22px; border-radius:12px; font-weight:850; font-size:1.35rem; letter-spacing:.14em;
  color:#fff; background:{a}; box-shadow: 0 8px 24px {_hex_rgba(a, .45)}; text-transform:uppercase; }}
.cp-modo small {{ display:block; font-size:.62rem; letter-spacing:.2em; opacity:.8; font-weight:700; }}
.cp-vm {{ display:flex; align-items:center; gap:10px; padding:10px 14px; border-radius:12px; background:{FONDO};
  border:1px solid {BORDE}; color:{TEXTO}; font-weight:600; font-size:.9rem; }}
.cp-vm small {{ display:block; color:{TENUE}; font-weight:500; font-size:.75rem; }}
.cp-luz {{ width:12px; height:12px; border-radius:50%; background:{paleta.GRIS}; }}
.cp-luz.on {{ background:#2fd36b; box-shadow:0 0 0 0 rgba(47,211,107,.6); animation: cp-latido 1.8s infinite; }}
.cp-luz.mid {{ background:{paleta.AMBAR}; }}
@keyframes cp-latido {{ 0% {{ box-shadow:0 0 0 0 rgba(47,211,107,.55); }} 70% {{ box-shadow:0 0 0 9px rgba(47,211,107,0); }}
  100% {{ box-shadow:0 0 0 0 rgba(47,211,107,0); }} }}
.cp-aviso-prod {{ margin: 0 0 14px; padding:10px 16px; border-radius:12px; border:1px solid {_hex_rgba(a, .6)};
  background:{_hex_rgba(a, .12)}; color:#ffd7d9; font-weight:600; }}
.cp-kpis {{ display:grid; grid-template-columns: repeat(5, minmax(0,1fr)); gap:14px; margin: 6px 0 18px; }}
.cp-kpi {{ background:{TARJETA}; border:1px solid {BORDE}; border-radius:16px; padding:16px 18px; position:relative;
  overflow:hidden; }}
.cp-kpi::after {{ content:""; position:absolute; inset:auto 0 0 0; height:3px; background:var(--cp-k, {BORDE}); }}
.cp-kpi .l {{ color:{TENUE}; font-size:.74rem; text-transform:uppercase; letter-spacing:.09em; font-weight:650; }}
.cp-kpi .v {{ color:{TEXTO}; font-size:1.65rem; font-weight:780; margin-top:6px; font-variant-numeric:tabular-nums; }}
.cp-kpi .s {{ color:{TENUE}; font-size:.8rem; margin-top:2px; }}
.cp-seccion {{ color:{TEXTO}; font-size:1.05rem; font-weight:720; margin: 6px 0 10px; display:flex;
  align-items:center; gap:10px; }}
.cp-seccion::before {{ content:""; width:4px; height:18px; border-radius:2px; background:{a}; }}
.cp-stepper {{ display:flex; align-items:flex-start; justify-content:space-between; gap:6px; padding:18px 14px 10px;
  background:{TARJETA}; border:1px solid {BORDE}; border-radius:16px; }}
.cp-paso {{ flex:1; display:flex; flex-direction:column; align-items:center; position:relative; text-align:center; }}
.cp-paso:not(:last-child)::after {{ content:""; position:absolute; top:18px; left:calc(50% + 22px); right:calc(-50% + 22px);
  height:2px; background:{BORDE}; }}
.cp-paso.done:not(:last-child)::after {{ background:{paleta.VERDE}; }}
.cp-circ {{ width:36px; height:36px; border-radius:50%; display:grid; place-items:center; font-weight:800;
  font-size:.95rem; border:2px solid {BORDE}; color:{TENUE}; background:{FONDO}; z-index:1; }}
.cp-paso.done .cp-circ {{ background:{paleta.VERDE}; border-color:{paleta.VERDE}; color:#fff; }}
.cp-paso.err .cp-circ {{ background:{paleta.ROJO}; border-color:{paleta.ROJO}; color:#fff; }}
.cp-paso.rech .cp-circ {{ background:{paleta.GRIS}; border-color:{paleta.GRIS}; color:#fff; }}
.cp-paso.wait .cp-circ {{ background:{paleta.AZUL}; border-color:{paleta.AZUL}; color:#fff; }}
.cp-paso.cur .cp-circ {{ border-color:{a}; color:{a}; animation: cp-pulso 1.4s infinite; }}
@keyframes cp-pulso {{ 0% {{ box-shadow:0 0 0 0 {_hex_rgba(a, .6)}; }} 70% {{ box-shadow:0 0 0 12px {_hex_rgba(a, 0)}; }}
  100% {{ box-shadow:0 0 0 0 {_hex_rgba(a, 0)}; }} }}
.cp-paso .n {{ margin-top:8px; font-weight:650; font-size:.85rem; color:{TEXTO}; }}
.cp-paso .d {{ font-size:.72rem; color:{TENUE}; min-height:1em; }}
.cp-paso.cur .n {{ color:{a}; }}
.cp-reloj {{ display:flex; align-items:center; gap:22px; padding:16px 20px; margin-top:12px; background:{TARJETA};
  border:1px solid {BORDE}; border-radius:16px; }}
.cp-reloj .t {{ font-size:2.6rem; font-weight:800; font-variant-numeric:tabular-nums; color:var(--cp-r);
  font-family: "Cascadia Mono", "SF Mono", Consolas, ui-monospace, monospace; line-height:1; }}
.cp-reloj .t small {{ font-size:1rem; color:{TENUE}; font-weight:600; }}
.cp-barra {{ flex:1; }}
.cp-barra .fondo {{ height:10px; border-radius:6px; background:{FONDO}; border:1px solid {BORDE}; overflow:hidden;
  position:relative; }}
.cp-barra .lleno {{ height:100%; border-radius:6px; background:var(--cp-r); transition: width .4s ease; }}
.cp-barra .marca {{ position:absolute; top:-3px; bottom:-3px; width:2px; background:{TENUE}; left:80%; }}
.cp-barra .leyenda {{ display:flex; justify-content:space-between; color:{TENUE}; font-size:.74rem; margin-top:6px; }}
.cp-tarjeta {{ background:{TARJETA}; border:1px solid {BORDE}; border-left:6px solid var(--cp-e); border-radius:18px;
  padding:20px 24px; box-shadow: 0 10px 30px rgba(0,0,0,.3); }}
.cp-tarjeta .arriba {{ display:flex; align-items:center; justify-content:space-between; gap:12px; }}
.cp-tarjeta .archivo {{ color:{TENUE}; font-size:.85rem; }}
.cp-tarjeta .mes {{ font-size:1.6rem; font-weight:800; color:{TEXTO}; }}
.cp-estado {{ padding:7px 16px; border-radius:999px; background:var(--cp-e); color:#fff; font-weight:800;
  letter-spacing:.08em; text-transform:uppercase; font-size:.9rem; }}
.cp-porque {{ margin:12px 0 4px; color:{TEXTO}; font-size:.95rem; }}
.cp-datos {{ display:grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap:12px; margin-top:14px; }}
.cp-dato {{ background:{FONDO}; border:1px solid {BORDE}; border-radius:12px; padding:10px 14px; }}
.cp-dato .l {{ color:{TENUE}; font-size:.72rem; text-transform:uppercase; letter-spacing:.08em; font-weight:650; }}
.cp-dato .v {{ color:{TEXTO}; font-size:1.2rem; font-weight:750; margin-top:3px; font-variant-numeric:tabular-nums; }}
.cp-alertas {{ margin-top:14px; display:flex; flex-direction:column; gap:8px; }}
.cp-alerta {{ display:flex; gap:12px; align-items:flex-start; background:{FONDO}; border:1px solid {BORDE};
  border-radius:12px; padding:10px 14px; }}
.cp-alerta .p {{ width:10px; height:10px; border-radius:50%; margin-top:6px; flex:none; background:var(--cp-a); }}
.cp-alerta .q {{ color:{TEXTO}; font-weight:650; font-size:.9rem; }}
.cp-alerta .h {{ color:{TENUE}; font-size:.82rem; }}
.cp-chips {{ display:flex; flex-wrap:wrap; gap:8px; }}
.cp-chip {{ display:flex; flex-direction:column; align-items:center; min-width:74px; padding:8px 10px; border-radius:12px;
  background:{_hex_rgba('#ffffff', .02)}; border:1px solid var(--cp-c); }}
.cp-chip .m {{ font-weight:750; color:{TEXTO}; font-size:.92rem; font-variant-numeric:tabular-nums; }}
.cp-chip .e {{ font-size:.7rem; font-weight:800; text-transform:uppercase; letter-spacing:.06em; color:var(--cp-c); }}
.cp-leyenda {{ display:flex; gap:14px; flex-wrap:wrap; color:{TENUE}; font-size:.75rem; margin-top:10px; }}
.cp-leyenda i {{ display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:5px; }}
.cp-vacio {{ color:{TENUE}; font-size:.9rem; padding:14px; border:1px dashed {BORDE}; border-radius:12px; }}
@media (max-width: 1100px) {{ .cp-kpis {{ grid-template-columns: repeat(2, minmax(0,1fr)); }}
  .cp-datos {{ grid-template-columns: repeat(2, minmax(0,1fr)); }} }}
</style>"""


def encabezado(ensayo: bool, estado_vm: str, costo_hora: float) -> str:
    modo = 'ENSAYO' if ensayo else 'PRODUCCIÓN'
    luz, texto, sub = {'RUNNING': ('on', 'VM prendida', f'~{costo_hora:.2f} USD por hora'.replace('.', ',')),
                       'TERMINATED': ('', 'VM apagada', 'sin costo de cómputo')}.get(
        estado_vm, ('mid', f'VM {estado_vm.lower()}', 'en transición'))
    return (f'<div class="cp-head" data-modo="{"ensayo" if ensayo else "produccion"}" data-vm="{e(estado_vm)}">'
            f'<div class="cp-marca"><div class="cp-logo">CP</div><div><div class="cp-titulo">Churn Pipeline · Banco</div>'
            f'<div class="cp-sub">Retención de clientes premium · operación mensual del modelo de bajas</div></div></div>'
            f'<div class="cp-derecha"><div class="cp-vm"><span class="cp-luz {luz}"></span><div>{e(texto)}'
            f'<small>{e(sub)}</small></div></div><div class="cp-modo"><small>modo</small>{modo}</div></div></div>')


def aviso_produccion() -> str:
    return ('<div class="cp-aviso-prod">Estás operando sobre el estado REAL de producción: cada archivo se procesa '
            'una sola vez y queda registrado.</div>')


def _millones(x) -> str:
    return '—' if x is None else f'${x / 1e6:,.1f}M'.replace(',', 'X').replace('.', ',').replace('X', '.')


def kpis(k: dict, oficial: str) -> str:
    est, minutos = k.get('estado'), k.get('minutos')
    color_min = paleta.GRIS if minutos is None else (paleta.VERDE if minutos * 60 < OBJETIVO_SEG else
                                                      paleta.AMBAR if minutos * 60 < LIMITE_SEG else paleta.ROJO)
    tarjetas = [
        ('Último mes procesado', e(k.get('ultimo_mes') or '—'), 'del registro', paleta.AZUL),
        ('Estado del último mes', e((est or '—').upper()), 'ok · alerta · roto', color_estado(est)),
        ('Estrategia en uso', e(k.get('estrategia') or '—'), f'oficial: {e(oficial)}', paleta.SERIES[1]),
        (f'Ganancia acumulada {e(oficial)}', _millones(k.get('ganancia_oficial')),
         f'{k.get("meses_medidos", 0)} meses medidos (llega con 2 meses de atraso)', paleta.VERDE),
        ('Tiempo del último mes', '—' if minutos is None else f'{minutos:.1f} min'.replace('.', ','),
         'límite 15 min · objetivo < 12', color_min),
    ]
    return '<div class="cp-kpis">' + ''.join(
        f'<div class="cp-kpi" style="--cp-k:{c}"><div class="l">{l}</div><div class="v">{v}</div>'
        f'<div class="s">{s}</div></div>' for l, v, s, c in tarjetas) + '</div>'


def estado_pasos(etapas: dict[str, str], resultado_estado: str | None = None, terminado: bool = False) -> dict:
    """Pasa las etapas de operacion.ETAPAS a los 6 pasos del stepper: {paso: (clase, detalle)}.
    clase: '' pendiente, 'cur' en curso, 'done', 'err', 'rech' (rechazado), 'wait' (en espera)."""
    def simple(clave):
        v = etapas.get(clave, 'pendiente')
        return {'en curso': ('cur', ''), 'ok': ('done', ''), 'ya estaba prendida': ('done', 'ya estaba prendida'),
                'error': ('err', '')}.get(v, ('', ''))
    pasos = {'vm': simple('vm'), 'codigo': simple('codigo'), 'subir': simple('subir')}
    remotas = [etapas.get(k, 'pendiente') for k in ('bajando', 'procesando', 'subiendo')]
    if resultado_estado == 'rechazado' or 'rechazado' in remotas:
        pasos['procesar'] = ('rech', 'rechazado')
    elif resultado_estado == 'en espera':
        pasos['procesar'] = ('wait', 'espera su turno')
    elif terminado or etapas.get('salida', 'pendiente') != 'pendiente':
        pasos['procesar'] = ('done', '')
    elif 'en curso' in remotas:
        actual = ['bajando', 'procesando', 'subiendo'][remotas.index('en curso')]
        pasos['procesar'] = ('cur', SUBETAPA[actual])
    elif etapas.get('subir') == 'ok':
        pasos['procesar'] = ('cur', 'conectando con la VM')
    else:
        pasos['procesar'] = ('', '')
    pasos['salida'] = simple('salida')
    hay_salida = etapas.get('salida') == 'ok'
    pasos['reporte'] = ('done', 'actualizado') if terminado and (hay_salida or resultado_estado in (
        'rechazado', 'en espera', 'sin cambios')) else ('', '')
    if terminado and resultado_estado == 'error':
        pasos = {k: (('err', '') if v[0] in ('', 'cur') else v) for k, v in pasos.items()}
    return pasos


def stepper(pasos: dict) -> str:
    out = []
    for i, (clave, nombre) in enumerate(PASOS, 1):
        clase, detalle = pasos.get(clave, ('', ''))
        icono = {'done': '✓', 'err': '✕', 'rech': '⛔', 'wait': '…'}.get(clase, str(i))
        out.append(f'<div class="cp-paso {clase}" data-paso="{clave}" data-clase="{clase or "pendiente"}">'
                   f'<div class="cp-circ">{icono}</div><div class="n">{nombre}</div><div class="d">{e(detalle)}</div></div>')
    return '<div class="cp-stepper">' + ''.join(out) + '</div>'


def cronometro(segundos: float | None) -> str:
    s = segundos or 0
    color = (TENUE if segundos is None else paleta.VERDE if s < OBJETIVO_SEG else paleta.AMBAR if s < LIMITE_SEG
             else paleta.ROJO)
    pct = min(s / LIMITE_SEG, 1) * 100
    estado = ('esperando el archivo' if segundos is None else 'dentro del objetivo' if s < OBJETIVO_SEG else
              'cerca del límite' if s < LIMITE_SEG else 'LÍMITE EXCEDIDO')
    return (f'<div class="cp-reloj" style="--cp-r:{color}"><div class="t">{int(s // 60):02d}:{int(s % 60):02d}'
            f'<small> / 15:00</small></div><div class="cp-barra"><div class="fondo"><div class="lleno" '
            f'style="width:{pct:.1f}%"></div><div class="marca"></div></div><div class="leyenda"><span>{estado}</span>'
            f'<span>objetivo 12:00 · límite 15:00</span></div></div></div>')


def alerta_clara(a: dict) -> str:
    """Una alerta en lenguaje de negocio: qué pasó, qué hizo el pipeline y el detalle técnico."""
    color = {'alerta': paleta.AMBAR, 'roto': paleta.ROJO, 'error': paleta.ROJO, 'rechazo': paleta.GRIS}.get(
        a.get('nivel'), paleta.GRIS)
    que = ALERTAS.get(a.get('codigo'), a.get('codigo', ''))
    return (f'<div class="cp-alerta" style="--cp-a:{color}"><span class="p"></span><div><div class="q">{e(que)}</div>'
            f'<div class="h">Qué hizo el pipeline: {e(a.get("accion"))}</div><div class="h">{e(a.get("detalle"))}</div>'
            f'</div></div>')


def tarjeta_resultado(r, titulo: str, oficial: str) -> str:
    """`r`: operacion.Resultado (o un objeto con los mismos campos)."""
    color = color_estado(r.estado)
    porque = r.motivo or ''
    if porque == 'oficial':
        porque = f'Se usó la estrategia oficial ({oficial}).'
    elif r.estado in ('ok', 'alerta') and not porque:
        porque = 'Procesado.'
    envios = '—' if r.enviados is None else f'{r.enviados:,}'.replace(',', '.')
    clientes = f' de {r.clientes:,}'.replace(',', '.') if r.clientes else ''
    tiempo = '—' if r.segundos is None else f'{r.segundos / 60:.1f} min'.replace('.', ',')
    datos = [('Estrategia usada', e(r.estrategia or '—')), ('Envíos', envios + f'<small style="color:{TENUE};'
             f'font-size:.8rem">{clientes}</small>'), ('Tiempo', tiempo),
             ('Entorno', 'ensayo' if r.ensayo else f'<span style="color:{paleta.ROJO}">producción</span>')]
    alertas = ''.join(alerta_clara(a) for a in (r.alertas or []))
    return (f'<div class="cp-tarjeta" style="--cp-e:{color}" data-estado="{e(r.estado)}"><div class="arriba"><div>'
            f'<div class="archivo">{e(titulo)} · {e(r.archivo)}</div><div class="mes">{e(r.mes or "—")}</div></div>'
            f'<div class="cp-estado">{e(r.estado)}</div></div>'
            + (f'<div class="cp-porque"><b>Por qué:</b> {e(porque)}</div>' if porque else '')
            + '<div class="cp-datos">' + ''.join(f'<div class="cp-dato"><div class="l">{l}</div><div class="v">{v}</div>'
                                                 f'</div>' for l, v in datos) + '</div>'
            + (f'<div class="cp-alertas">{alertas}</div>' if alertas else '') + '</div>')


def linea_de_tiempo(meses: list[tuple[str, str]]) -> str:
    if not meses:
        return '<div class="cp-vacio">Todavía no hay meses procesados en este entorno.</div>'
    chips = ''.join(f'<div class="cp-chip" style="--cp-c:{color_estado(est)}" data-mes="{e(m)}" data-estado="{e(est)}">'
                    f'<span class="m">{e(m)}</span><span class="e">{e(est)}</span></div>' for m, est in meses)
    leyenda = ''.join(f'<span><i style="background:{c}"></i>{n}</span>' for n, c in (
        ('ok', paleta.VERDE), ('alerta', paleta.AMBAR), ('roto', paleta.ROJO), ('rechazado', paleta.GRIS),
        ('en espera', paleta.AZUL)))
    return f'<div class="cp-chips">{chips}</div><div class="cp-leyenda">{leyenda}</div>'


def seccion(titulo: str) -> str:
    return f'<div class="cp-seccion">{e(titulo)}</div>'
