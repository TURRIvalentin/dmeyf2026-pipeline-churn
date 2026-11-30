"""Operación del pipeline sin terminal. Corre solo en esta PC (127.0.0.1): no se publica.

Abrir con app.bat (doble clic). Toda la operación es la de infra/gcp.py, a través de app/operacion.py;
la presentación (CSS y piezas de HTML) está en app/estilo.py.
"""
import os
import queue
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

sys.path.insert(0, str(Path(__file__).resolve().parent))      # app/operacion.py, se lance como se lance
from operacion import (CANDADO, ETAPAS, clave_valida, gcp, guardar_subida, kpis,  # noqa: E402,I001
                       leer_estado, linea_de_tiempo, meses_del_registro, procesar, traer_subida)  # deja src/ en el path
import estilo  # noqa: E402

from churn import paleta  # noqa: E402
from churn.config import CFG  # noqa: E402

st.set_page_config(page_title='Churn Pipeline · Banco', page_icon='📊', layout='wide')
ss = st.session_state
ss.setdefault('modo', 'ensayo')
ss.setdefault('log', [])
ss.setdefault('resultado', None)
ss.setdefault('etapas', None)
ss.setdefault('segundos', None)
ss.setdefault('firma', None)          # nube: URL firmada pedida por el componente de subida
ss.setdefault('subida', None)         # nube: archivo ya subido al bucket de subidas
ss.setdefault('subida_n', 0)
OFICIAL = CFG['produccion']['oficial']
ESTRATEGIAS = CFG['produccion']['estrategias']
NUBE = gcp.NUBE

# ---------------------------------------------------------------- acceso (solo en Cloud Run)
if NUBE and not clave_valida(st.query_params.get('clave'), os.environ.get('CHURN_CLAVE')):
    st.markdown(estilo.css(True), unsafe_allow_html=True)
    st.markdown('<div class="cp-head" data-acceso="denegado"><div class="cp-marca"><div class="cp-logo">CP</div><div>'
                '<div class="cp-titulo">Churn Pipeline · Banco</div><div class="cp-sub">Acceso restringido: abrí el '
                'link completo que te compartieron (incluye la clave).</div></div></div></div>', unsafe_allow_html=True)
    st.stop()                         # sin la clave no se consulta ni se muestra nada del proyecto

_subida_directa = components.declare_component('subida_directa', path=str(Path(__file__).resolve().parent / 'subida'))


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


@st.cache_data(ttl=60, show_spinner='Leyendo el estado del entorno...')
def estado_entorno(ensayo: bool) -> dict:
    return leer_estado(ensayo)                 # las acciones de la pantalla lo refrescan (refrescar())


@st.cache_data(ttl=60, show_spinner=False)
def registro_produccion() -> dict | None:
    return gcp.registro(False)                 # solo lectura: para avisar qué se pierde al reiniciar el ensayo


def refrescar():
    estado_vm.clear()
    estado_entorno.clear()
    registro_produccion.clear()


CLAVE_REINICIO = 'confirmar_reinicio'


def limpiar_proceso():
    ss.resultado, ss.etapas, ss.segundos = None, None, None
    ss.pop(CLAVE_REINICIO, None)               # la confirmación de reinicio no sobrevive a un reinicio ni a un cambio de modo


