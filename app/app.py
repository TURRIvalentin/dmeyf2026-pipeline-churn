"""Operación del pipeline sin terminal. Corre solo en esta PC (127.0.0.1): no se publica.

Abrir con app.bat (doble clic). Toda la operación es la de infra/gcp.py, a través de app/operacion.py.
"""
import queue
import sys
import threading
import time
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))      # app/operacion.py, se lance como se lance
from operacion import ETAPAS, LIMITE_SEGUNDOS, gcp, guardar_subida, meses_del_registro, procesar

st.set_page_config(page_title='Pipeline de churn', page_icon='📊', layout='wide')
ss = st.session_state
ss.setdefault('modo', 'ensayo')
ss.setdefault('log', [])
ss.setdefault('resultado', None)
ENSAYO_COLOR, PRODUCCION_COLOR = '#1f6feb', '#cf222e'
ICONO = {'pendiente': '⬜', 'en curso': '⏳', 'ok': '✅', 'ya estaba prendida': '✅', 'error': '❌',
         'rechazado': '⛔', 'salteada': '➖'}


def loguear(linea: str) -> None:
    ss.log.append(linea)
    del ss.log[:-2000]


def con_log(funcion, *args):
    """Corre una función de gcp.py mostrando su salida en el log de la pantalla."""
    anterior, gcp.salida = gcp.salida, loguear
    try:
        return funcion(*args)
    except SystemExit as e:
        st.error(f'Falló: {e}')
    finally:
        gcp.salida = anterior


@st.cache_data(ttl=20, show_spinner=False)
def estado_vm() -> str:
    return gcp.estado_vm()


@st.cache_data(ttl=20, show_spinner=False)
def registro(ensayo: bool) -> dict | None:
    return gcp.registro(ensayo)


def refrescar():
    estado_vm.clear()
    registro.clear()


ensayo = ss.modo == 'ensayo'

# ---------------------------------------------------------------- modo
color, nombre_modo = (ENSAYO_COLOR, 'MODO ENSAYO') if ensayo else (PRODUCCION_COLOR, 'MODO PRODUCCIÓN')
st.markdown(f'<div style="background:{color};color:#fff;font-size:2.4rem;font-weight:800;text-align:center;'
            f'padding:14px;border-radius:10px;letter-spacing:2px">{nombre_modo}</div>', unsafe_allow_html=True)
st.caption('Ensayo: prefijo ensayo/ en los buckets; no toca el estado de producción.' if ensayo else
           'Producción: cada mes procesado queda en el estado real y se procesa una sola vez.')

eleccion = st.radio('Modo', ['Ensayo', 'Producción'], index=0 if ensayo else 1, horizontal=True)
if eleccion == 'Ensayo' and not ensayo:
    ss.modo, ss.resultado = 'ensayo', None
    st.rerun()
if eleccion == 'Producción' and ensayo:
    with st.container(border=True):
        st.warning('**Producción** usa el estado real: cada archivo se procesa una sola vez y queda registrado.')
        confirmacion = st.text_input('Para pasar a producción, escribí PRODUCCION')
        if st.button('Confirmar: pasar a producción', type='primary', disabled=confirmacion.strip() != 'PRODUCCION'):
            ss.modo, ss.resultado = 'produccion', None
            st.rerun()

# ---------------------------------------------------------------- VM
st.subheader('VM')
vm = estado_vm()
c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
c1.metric('Estado de la VM', vm)
if c2.button('Prender', disabled=vm == 'RUNNING', width='stretch'):
    with st.spinner('Prendiendo la VM...'):
        con_log(gcp.encender)
    refrescar()
    st.rerun()
if c3.button('Apagar', disabled=vm == 'TERMINATED', width='stretch'):
    with st.spinner('Apagando la VM...'):
        con_log(gcp.apagar)
    refrescar()
    st.rerun()
if c4.button('Actualizar estado', width='stretch'):
    refrescar()
    st.rerun()
if vm == 'RUNNING':
    st.info('La VM está prendida (~0,34 USD por hora). Apagala al terminar.')

# ---------------------------------------------------------------- reiniciar ensayo
if ensayo:
    with st.expander('Reiniciar ensayo (deja el ensayo igual al estado de producción actual)'):
        seguro = st.checkbox('Sí, borrar el ensayo actual y copiar el estado de producción')
        if st.button('Reiniciar ensayo', disabled=not seguro):
            with st.spinner('Copiando el estado de producción a ensayo/ (solo se lee producción)...'):
                con_log(gcp.reiniciar_ensayo)
            ss.resultado = None
            refrescar()
            st.rerun()

# ---------------------------------------------------------------- procesar
st.subheader('Procesar un mes')
reg = registro(ensayo)
if reg is None:
    st.warning('No hay registro en este entorno.' + (' Tocá "Reiniciar ensayo".' if ensayo else ''))
else:
    st.write(f'Último mes procesado: **{reg.get("ultimo_mes")}**. Toca el siguiente.')
