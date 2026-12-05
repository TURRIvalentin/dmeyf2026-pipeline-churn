"""Reporte de seguimiento acumulativo: reporte/reporte.html (autocontenido) y los datos en CSV.

Se regenera entero en cada corrida a partir del estado de producción, así nunca queda desfasado.
Arriba, lo que hace falta para decidir en dos minutos si hay que revisar o reentrenar; abajo, el
detalle por mes.
"""
import html
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import archivos, paleta
from .medicion import curvas as calcular_curvas
from .meses import sumar as sumar_meses

COLOR = paleta.SEMAFORO
SERIE = paleta.SERIES
COLOR_ESTADO = {'ok': 'verde', 'alerta': 'amarillo', 'rechazado': 'gris'}   # el resto (roto, error) en rojo


def _e(x) -> str:
    return html.escape('' if x is None else str(x))


def _millones(x) -> str:
    return '' if x is None or pd.isna(x) else f'${x / 1e6:,.1f}M'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _pct(x, d=1) -> str:
    return '' if x is None or pd.isna(x) else f'{100 * x:.{d}f}%'.replace('.', ',')


def _num(x, d=3) -> str:
    return '' if x is None or pd.isna(x) else f'{x:.{d}f}'.replace('.', ',')


def _miles(x) -> str:
    return '' if x is None or pd.isna(x) else f'{int(x):,}'.replace(',', '.')


def _badge(color: str, texto: str) -> str:
    return f'<span class="b" style="background:{COLOR[color]}">{_e(texto)}</span>'


def _tabla(filas: list[dict], columnas: list[str] | None = None) -> str:
    if not filas:
        return '<p class="n">Sin datos todavía.</p>'
    columnas = columnas or list(filas[0])
    cab = ''.join(f'<th>{_e(c)}</th>' for c in columnas)
    cuerpo = ''.join('<tr>' + ''.join(f'<td>{f.get(c, "")}</td>' for c in columnas) + '</tr>' for f in filas)
    return f'<table><thead><tr>{cab}</tr></thead><tbody>{cuerpo}</tbody></table>'


def _svg(titulo: str, etiquetas: list, series: dict[str, list], unidad: str = '', referencia: float | None = None,
         formato=lambda v: f'{v:,.1f}') -> str:
    """Gráfico de líneas simple. `series`: nombre -> valores (None = sin dato)."""
    valores = [v for s in series.values() for v in s if v is not None and np.isfinite(v)]
    if referencia is not None:
        valores.append(referencia)
    if not valores or not etiquetas:
        return ''
    ancho, alto, izq, der, arr, aba = 640, 220, 60, 120, 28, 30
    lo, hi = min(valores), max(valores)
    if hi == lo:
        hi, lo = hi + 1, lo - 1
    lo, hi = lo - 0.08 * (hi - lo), hi + 0.08 * (hi - lo)
    px = lambda i: izq + (ancho - izq - der) * (i / max(len(etiquetas) - 1, 1))  # noqa: E731
    py = lambda v: arr + (alto - arr - aba) * (1 - (v - lo) / (hi - lo))  # noqa: E731
    out = [f'<svg viewBox="0 0 {ancho} {alto}" role="img" aria-label="{_e(titulo)}">',
           f'<text x="{izq}" y="16" class="t">{_e(titulo)}</text>']
    for v in np.linspace(lo, hi, 4):
        out.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{py(v):.1f}" y2="{py(v):.1f}" class="g"/>'
                   f'<text x="{izq - 6}" y="{py(v) + 4:.1f}" class="y">{_e(formato(v))}</text>')
    for i, e in enumerate(etiquetas):
        out.append(f'<text x="{px(i):.1f}" y="{alto - 10}" class="x">{_e(e)}</text>')
    if referencia is not None:
        out.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{py(referencia):.1f}" y2="{py(referencia):.1f}" '
                   f'class="r"/><text x="{ancho - der + 6}" y="{py(referencia) + 4:.1f}" class="l">límite</text>')
    for k, (nombre, s) in enumerate(series.items()):
        c = SERIE[k % len(SERIE)]
        pts = [(px(i), py(v)) for i, v in enumerate(s) if v is not None and np.isfinite(v)]
        if len(pts) > 1:
            out.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" points="'
                       + ' '.join(f'{x:.1f},{y:.1f}' for x, y in pts) + '"/>')
        out += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{c}"/>' for x, y in pts]
        if pts:
            out.append(f'<text x="{ancho - der + 6}" y="{pts[-1][1] + 4:.1f}" class="l" fill="{c}">'
                       f'{_e(nombre)}</text>')
    out.append('</svg>')
    return ''.join(out)


X_MAX_CURVAS = 0.06   # el gráfico llega al 6% de los clientes (los máximos están muy por debajo); curvas.csv tiene todo