def grafico_ganancia(med: pd.DataFrame):
    import altair as alt
    d = med.sort_values('mes').copy()
    d['acumulada'] = d.groupby('estrategia').ganancia.cumsum() / 1e6
    d['mes'] = d.mes.astype(str)
    usadas = [n for n in ESTRATEGIAS if n in set(d.estrategia)]
    return _tema(alt.Chart(d).mark_line(point=alt.OverlayMarkDef(size=55), strokeWidth=2.6).encode(
        x=alt.X('mes:N', title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y('acumulada:Q', title='millones de $', scale=alt.Scale(zero=False)),   # las cuatro están cerca
        color=alt.Color('estrategia:N', scale=alt.Scale(domain=usadas, range=paleta.SERIES[:len(usadas)]),
                        legend=alt.Legend(orient='top', title=None)),
        tooltip=['mes', 'estrategia', alt.Tooltip('acumulada:Q', format=',.1f', title='acumulada (M$)')]))


def grafico_tiempos(series: pd.DataFrame):
    import altair as alt
    d = series[['mes', 'minutos', 'estado']].copy()
    d['mes'] = d.mes.astype(str)
    d['color'] = d.minutos.map(lambda m: paleta.VERDE if m < 12 else paleta.AMBAR if m < 15 else paleta.ROJO)
    barras = alt.Chart(d).mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5, size=26).encode(
        x=alt.X('mes:N', title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y('minutos:Q', title='minutos', scale=alt.Scale(domain=[0, 16])),
        color=alt.Color('color:N', scale=None), tooltip=['mes', alt.Tooltip('minutos:Q', format='.1f'), 'estado'])
    limite = alt.Chart(pd.DataFrame({'y': [15]})).mark_rule(color=paleta.ROJO, strokeDash=[5, 4]).encode(y='y:Q')
    objetivo = alt.Chart(pd.DataFrame({'y': [12]})).mark_rule(color=paleta.AMBAR, strokeDash=[2, 4]).encode(y='y:Q')
    return _tema(barras + limite + objetivo)


def _tema(chart):
    return chart.properties(height=200).configure(background='transparent').configure_axis(
        labelColor=estilo.TENUE, titleColor=estilo.TENUE, gridColor='#1b2640', domainColor=estilo.BORDE,
        tickColor=estilo.BORDE).configure_view(strokeWidth=0).configure_legend(labelColor=estilo.TEXTO)


ensayo = ss.modo == 'ensayo'
vm = estado_vm()
datos = estado_entorno(ensayo)
reg = datos['registro']

# ---------------------------------------------------------------- encabezado y modo
st.markdown(estilo.css(ensayo), unsafe_allow_html=True)
st.markdown(estilo.encabezado(ensayo, vm, gcp.G.get('costo_hora_usd', 0.34)), unsafe_allow_html=True)
if not ensayo:
    st.markdown(estilo.aviso_produccion(), unsafe_allow_html=True)

c_modo, c_vm = st.columns([3, 2], gap='large')
with c_modo:
    eleccion = st.radio('Modo', ['Ensayo', 'Producción'], index=0 if ensayo else 1, horizontal=True,
                        help='Ensayo usa el prefijo ensayo/ en los buckets y nunca toca producción.')
    if eleccion == 'Ensayo' and not ensayo:
        ss.modo = 'ensayo'
        limpiar_proceso()
        st.rerun()
    if eleccion == 'Producción' and ensayo:
        with st.container(border=True):
            st.warning('**Producción** usa el estado real: cada archivo se procesa una sola vez y queda registrado.')
            confirmacion = st.text_input('Para pasar a producción, escribí PRODUCCION')
            if st.button('Confirmar: pasar a producción', type='primary',
                         disabled=confirmacion.strip() != 'PRODUCCION') and confirmacion.strip() == 'PRODUCCION':
                ss.modo = 'produccion'
                limpiar_proceso()
                st.rerun()
with c_vm:
    b1, b2, b3 = st.columns(3)
    if b1.button('Prender', disabled=vm == 'RUNNING', width='stretch'):
        with st.spinner('Prendiendo la VM...'):
            con_log(gcp.encender)
        refrescar()
        st.rerun()
    if b2.button('Apagar', disabled=vm == 'TERMINATED' or CANDADO.locked(), width='stretch') and not CANDADO.locked():
        with st.spinner('Apagando la VM...'):
            con_log(gcp.apagar)
        refrescar()
        st.rerun()
    if b3.button('Actualizar estado', width='stretch'):
        refrescar()
        st.rerun()
    if vm == 'RUNNING':
        st.caption('La VM está prendida: apagala al terminar.')

# ---------------------------------------------------------------- KPIs
st.markdown(estilo.kpis(kpis(datos, OFICIAL), OFICIAL), unsafe_allow_html=True)

izq, der = st.columns([3, 2], gap='large')

# ---------------------------------------------------------------- procesar
with izq:
    st.markdown(estilo.seccion('Procesar un mes'), unsafe_allow_html=True)
    if reg is None:
        st.warning('No hay registro en este entorno.' + (' Usá "Reiniciar ensayo" (a la derecha).' if ensayo else ''))
    else:
        st.caption(f'Último mes procesado: {reg.get("ultimo_mes")} · el pipeline espera el mes siguiente.')
    archivo = None
    if NUBE:
        # Cloud Run limita los pedidos a 32 MB: el navegador sube directo al bucket con una URL firmada
        firma = ss.firma or {}
        valor = _subida_directa(url=firma.get('url'), nonce=firma.get('nonce'), error=firma.get('error'),
                                acento=estilo.acento(ensayo), key=f'subida_{ss.subida_n}', default=None)
        if valor and valor.get('estado') == 'pedir' and firma.get('nonce') != valor.get('nonce'):
            ss.subida = None
            try:
                ss.firma = {**gcp.firmar_subida(valor['nombre']), 'nonce': valor['nonce']}
            except SystemExit as e:
                ss.firma = {'nonce': valor['nonce'], 'error': str(e)}
            st.rerun()
        if valor and valor.get('estado') == 'subido' and firma.get('nonce') == valor.get('nonce') and not ss.subida:
            ss.subida = {'objeto': firma['objeto'], 'nombre': firma['nombre']}
        listo = ss.subida is not None
    else:
        archivo = st.file_uploader('Arrastrá el .csv del mes (nombre <yyyymm>.csv)', type=['csv'])
        listo = archivo is not None
    ocupado = CANDADO.locked()
    if ocupado:
        st.info('Hay un mes procesándose desde otra pestaña o por otra persona: esperá a que termine.')
    etiqueta = 'Procesar en ENSAYO' if ensayo else 'Procesar en PRODUCCIÓN'
    boton = st.button(etiqueta, type='primary', disabled=not listo or ocupado, width='stretch') and listo and not ocupado
    caja_pasos, caja_reloj = st.empty(), st.empty()
    res = ss.resultado
    terminado = res is not None
    estado_final = (res['r'].estado if res and 'r' in res else 'error' if res else None)
    caja_pasos.markdown(estilo.stepper(estilo.estado_pasos(ss.etapas or {}, estado_final, terminado)),
                        unsafe_allow_html=True)
    caja_reloj.markdown(estilo.cronometro(ss.segundos), unsafe_allow_html=True)

    if boton:
        eventos: queue.Queue = queue.Queue()
        resultado: dict = {}
        if NUBE:
            subida = ss.subida
            ss.subida, ss.firma, ss.subida_n = None, None, ss.subida_n + 1    # la subida se usa una sola vez
        else:
            ruta = guardar_subida(archivo.name, archivo.getvalue())

        def trabajo():
            if not CANDADO.acquire(blocking=False):
                resultado['error'] = 'Ya hay un mes procesándose: esperá a que termine.'
                return
            try:
                r = traer_subida(subida['objeto'], subida['nombre']) if NUBE else ruta
                resultado['r'] = procesar(r, ensayo, lambda t, v: eventos.put((t, v)),
                                          confirmado_produccion=not ensayo)
            except BaseException as e:  # noqa: BLE001 (se muestra en pantalla)
                resultado['error'] = f'{type(e).__name__}: {e}'
            finally:
                CANDADO.release()

        hilo = threading.Thread(target=trabajo, daemon=True)
        hilo.start()
        estados = {k: 'pendiente' for k in ETAPAS}
        remotas = ['bajando', 'procesando', 'subiendo']
        inicio, segundos = None, None
        with st.expander('Salida en vivo', expanded=False):
            caja_log = st.empty()
        while hilo.is_alive() or not eventos.empty():
            while not eventos.empty():
                tipo, valor = eventos.get()
                if tipo == 'etapa':
                    estados[valor[0]] = valor[1]
                    if valor[0] == 'salida':
                        estados.update({k: 'ok' for k in remotas})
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
            if inicio and estados.get('salida') == 'pendiente':
                segundos = time.time() - inicio          # el reloj corre hasta que termina la corrida
            caja_pasos.markdown(estilo.stepper(estilo.estado_pasos(estados)), unsafe_allow_html=True)
            caja_reloj.markdown(estilo.cronometro(segundos), unsafe_allow_html=True)
            caja_log.code('\n'.join(ss.log[-40:]) or ' ')
            time.sleep(0.5)
        ss.resultado, ss.etapas = resultado, estados
        ss.segundos = resultado['r'].segundos if 'r' in resultado else segundos
        refrescar()
        st.rerun()

    # ------------------------------------------------------------ resultado
    if res:
        st.markdown(estilo.seccion('Resultado'), unsafe_allow_html=True)
        if 'error' in res:
            st.error(f'La corrida no terminó: {res["error"]}. Mirá la salida de gcloud abajo.')
        else:
            r = res['r']
            st.markdown(estilo.tarjeta_resultado(r, 'Este proceso', OFICIAL), unsafe_allow_html=True)
            d1, d2 = st.columns(2)
            if r.salida_local and Path(r.salida_local).exists():
                d1.download_button(f'⬇  Descargar churn_{r.mes}.csv', Path(r.salida_local).read_bytes(),
                                   file_name=f'churn_{r.mes}.csv', mime='text/csv', type='primary', width='stretch')
            d2.link_button('↗  Abrir el reporte', gcp.url_reporte(ensayo), width='stretch')
    elif datos['resumen']:
        z = datos['resumen']
        ultimo = SimpleNamespace(
            archivo=z.get('archivo', ''), estado=(reg or {}).get('procesados', {}).get(str(z.get('mes')), {}).get(
                'estado', z.get('estado')), motivo=z.get('motivo', ''), mes=z.get('mes'), estrategia=z.get('estrategia'),
            enviados=z.get('enviados'), clientes=z.get('clientes'), ensayo=ensayo,
            segundos=z.get('tiempos', {}).get('total_segundos'),
            alertas=[a for a in z.get('alertas', []) if a.get('nivel') != 'info'])
        st.markdown(estilo.seccion('Último mes procesado'), unsafe_allow_html=True)
        st.markdown(estilo.tarjeta_resultado(ultimo, 'Del estado del entorno', OFICIAL), unsafe_allow_html=True)
        st.link_button('↗  Abrir el reporte', gcp.url_reporte(ensayo), width='stretch')

# ---------------------------------------------------------------- historia
with der:
    st.markdown(estilo.seccion('Meses procesados'), unsafe_allow_html=True)
    st.markdown(estilo.linea_de_tiempo(linea_de_tiempo(reg)), unsafe_allow_html=True)
    rechazos = (reg or {}).get('rechazos', {})
    if rechazos:
        st.caption('Archivos rechazados: ' + ', '.join(rechazos))
    med, series = datos['medicion'], datos['series']
    st.markdown(estilo.seccion('Ganancia acumulada por estrategia'), unsafe_allow_html=True)
    if med is not None and len(med):
        st.altair_chart(grafico_ganancia(med), width='stretch', theme=None)
        st.caption('Ganancia real con el corte del catálogo. Llega con dos meses de atraso.')
    else:
        st.markdown('<div class="cp-vacio">Todavía no hay meses con ganancia medida.</div>', unsafe_allow_html=True)
    st.markdown(estilo.seccion('Tiempo por mes'), unsafe_allow_html=True)
    if series is not None and len(series) and 'minutos' in series:
        st.altair_chart(grafico_tiempos(series), width='stretch', theme=None)
        st.caption('Línea roja: límite de 15 min. Línea ámbar: objetivo de 12 min.')
    else:
        st.markdown('<div class="cp-vacio">Todavía no hay tiempos registrados.</div>', unsafe_allow_html=True)
    if ensayo:
        with st.expander('Reiniciar ensayo (deja el ensayo igual al estado de producción actual)'):
            perdidos = gcp.meses_solo_en_ensayo(reg, registro_produccion())
            if perdidos:
                st.warning('Se pierden los meses procesados en el ensayo: '
                           + ', '.join(f'{m} ({e})' for m, e in perdidos) + '.')
            else:
                st.caption('El ensayo está igual que producción: no se pierde ningún mes procesado.')
            # confirmación de un solo uso: se borra después de cada reinicio y al cambiar de modo
            confirmacion = st.text_input('Para reiniciar, escribí REINICIAR', key=CLAVE_REINICIO)
            puede = confirmacion.strip() == 'REINICIAR' and not CANDADO.locked()
            # se verifica también acá: un botón deshabilitado no tiene que poder dispararse
            if st.button('Reiniciar ensayo', disabled=not puede, width='stretch') and puede:
                with st.spinner('Copiando el estado de producción a ensayo/ (solo se lee producción)...'):
                    con_log(gcp.reiniciar_ensayo, None, 'app en Cloud Run' if NUBE else 'app local')
                limpiar_proceso()
                refrescar()
                st.rerun()
    st.link_button('↗  Reporte completo de este entorno', gcp.url_reporte(ensayo), width='stretch')

# ---------------------------------------------------------------- detalle
filas = meses_del_registro(reg)
with st.expander('Tabla completa del registro ' + ('(ensayo)' if ensayo else '(producción)'), expanded=False):
    if filas:
        st.dataframe(pd.DataFrame(filas), hide_index=True, width='stretch')
    else:
        st.write('Ninguno.')
with st.expander('Salida cruda de gcloud', expanded=False):
    st.code('\n'.join(ss.log[-500:]) or 'Sin salida todavía.')
