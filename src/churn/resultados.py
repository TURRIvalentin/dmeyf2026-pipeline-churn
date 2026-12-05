"""Resumen de resultados para el repo (docs/resultados.md): la evidencia de que el pipeline corrió,
con los números de la evaluación de 2019 y del estado de producción. Solo cifras agregadas por mes y
estrategia: ningún dato de clientes, así que se puede commitear.

Uso: python produccion/procesar.py --resultados        (con el estado de producción en la carpeta de datos)
"""
from datetime import datetime, timezone

from . import archivos


def _millones(x) -> str:
    return '' if x is None else f'${x / 1e6:,.1f}M'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _pct(x, d=1) -> str:
    return '' if x is None else f'{100 * x:.{d}f}%'.replace('.', ',')


def _miles(x) -> str:
    return '' if x is None else f'{int(x):,}'.replace(',', '.')


def _tabla(encabezado: list[str], filas: list[list]) -> list[str]:
    out = ['| ' + ' | '.join(encabezado) + ' |', '|' + '---|' * len(encabezado)]
    out += ['| ' + ' | '.join('' if v is None else str(v) for v in f) + ' |' for f in filas]
    return out + ['']


def _catalogo(rutas) -> dict:
    versiones = sorted(p for p in rutas.catalogo.glob('v[0-9][0-9][0-9]') if (p / 'catalogo.json').exists()) \
        if rutas.catalogo.exists() else []
    return archivos.leer_json(versiones[-1] / 'catalogo.json', {}) if versiones else {}


def markdown(rutas, cfg: dict) -> str:
    cat = _catalogo(rutas)
    ev = archivos.leer_json(rutas.resultados / 'evaluacion.json') or cat.get('evaluacion') or {}
    meses = {}
    for carpeta in sorted((rutas.produccion / 'meses').glob('[0-9]' * 6)) if (rutas.produccion / 'meses').exists() else []:
        r = archivos.leer_json(carpeta / 'resumen.json')
        if r is not None:
            meses[int(carpeta.name)] = (r, archivos.leer_json(carpeta / 'medicion.json'))
    nombres = cfg['produccion']['estrategias']
    ahora = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')
    out = ['# Resultados', '',
           f'Generado el {ahora} UTC con `python produccion/procesar.py --resultados`, desde el estado de '
           f'producción (catálogo {cat.get("version", "sin catálogo")}). Solo cifras agregadas.', '']

    out += ['## 2019: validación y test (paso 03)', '']
    if ev.get('estrategias_2019'):
        out += [f'Corte elegido en {ev.get("validacion")}: {_pct(ev.get("corte"), 2)} de los clientes. Test en '
                f'{ev.get("test")}, que no elige nada: análogos de cada estrategia dentro de 2019, mismas semillas.', '']
        out += _tabla(['Estrategia', 'Ganancia media por semilla', 'Desvío', 'Ensamble de semillas', 'AUC del ensamble',
                       'Le gana a E1 en'],
                      [[f['estrategia'], _millones(f['ganancia_media']), _millones(f['desvio']),
                        _millones(f['ganancia_ensamble']), f'{f["auc_ensamble"]:.4f}'.replace('.', ','),
                        f'{f["gana_a_E1_en"]} de {len(f.get("ganancias_por_semilla", []))} semillas'
                        if f['estrategia'] != 'E1' else '']
                       for f in ev['estrategias_2019']])
    else:
        out += ['Falta `resultados/evaluacion.json` (paso 03 del entrenamiento).', '']

    out += ['## Producción mes a mes', '']
    if meses:
        filas = []
        for m, (r, _) in meses.items():
            codigos = sorted({a['codigo'] for a in r.get('alertas', []) if a.get('nivel') != 'info'})
            t = r.get('tiempos', {}).get('total_segundos')
            filas.append([m, r.get('estado'), r.get('estrategia'), _miles(r.get('clientes')), _miles(r.get('enviados')),
                          len(r.get('variables_rotas', [])), '' if t is None else f'{t / 60:.1f}'.replace('.', ','),
                          ', '.join(codigos)])
        out += _tabla(['Mes', 'Estado', 'Estrategia usada', 'Clientes', 'Envíos', 'Variables rotas', 'Minutos',
                       'Alertas'], filas)
    else:
        out += ['Todavía no se procesó ningún mes.', '']

    medidos = {m: med for m, (_, med) in meses.items() if med}
    out += ['## Ganancia real (llega con dos meses de atraso)', '']
    if medidos:
        filas, total = [], {}
        for m, med in medidos.items():
            g = {f['estrategia']: f['ganancia'] for f in med['filas']}
            for n, v in g.items():
                total[n] = total.get(n, 0) + v
            filas.append([m] + [(_millones(g[n]) + (' (usada)' if n == med.get('usada') else '')) if n in g else ''
                                for n in nombres])
        filas.append(['**Total**'] + [_millones(total.get(n)) for n in nombres])
        out += _tabla(['Mes'] + nombres, filas)
        out += ['Con el corte del catálogo. Una estrategia que no corrió un mes (E5 fuera de los meses rotos, o una '
                'que falló) queda vacía y su total no es comparable con el de las demás.', '']
    else:
        out += ['Todavía no hay meses con el target completo.', '']
    return '\n'.join(out)