def _svg_curvas(titulo: str, curvas: dict[str, tuple[np.ndarray, np.ndarray]], corte: float) -> str:
    """Ganancia (millones) contra fracción de clientes enviados. Una línea por estrategia, una vertical
    en el corte del catálogo y un punto en el máximo de cada curva."""
    curvas = {k: (np.asarray(x, float), np.asarray(y, float) / 1e6) for k, (x, y) in curvas.items() if len(x)}
    curvas = {k: (x[x <= X_MAX_CURVAS + 1e-9], y[x <= X_MAX_CURVAS + 1e-9]) for k, (x, y) in curvas.items()}
    curvas = {k: v for k, v in curvas.items() if len(v[0])}
    if not curvas:
        return ''
    ancho, alto, izq, der, arr, aba = 660, 240, 60, 175, 28, 34
    xs = np.concatenate([x for x, _ in curvas.values()])
    ys = np.concatenate([y for _, y in curvas.values()])
    x_lo, x_hi = 0.0, float(xs.max())
    lo, hi = float(ys.min()), float(ys.max())
    lo, hi = lo - 0.05 * (hi - lo or 1), hi + 0.08 * (hi - lo or 1)
    px = lambda v: izq + (ancho - izq - der) * (v - x_lo) / (x_hi - x_lo)  # noqa: E731
    py = lambda v: arr + (alto - arr - aba) * (1 - (v - lo) / (hi - lo))  # noqa: E731
    out = [f'<svg viewBox="0 0 {ancho} {alto}" role="img" aria-label="{_e(titulo)}">',
           f'<text x="{izq}" y="16" class="t">{_e(titulo)}</text>']
    for v in np.linspace(lo, hi, 4):
        out.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{py(v):.1f}" y2="{py(v):.1f}" class="g"/>'
                   f'<text x="{izq - 6}" y="{py(v) + 4:.1f}" class="y">{_e(f"{v:,.0f}")}</text>')
    for v in np.arange(0, x_hi + 1e-9, 0.01):
        out.append(f'<text x="{px(v):.1f}" y="{alto - 18}" class="x">{100 * v:.0f}%</text>')
    out.append(f'<text x="{(izq + ancho - der) / 2:.0f}" y="{alto - 4}" class="x">clientes enviados</text>')
    out.append(f'<line x1="{px(corte):.1f}" x2="{px(corte):.1f}" y1="{arr}" y2="{alto - aba}" class="r"/>'
               f'<text x="{px(corte) + 4:.1f}" y="{arr + 10}" class="l">corte {_pct(corte, 2)}</text>')
    for k, (nombre, (x, y)) in enumerate(curvas.items()):
        c = SERIE[k % len(SERIE)]
        out.append(f'<polyline fill="none" stroke="{c}" stroke-width="1.8" points="'
                   + ' '.join(f'{px(a):.1f},{py(b):.1f}' for a, b in zip(x, y)) + '"/>')
        i = int(np.argmax(y))
        out.append(f'<circle cx="{px(x[i]):.1f}" cy="{py(y[i]):.1f}" r="4" fill="{c}" stroke="#fff"/>')
        out.append(f'<text x="{ancho - der + 8}" y="{arr + 14 + 16 * k}" class="l" fill="{c}">{_e(nombre)}: máx '
                   f'{y[i]:,.0f}M en {_pct(x[i], 2)}</text>')
    out.append('</svg>')
    return ''.join(out)


def _curvas(rutas, meses: dict, cfg: dict) -> pd.DataFrame:
    """Curvas de los meses ya medidos, desde los scores guardados y el target: no reprocesa nada."""
    partes = []
    for m in sorted(meses):
        carpeta = rutas.produccion / 'meses' / str(m)
        if not meses[m].get('medicion') or not (carpeta / 'scores.parquet').exists():
            continue
        scores = pd.read_parquet(carpeta / 'scores.parquet')
        t = pd.read_parquet(rutas.target / f'{m}.parquet')
        clase = t.set_index('numero_de_cliente').clase_ternaria.reindex(scores.numero_de_cliente).to_numpy()
        partes.append(calcular_curvas(scores, clase, cfg).assign(mes=m))
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(
        columns=['estrategia', 'fraccion', 'ganancia', 'mes'])