archivo = st.file_uploader('Arrastrá el .csv del mes (nombre <yyyymm>.csv)', type=['csv'])
etiqueta = 'Procesar en ENSAYO' if ensayo else 'Procesar en PRODUCCIÓN'
if st.button(etiqueta, type='primary', disabled=archivo is None):
    eventos: queue.Queue = queue.Queue()
    resultado: dict = {}
    ruta = guardar_subida(archivo.name, archivo.getvalue())

    def trabajo():
        try:
            resultado['r'] = procesar(ruta, ensayo, lambda t, v: eventos.put((t, v)), confirmado_produccion=not ensayo)
        except BaseException as e:  # noqa: BLE001 (se muestra en pantalla)
            resultado['error'] = f'{type(e).__name__}: {e}'

    hilo = threading.Thread(target=trabajo, daemon=True)
    hilo.start()
    estados = {k: 'pendiente' for k in ETAPAS}
    remotas = ['bajando', 'procesando', 'subiendo']
    inicio = None
    caja_etapas, caja_reloj, caja_barra = st.empty(), st.empty(), st.empty()
    with st.expander('Salida en vivo', expanded=False):
        caja_log = st.empty()
    while hilo.is_alive() or not eventos.empty():
        while not eventos.empty():
            tipo, valor = eventos.get()
            if tipo == 'etapa':
                estados[valor[0]] = valor[1]
            elif tipo == 'linea_etapa':
                for anterior in remotas[:remotas.index(valor)]:
                    estados[anterior] = 'ok'
                estados[valor] = 'en curso'
            elif tipo == 'cronometro':
                inicio = valor
            elif tipo == 'log':
                loguear(valor)
                if valor.startswith('RECHAZADO'):
                    estados['procesando'] = 'rechazado'
        caja_etapas.markdown('\n'.join(f'{ICONO.get(e, "⏳")} {ETAPAS[k]} — {e}' for k, e in estados.items()))
        if inicio:
            seg = time.time() - inicio
            caja_reloj.metric('Tiempo desde que el archivo entra a input/', f'{int(seg // 60)}:{int(seg % 60):02d}',
                              f'límite 15:00', delta_color='off')
            caja_barra.progress(min(seg / LIMITE_SEGUNDOS, 1.0))
        caja_log.code('\n'.join(ss.log[-40:]) or ' ')
        time.sleep(0.5)
    ss.resultado = resultado
    refrescar()
    st.rerun()

# ---------------------------------------------------------------- resultado
res = ss.resultado
if res:
    st.subheader('Resultado')
    if 'error' in res:
        st.error(f'La corrida no terminó: {res["error"]}. Mirá la salida de gcloud abajo.')
    else:
        r = res['r']
        color_estado = {'ok': 'green', 'alerta': 'orange', 'roto': 'red', 'error': 'red', 'emergencia': 'red',
                        'rechazado': 'red', 'en espera': 'blue', 'sin cambios': 'gray'}.get(r.estado, 'gray')
        st.markdown(f'### {r.archivo} → :{color_estado}[**{r.estado.upper()}**]'
                    + (' (ensayo)' if r.ensayo else ' (PRODUCCIÓN)'))
        if r.motivo:
            st.write(f'**Por qué / detalle:** {r.motivo}')
        m1, m2, m3, m4 = st.columns(4)
        m1.metric('Mes', r.mes or '—')
        m2.metric('Estrategia usada', r.estrategia or '—')
        m3.metric('Envíos', f'{r.enviados:,}'.replace(',', '.') if r.enviados is not None else '—',
                  f'de {r.clientes:,} clientes'.replace(',', '.') if r.clientes else None, delta_color='off')
        if r.segundos is not None:
            m4.metric('Tiempo (contra 15 min)', f'{r.segundos / 60:.1f} min',
                      'dentro del límite' if r.segundos < LIMITE_SEGUNDOS else 'EXCEDIDO',
                      delta_color='normal' if r.segundos < LIMITE_SEGUNDOS else 'inverse')
        if r.alertas:
            st.write('**Alertas del mes:**')
            st.dataframe(pd.DataFrame(r.alertas)[['nivel', 'codigo', 'detalle', 'accion']], hide_index=True,
                         width='stretch')
        if r.salida_local and Path(r.salida_local).exists():
            st.download_button(f'Descargar churn_{r.mes}.csv', Path(r.salida_local).read_bytes(),
                               file_name=f'churn_{r.mes}.csv', mime='text/csv', type='primary')
            st.caption(f'También quedó en {r.salida_local}')
    st.link_button('Abrir el reporte', gcp.url_reporte(ensayo))

# ---------------------------------------------------------------- meses y log
st.subheader('Meses ya procesados ' + ('(ensayo)' if ensayo else '(producción)'))
filas = meses_del_registro(reg)
if filas:
    st.dataframe(pd.DataFrame(filas), hide_index=True, width='stretch')
else:
    st.write('Ninguno.')
st.link_button('Abrir el reporte de este entorno', gcp.url_reporte(ensayo))

with st.expander('Salida cruda de gcloud', expanded=False):
    st.code('\n'.join(ss.log[-500:]) or 'Sin salida todavía.')