def corte_en_sombra(medicion: list[dict], curvas: pd.DataFrame, oficial: str, corte) -> list[dict]:
    """Cuánto hubiera ganado la oficial con el corte recalibrado, sin cambiar a quién se le envió.

    Para cada mes medido m, se toma la proporción de clientes que mejor anduvo para la oficial en el
    último mes ya medido al puntuar m: el de m-2 o uno anterior (el target de m-1 todavía no estaba
    completo). Solo usa información que existía en ese momento, así que es una prueba honesta de la
    regla "recalibrar el corte cada mes", que hoy no se aplica: el corte sigue siendo el de 2019."""
    mejores = {r['mes']: r['mejor_corte'] for r in medicion if r['estrategia'] == oficial}
    reales = {r['mes']: r['ganancia'] for r in medicion if r['estrategia'] == oficial}
    filas = []
    for m in sorted(mejores):
        conocidos = [k for k in mejores if k <= sumar_meses(m, -2)]
        c = curvas[(curvas.mes == m) & (curvas.estrategia == oficial)]
        if not conocidos or c.empty:
            continue
        de = max(conocidos)
        f = float(mejores[de])
        g = int(c.ganancia.to_numpy()[np.abs(c.fraccion.to_numpy() - f).argmin()])
        filas.append({'mes': m, 'corte_catalogo': corte, 'ganancia_catalogo': int(reales[m]), 'recalibrado_con': de,
                      'corte_recalibrado': f, 'ganancia_recalibrada': g, 'diferencia': g - int(reales[m])})
    return filas


def _curvas_2019(rutas) -> pd.DataFrame | None:
    """Curvas del paso 03 (validación 201908, media de semillas; test 201910 por estrategia), si están."""
    ruta = rutas.resultados / 'curvas.csv'
    return pd.read_csv(ruta) if ruta.exists() else None


def _seccion_curvas(curvas: pd.DataFrame, ref2019: pd.DataFrame | None, corte: float, ultimo_mes, cfg) -> list[str]:
    partes = ['<h2>Curvas de ganancia (informativas)</h2>',
              f'<p class="s">Las decisiones se tomaron con 2019: el corte del catálogo ({_pct(corte, 2)} de los '
              'clientes) se eligió en la validación de 201908 y no cambia aunque estas curvas muestren otro óptimo.</p>',
              '<p class="n">Ganancia al enviar a cada fracción de clientes, ordenados por la probabilidad de cada '
              'estrategia. La línea roja es el corte del catálogo y el punto, el máximo de cada curva. Los gráficos '
              f'llegan al {100 * X_MAX_CURVAS:.0f}% de los clientes; la curva completa está en curvas.csv. '
              f'La curva de un mes llega con su target, dos meses después: con el último mes procesado '
              f'({_e(ultimo_mes)}), la última curva posible es la de t−2.</p>']
    nombres = cfg['produccion']['estrategias']
    if curvas.empty:
        partes.append('<p class="n">Todavía no hay meses con el target completo.</p>')
    else:
        meses_c = sorted(curvas.mes.unique())
        completas = [n for n in nombres if curvas.loc[curvas.estrategia == n, 'mes'].nunique() == len(meses_c)]
        acum = curvas[curvas.estrategia.isin(completas)].groupby(['estrategia', 'fraccion'], as_index=False).ganancia.sum()
        partes.append(_svg_curvas(f'Acumulada {meses_c[0]}–{meses_c[-1]} ({len(meses_c)} meses, millones de $)',
                                  {n: (g.fraccion, g.ganancia) for n in completas
                                   for g in [acum[acum.estrategia == n]]}, corte))
        faltan = [n for n in nombres if n not in completas and n in set(curvas.estrategia)]
        if faltan:
            partes.append(f'<p class="n">Fuera de la acumulada por no tener todos los meses: {_e(", ".join(faltan))}.</p>')
        partes.append(f'<p class="n">Última curva disponible: {meses_c[-1]}.</p>')
        for m in reversed(meses_c):
            c = curvas[curvas.mes == m]
            partes.append(_svg_curvas(f'{m} (millones de $)', {n: (g.fraccion, g.ganancia) for n in nombres
                                                              for g in [c[c.estrategia == n]] if len(g)}, corte))
    if ref2019 is not None:
        series = {f'test {n}': (ref2019.fraccion, ref2019[f'test_{n}']) for n in nombres if f'test_{n}' in ref2019}
        series['validación'] = (ref2019.fraccion, ref2019.validacion_media)
        partes.append('<h3>Referencia 2019</h3>' + _svg_curvas('2019: validación 201908 y test 201910 (millones de $)',
                                                               series, corte))
        partes.append('<p class="n">Validación 201908: promedio de las curvas de las 5 semillas, con la que se eligió '
                      'el corte. Test 201910: análogos de cada estrategia dentro de 2019 (paso 03).</p>')
    return partes


def ultimo_mes_procesado(registro: dict, meses_con_resumen: list[int]):
    """El reporte se genera ANTES de que el mes quede marcado en el registro (el registro se actualiza
    cuando la salida y el reporte ya están escritos): el mes en curso ya tiene su resumen."""
    candidatos = [m for m in [registro.get('ultimo_mes'), *meses_con_resumen] if m]
    return max(int(m) for m in candidatos) if candidatos else '—'


def _rango(meses: list) -> str:
    if not meses:
        return '—'
    return f'{meses[0]}–{meses[-1]} ({len(meses)} meses)' if len(meses) > 1 else str(meses[0])


def _tabla_estrategias(ultimo: dict, cat: dict, cfg: dict) -> str:
    """Cómo corrió cada estrategia, en lenguaje de negocio, con todas (también E1, las que fallaron y las que
    no correspondían ese mes)."""
    info, probs, usada = ultimo.get('info_estrategias', {}), ultimo.get('probabilidades', {}), ultimo.get('estrategia')
    fallas = {a['detalle'].split(':', 1)[0]: a['detalle'].split(':', 1)[1].strip()
              for a in ultimo.get('alertas', []) if a.get('codigo') == 'estrategia_fallida' and ':' in a['detalle']}
    meses_cat, semillas_cat = cat.get('meses_entrenamiento', []), len(cat.get('semillas', []))
    filas = []
    for n in cfg['produccion']['estrategias']:
        i = info.get(n, {})
        fila = {'Estrategia': _e(n), 'Rol': '', 'Modelo': '', 'Meses de entrenamiento': '', 'Semillas': '',
                'Filas de entrenamiento': '', 'Detalle': ''}
        if n == 'E1':
            fila.update({'Modelo': f'catálogo {_e(cat.get("version", "—"))} (entrenado con 2019), sin cambios',
                         'Meses de entrenamiento': _rango(meses_cat), 'Semillas': semillas_cat,
                         'Filas de entrenamiento': _miles(cat.get('filas'))})
        elif n == 'E2':
            origen = str(i.get('origen', ''))
            modelo = {'entrenado': 'reentrenado este mes', 'reutilizado': 'reentrenado este mes (mes reprocesado)',
                      'cortado': 'reentreno cortado por tiempo'}.get(origen, origen.replace('modelo de', 'modelo reentrenado en'))
            detalle = (f'reentreno en {i["segundos"] / 60:.1f} min' if i.get('segundos') else '') or i.get('motivo', '') \
                or i.get('detalle', '')
            fila.update({'Modelo': _e(modelo or '—'), 'Meses de entrenamiento': _rango(i.get('meses', [])),
                         'Semillas': len(i.get('semillas', [])) or '', 'Filas de entrenamiento': _miles(i.get('filas')),
                         'Detalle': _e(detalle)})
        elif n == 'E3':
            fila.update({'Modelo': 'el de E1, con los montos del mes deflactados',
                         'Meses de entrenamiento': _rango(meses_cat), 'Semillas': semillas_cat,
                         'Detalle': (f'índice de precios {_num(i["factor"])} (montos divididos por ese valor; '
                                     f'{i.get("variables")} variables en pesos)') if i.get('factor') else ''})
        elif n == 'E4':
            fila.update({'Modelo': 'promedio de ' + _e(' + '.join(i.get('promedia', [])) or '—'),
                         'Detalle': 'respaldo para meses rotos si E5 no corre'})
        elif n == 'E5':
            sin = i.get('sin', [])
            modelo = {'entrenado': 'reentrenado este mes sin las variables rotas',
                      'reutilizado': 'reentrenado sin las variables rotas (mes reprocesado)',
                      'cortado': 'reentreno cortado por tiempo'}.get(str(i.get('origen', '')), 'solo en meses rotos')
            fila.update({'Modelo': _e(modelo), 'Meses de entrenamiento': _rango(i.get('meses', [])),
                         'Semillas': len(i.get('semillas', [])) or '', 'Filas de entrenamiento': _miles(i.get('filas')),
                         'Detalle': _e(f'sin {len(sin)} variables rotas: {", ".join(sin[:6])}'
                                       + (' ...' if len(sin) > 6 else '')) if sin else ''})
        if n not in probs and i.get('origen') == 'no aplica':
            fila['Rol'] = _badge('gris', 'no aplica')
            fila['Detalle'] = _e(i.get('motivo', ''))
        elif n not in probs:
            fila['Rol'] = _badge('rojo', 'falló')
            fila['Detalle'] = _e(fallas.get(n, 'no corrió'))
        else:
            fila['Rol'] = _badge('verde', 'usada') if n == usada else 'alternativa'
        filas.append(fila)
    return _tabla(filas)


def _leer(rutas) -> dict:
    meses = {}
    for carpeta in sorted((rutas.produccion / 'meses').glob('[0-9]' * 6)):
        r = archivos.leer_json(carpeta / 'resumen.json')
        if r is None:
            continue
        r['medicion'] = archivos.leer_json(carpeta / 'medicion.json')
        r['drift_tabla'] = pd.read_csv(carpeta / 'drift.csv') if (carpeta / 'drift.csv').exists() else None
        meses[int(carpeta.name)] = r
    alertas = []
    if rutas.alertas.exists():
        alertas = [json.loads(x) for x in rutas.alertas.read_text(encoding='utf-8').splitlines() if x.strip()]
    catalogos = sorted(p for p in rutas.catalogo.glob('v[0-9][0-9][0-9]') if (p / 'catalogo.json').exists()) \
        if rutas.catalogo.exists() else []
    return {'meses': meses, 'alertas': alertas, 'registro': archivos.leer_json(rutas.registro, {}),
            'catalogo': archivos.leer_json(catalogos[-1] / 'catalogo.json') if catalogos else None}


def _decision(d: dict, cfg: dict) -> tuple[list[dict], str]:
    """Semáforos con criterios explícitos para decidir si revisar o reentrenar."""
    meses = d['meses']
    if not meses:
        return [], 'Todavía no se procesó ningún mes.'
    ultimo = meses[max(meses)]
    filas = []

    def fila(criterio, color, valor, regla):
        filas.append({'Indicador': _e(criterio), 'Estado': _badge(color, valor), 'Regla': _e(regla)})

    t = ultimo.get('tiempos', {}).get('total_segundos')
    lim = cfg['produccion']['limite_minutos']
    if t is not None:
        fila('Tiempo del último mes', 'verde' if t < 0.8 * lim * 60 else 'amarillo' if t < lim * 60 else 'rojo',
             f'{t / 60:.1f} min', f'verde < {0.8 * lim:.0f} min; rojo ≥ {lim} min')
    est = ultimo.get('estado')
    fila('Estado del último mes', {'ok': 'verde', 'alerta': 'amarillo'}.get(est, 'rojo'), est,
         'rojo si el mes está roto o hubo un error')
    rojas = ultimo.get('drift', {}).get('rojo_top20', [])
    fila('Drift en las 20 variables más importantes', 'verde' if not rojas else 'amarillo' if len(rojas) < 3 else 'rojo',
         f'{len(rojas)} en rojo', f'PSI > {cfg["drift"]["rojo"]}: verde 0, rojo 3 o más')
    psi = ultimo.get('psi_scores_E1')
    if psi is not None:
        fila('Distribución de scores del modelo de 2019 (E1)', 'verde' if psi < 0.1 else 'amarillo' if psi < 0.25
             else 'rojo', f'PSI {psi:.3f}', 'contra 201912: verde < 0,1; rojo ≥ 0,25')
    medidos = [m for m in sorted(meses) if meses[m].get('medicion')]
    cat = d['catalogo'] or {}
    auc_ref = cat.get('evaluacion', {}).get('test_auc_ensamble')
    if medidos and auc_ref:
        med = meses[medidos[-1]]['medicion']
        oficial = cfg['produccion']['oficial']
        auc = next((f['auc'] for f in med['filas'] if f['estrategia'] == oficial), None)
        if auc is not None:
            caida = auc_ref - auc
            fila(f'AUC real de {oficial} ({medidos[-1]})', 'verde' if caida < 0.01 else 'amarillo' if caida < 0.02
                 else 'rojo', f'{auc:.4f}', f'contra {auc_ref:.4f} del test 2019: rojo si cae 0,02 o más')
        perdidas = 0
        for m in medidos[-2:]:
            g = {f['estrategia']: f['ganancia'] for f in meses[m]['medicion']['filas']}
            if oficial in g and max(g.values()) > g[oficial]:
                perdidas += 1
        fila(f'{oficial} contra la mejor alternativa (últimos meses medidos)',
             ['verde', 'amarillo', 'rojo'][perdidas], f'pierde en {perdidas} de {len(medidos[-2:])}',
             'rojo si pierde en los dos últimos meses medidos')
    else:
        fila('Ganancia real', 'gris', 'todavía no', 'se mide dos meses después de procesar cada mes')
    n_rojos = sum('rojo' in f['Estado'] and COLOR['rojo'] in f['Estado'] for f in filas)
    sugerencia = ('Revisar el catálogo y evaluar reentrenarlo: hay 2 o más indicadores en rojo.' if n_rojos >= 2 else
                  'Mirar los indicadores en rojo antes del próximo mes.' if n_rojos == 1 else
                  'Seguir con el catálogo actual.')
    return filas, sugerencia


def generar(rutas, cfg: dict) -> Path:
    d = _leer(rutas)
    meses = d['meses']
    lista = sorted(meses)
    etiquetas = [str(m) for m in lista]
    nombres_est = cfg['produccion']['estrategias']

    # ---- series del mismo día
    serie = []
    for m in lista:
        r = meses[m]
        co = r.get('coincidencia_con_usada', {})
        serie.append({
            'mes': m, 'estado': r.get('estado'), 'estrategia': r.get('estrategia'), 'clientes': r.get('clientes'),
            'clientes_nuevos': r.get('clientes_nuevos'), 'enviados': r.get('enviados'), 'corte': r.get('corte'),
            'prob_media_usada': r.get('probabilidades', {}).get(r.get('estrategia'), {}).get('media'),
            'psi_scores_E1': r.get('psi_scores_E1'), 'variables_rotas': len(r.get('variables_rotas', [])),
            'drift_rojo': r.get('drift', {}).get('rojo'), 'drift_rojo_top20': len(r.get('drift', {}).get('rojo_top20', [])),
            **{f'coincidencia_{n}': co.get(n) for n in nombres_est},
            'estabilidad': r.get('estabilidad'), 'factor_E3': r.get('info_estrategias', {}).get('E3', {}).get('factor'),
            'minutos': (r.get('tiempos', {}).get('total_segundos') or np.nan) / 60,
            'alertas': sum(a['nivel'] != 'info' for a in r.get('alertas', [])),
        })
    medicion = [{'mes': m, 'usada': meses[m]['medicion']['usada'], **f}
                for m in lista if meses[m].get('medicion') for f in meses[m]['medicion']['filas']]
    rutas.reporte.mkdir(parents=True, exist_ok=True)
    archivos.guardar_csv(pd.DataFrame(serie), rutas.reporte / 'series.csv')
    archivos.guardar_csv(pd.DataFrame(medicion), rutas.reporte / 'medicion.csv')
    archivos.guardar_csv(pd.DataFrame(d['alertas']), rutas.reporte / 'alertas.csv')
    curvas, ref2019 = _curvas(rutas, meses, cfg), _curvas_2019(rutas)
    csv_curvas = [curvas.assign(origen='produccion')[['origen', 'mes', 'estrategia', 'fraccion', 'ganancia']]]
    if ref2019 is not None:
        largo = ref2019.melt(id_vars='fraccion', var_name='serie', value_name='ganancia')
        csv_curvas.append(pd.DataFrame({'origen': '2019', 'mes': largo.serie.map(
            lambda s: 201908 if s == 'validacion_media' else 201910), 'estrategia': largo.serie.str.replace(
            'test_', '').str.replace('validacion_media', 'validación (media de semillas)'),
            'fraccion': largo.fraccion, 'ganancia': largo.ganancia}))
    archivos.guardar_csv(pd.concat(csv_curvas, ignore_index=True), rutas.reporte / 'curvas.csv')
    oficial = cfg['produccion']['oficial']
    sombra = corte_en_sombra(medicion, curvas, oficial, (d['catalogo'] or {}).get('corte'))
    archivos.guardar_csv(pd.DataFrame(sombra, columns=['mes', 'corte_catalogo', 'ganancia_catalogo', 'recalibrado_con',
                                                       'corte_recalibrado', 'ganancia_recalibrada', 'diferencia']),
                         rutas.reporte / 'corte_en_sombra.csv')

    partes = []
    cat = d['catalogo'] or {}
    reg = d['registro']
    ultimo_mes = ultimo_mes_procesado(reg, lista)
    generado = pd.Timestamp.now('UTC').strftime('%Y-%m-%d %H:%M')
    respaldo = cfg['produccion']['respaldo']
    respaldo = ' y después '.join([respaldo] if isinstance(respaldo, str) else respaldo)
    partes.append(f'<h1>Seguimiento del pipeline de churn</h1><p class="n">Catálogo {_e(cat.get("version", "—"))} · '
                  f'estrategia oficial {_e(cfg["produccion"]["oficial"])} · respaldo {_e(respaldo)} · '
                  f'último mes procesado {_e(ultimo_mes)} · generado {generado} UTC</p>')

    filas, sugerencia = _decision(d, cfg)
    partes.append(f'<h2>Para decidir en dos minutos</h2><p class="s">{_e(sugerencia)}</p>' + _tabla(filas))

    # ---- ganancia real
    partes.append('<h2>Ganancia real (llega con dos meses de atraso)</h2>')
    if medicion:
        med = pd.DataFrame(medicion)

        def valor(m, n, columna, escala=1.0):
            s = med.loc[(med.mes == m) & (med.estrategia == n), columna]
            return None if s.empty else float(s.iloc[0]) * escala

        series_g = {n: [valor(m, n, 'ganancia', 1e-6) for m in lista] for n in nombres_est}
        partes.append(_svg('Ganancia con el corte del catálogo (millones de $)', etiquetas, series_g))
        series_a = {n: [valor(m, n, 'auc') for m in lista] for n in nombres_est}
        partes.append(_svg('AUC real', etiquetas, series_a, formato=lambda v: f'{v:.3f}'))
        acumulado = med.groupby('estrategia').agg(ganancia=('ganancia', 'sum'), maxima=('ganancia_maxima_posible', 'sum'),
                                                  meses=('mes', 'nunique'), auc=('auc', 'mean')).reset_index()
        partes.append('<h3>Acumulado por estrategia</h3>' + _tabla([
            {'Estrategia': _e(r.estrategia), 'Meses medidos': r.meses, 'Ganancia': _millones(r.ganancia),
             '% de la máxima posible': _pct(r.ganancia / r.maxima if r.maxima else None), 'AUC medio': _num(r.auc, 4)}
            for r in acumulado.itertuples()]))
        partes.append('<h3>Por mes</h3>' + _tabla([
            {'Mes': r['mes'], 'Estrategia': _e(r['estrategia']) + (' (usada)' if r['estrategia'] == r['usada'] else ''),
             'Ganancia': _millones(r['ganancia']), '% de la máxima': _pct(r['ganancia'] / r['ganancia_maxima_posible']
                                                                          if r['ganancia_maxima_posible'] else None),
             'Con el mejor corte (mira el resultado)': _millones(r['ganancia_mejor_corte']), 'AUC': _num(r['auc'], 4),
             'BAJA+2 capturadas': f'{r["baja2_capturadas"]} de {r["baja2"]}', 'Envíos': _miles(r['enviados'])}
            for r in medicion]))
        partes.append(f'<h3>Corte recalibrado (en sombra)</h3><p class="n">No cambia a quién se le envía. Muestra '
                      f'cuánto hubiera ganado {_e(oficial)} si cada mes enviara a la proporción de clientes que mejor '
                      'anduvo en el último mes ya medido al puntuarlo (dos meses antes o más), en lugar del corte de '
                      '2019. Si gana varios meses seguidos, conviene discutir recalibrar el corte.</p>')
        if sombra:
            partes.append(_tabla([
                {'Mes': s['mes'], 'Corte del catálogo': _pct(s['corte_catalogo'], 2),
                 'Ganancia': _millones(s['ganancia_catalogo']),
                 'Corte recalibrado': f'{_pct(s["corte_recalibrado"], 2)} (de {s["recalibrado_con"]})',
                 'Ganancia recalibrada': _millones(s['ganancia_recalibrada']),
                 'Diferencia': _millones(s['diferencia'])} for s in sombra]))
            gana = sum(s['diferencia'] > 0 for s in sombra)
            partes.append(f'<p class="n">Acumulado: {_millones(sum(s["diferencia"] for s in sombra))} '
                          f'(el recalibrado gana en {gana} de {len(sombra)} meses).</p>')
        else:
            partes.append('<p class="n">Hace falta un mes medido de al menos dos meses antes.</p>')
    else:
        partes.append('<p class="n">Todavía no hay meses con el target completo.</p>')

    # ---- curvas de ganancia (solo informativas: el corte no cambia)
    if cat.get('corte') is not None:
        partes += _seccion_curvas(curvas, ref2019, cat['corte'], ultimo_mes, cfg)

    # ---- lo que se sabe el mismo día
    partes.append('<h2>Mes a mes: lo que se sabe el mismo día</h2>')
    if serie:
        partes.append(_svg('Tiempo de procesamiento (minutos)', etiquetas, {'total': [s['minutos'] for s in serie]},
                           referencia=cfg['produccion']['limite_minutos']))
        partes.append(_svg('Coincidencia de la lista enviada con la de la estrategia usada', etiquetas,
                           {n: [s[f'coincidencia_{n}'] for s in serie] for n in nombres_est
                            if any(s[f'coincidencia_{n}'] is not None for s in serie)},
                           formato=lambda v: f'{100 * v:.0f}%'))
        partes.append(_tabla([{
            'Mes': s['mes'], 'Estado': _badge(COLOR_ESTADO.get(s['estado'], 'rojo'), s['estado']),
            'Estrategia': _e(s['estrategia']), 'Clientes': _miles(s['clientes']), 'Nuevos': _miles(s['clientes_nuevos']),
            'Envíos': _miles(s['enviados']), 'Corte': _pct(s['corte'], 2), 'Prob. media': _num(s['prob_media_usada'], 4),
            'PSI scores E1': _num(s['psi_scores_E1']), 'Var. rotas': s['variables_rotas'],
            'Drift rojo (top 20)': f'{s["drift_rojo"]} ({s["drift_rojo_top20"]})',
            'Estabilidad': _pct(s['estabilidad']), 'Índice E3': _num(s['factor_E3']),
            'Minutos': _num(s['minutos'], 1), 'Alertas': s['alertas']} for s in serie]))
        partes.append('<p class="n">Estabilidad: de los clientes enviados el mes anterior que siguen, qué parte '
                      'vuelve a recibir el estímulo. Coincidencia: índice de Jaccard entre la lista de cada estrategia '
                      'y la de la usada. Índice E3: cuánto subieron los montos desde el entrenamiento (1,30 = +30%).</p>')

        ultimo = meses[lista[-1]]
        partes.append(f'<h2>Detalle de {lista[-1]}</h2>')
        probs = ultimo.get('probabilidades', {})
        ref = ultimo.get('referencia_scores', {})
        partes.append('<h3>Probabilidades por estrategia</h3>' + _tabla([
            {'Estrategia': _e(n), 'Media': _num(v['media'], 4), 'Mediana': _num(v.get('p50'), 4),
             'p90': _num(v.get('p90'), 4), 'p99': _num(v.get('p99'), 4)} for n, v in probs.items()]
            + ([{'Estrategia': f'referencia ({ref.get("mes")})', 'Media': _num(ref.get('media'), 4)}] if ref else [])))
        partes.append('<p class="n">El nivel de la probabilidad puede ser distinto entre estrategias: E2 se reentrena '
                      'con los meses recientes y su probabilidad refleja la tasa de bajas de esos meses (en 2020, más '
                      'baja que en 2019); E1 y E3 conservan la de 2019. El envío se decide por proporción de clientes '
                      '(el corte), así que el nivel no cambia a quién se le manda: importa el orden.</p>')
        partes.append('<h3>Cómo corrió cada estrategia</h3>' + _tabla_estrategias(ultimo, cat, cfg))
        partes.append('<h3>Tiempo por etapa</h3>' + _tabla([
            {'Etapa': _e(k), 'Segundos': _num(v, 1)} for k, v in ultimo.get('tiempos', {}).get('etapas', {}).items()]))
        dt = ultimo.get('drift_tabla')
        if dt is not None:
            partes.append('<h3>Drift de las 20 variables más importantes (PSI contra el entrenamiento)</h3>' + _tabla([
                {'Variable': _e(r.variable), 'Importancia': _pct(r.importancia), 'PSI': _num(r.psi),
                 'Semáforo': _badge(r.semaforo, r.semaforo), 'Rota': 'sí' if r.rota else ''}
                for r in dt.head(20).itertuples()]))
            otras = dt.iloc[20:].query('semaforo == "rojo"')
            if len(otras):
                partes.append(f'<p class="n">Otras variables en rojo: {_e(", ".join(otras.variable))}</p>')

    # ---- alertas
    partes.append('<h2>Alertas y qué hizo el pipeline</h2>')
    if d['alertas']:
        partes.append(_tabla([{'Mes / archivo': _e(a['mes']), 'Nivel': _badge(
            {'info': 'gris', 'alerta': 'amarillo'}.get(a['nivel'], 'rojo'), a['nivel']), 'Qué': _e(a['codigo']),
            'Detalle': _e(a['detalle']), 'Qué hizo': _e(a['accion'])} for a in reversed(d['alertas'])]))
    else:
        partes.append('<p class="n">Sin alertas.</p>')
    partes.append('<p class="n">Datos: series.csv, medicion.csv, curvas.csv, corte_en_sombra.csv y alertas.csv, junto '
                  'a este archivo.</p>')

    estilo = ('body{font-family:system-ui,Arial,sans-serif;margin:24px auto;max-width:1100px;padding:0 16px;color:#1f2328}'
              'table{border-collapse:collapse;margin:8px 0 18px;font-size:13px}th,td{border:1px solid #d0d7de;'
              'padding:4px 8px;text-align:right}th{background:#f6f8fa}td:first-child,th:first-child{text-align:left}'
              '.b{color:#fff;border-radius:10px;padding:1px 8px;font-size:12px}.n{color:#57606a;font-size:13px}'
              '.s{font-weight:600}svg{max-width:640px;display:block;margin:8px 0}svg .t{font-size:13px;font-weight:600}'
              'svg .g{stroke:#eaeef2}svg .r{stroke:#cf222e;stroke-dasharray:4}svg .x{font-size:10px;text-anchor:middle}'
              'svg .y{font-size:10px;text-anchor:end}svg .l{font-size:11px}')
    documento = (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" '
                 f'content="width=device-width,initial-scale=1"><title>Seguimiento churn</title><style>{estilo}'
                 f'</style></head><body>{"".join(partes)}</body></html>')
    destino = rutas.reporte / 'reporte.html'
    with archivos.escritura_atomica(destino) as tmp:
        tmp.write_text(documento, encoding='utf-8')
    return destino
