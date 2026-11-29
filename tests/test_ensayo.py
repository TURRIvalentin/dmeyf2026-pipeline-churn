"""El entorno de ensayo nunca escribe ni borra nada del estado de producción.

Se reemplaza gcloud por una función que anota cada comando: no se conecta a nada.
"""
import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('gcp', RAIZ / 'infra' / 'gcp.py')
gcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gcp)

ENSAYO_DATOS, ENSAYO_REPORTE = f'{gcp.BUCKET}/ensayo/', f'{gcp.REPORTE}/ensayo/'


@pytest.fixture
def comandos(monkeypatch):
    """Anota los comandos de gcloud y de ssh en lugar de correrlos."""
    anotados = {'gc': [], 'ssh': []}
    registro = '{"ultimo_mes": 202006, "procesados": {"202006": {"estado": "roto"}}, "rechazos": {}}'

    def gc(*args, **_):
        anotados['gc'].append(list(args))
        return SimpleNamespace(returncode=0, stdout=registro if args[:2] == ('storage', 'cat') else 'RUNNING')

    def ssh(comando, **_):
        anotados['ssh'].append(comando)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(gcp, 'gc', gc)
    monkeypatch.setattr(gcp, 'ssh', ssh)
    return anotados


def escrituras(cmds: list[list[str]]) -> list[str]:
    """Destinos que un comando de gcloud storage modifica: lo que borra rm y el destino de cp y rsync."""
    out = []
    for c in cmds:
        if c[:1] != ['storage']:
            continue
        posicionales = [x for x in c[2:] if not x.startswith('-')]
        if c[1] == 'rm':
            out += posicionales
        elif c[1] in ('cp', 'rsync'):
            out.append(posicionales[-1])
    return out


def es_produccion(url: str) -> bool:
    """Toda URL de los buckets que no sea ensayo/ o algo adentro de ensayo/."""
    url = url if url.endswith('/') else url + '/'
    return url.startswith('gs://') and not (url.startswith(ENSAYO_DATOS) or url.startswith(ENSAYO_REPORTE))


def test_reiniciar_y_borrar_ensayo_no_tocan_produccion(comandos, monkeypatch):
    monkeypatch.setattr(gcp, '_vm_encendida', lambda: True)
    gcp.reiniciar_ensayo(argparse.Namespace())
    gcp.borrar_ensayo(argparse.Namespace())
    destinos = escrituras(comandos['gc'])
    assert destinos and not [d for d in destinos if es_produccion(d)]
    # copia todo el estado necesario desde producción (que solo se lee)
    copias = [c for c in comandos['gc'] if c[:2] == ['storage', 'rsync']]
    assert sorted(c[2] for c in copias) == sorted(f'{gcp.BUCKET}/{x}' for x in gcp.COPIA_ENSAYO)
    assert all(c[3] == f'{gcp.BUCKET}/ensayo/{c[2].rsplit("/", 1)[1]}' for c in copias)
    assert comandos['ssh'] == ['rm -rf $HOME/datos_ensayo']


def test_comandos_con_ensayo_usan_el_prefijo(comandos, tmp_path, monkeypatch, capsys):
    archivo = tmp_path / '202007.csv'
    archivo.write_text('numero_de_cliente\n1\n', encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    e = argparse.Namespace(ensayo=True, archivo=str(archivo), mes='202007')
    gcp.subir_input(e)
    gcp.bajar_salida(e)
    gcp.estado(e)
    gcp.link_reporte(e)
    with pytest.raises(SystemExit):
        gcp.correr(e)
    gc = comandos['gc']
    assert gc[0][-1] == f'{gcp.BUCKET}/ensayo/input/202007.csv'
    assert gc[1][2] == f'{gcp.BUCKET}/ensayo/output/churn_202007.csv' and gc[1][3] == 'salidas_ensayo'
    assert [c for c in gc if c[:2] == ['storage', 'cat']][0][2] == f'{gcp.BUCKET}/ensayo/produccion/registro.json'
    assert not [d for d in escrituras(gc) if es_produccion(d)]
    salida = capsys.readouterr().out
    assert f'{gcp.G["bucket_reporte"]}/ensayo/reporte.html' in salida and 'ENSAYO: último mes procesado 202006' in salida
    (comando,) = comandos['ssh']
    assert f'CHURN_BUCKET={gcp.BUCKET}/ensayo ' in comando and f'CHURN_REPORTE={gcp.REPORTE}/ensayo ' in comando
    assert 'CHURN_DATOS=$HOME/datos_ensayo ' in comando
    assert comando.startswith('rm -rf $HOME/datos_ensayo; ') and comando.count('rm ') == 1


def test_comandos_sin_ensayo_siguen_igual(comandos, capsys):
    p = argparse.Namespace(ensayo=False, archivo=__file__, mes='202007')
    with pytest.raises(SystemExit):
        gcp.correr(p)
    assert comandos['ssh'] == [f'bash {gcp.DIR_REPO}/produccion/correr.sh']
    gcp.link_reporte(p)
    assert capsys.readouterr().out.strip().endswith(f'{gcp.G["bucket_reporte"]}/reporte.html')


@pytest.mark.parametrize('url', ['gs://x/historia', 'BUCKET/produccion/registro.json', 'BUCKET/ensayo',
                                 'BUCKET/ensayo_otro/a', 'REPORTE/reporte.html', 'BUCKET/**'])
def test_proteccion_rechaza_todo_lo_que_no_es_ensayo(url):
    url = url.replace('BUCKET', gcp.BUCKET).replace('REPORTE', gcp.REPORTE)
    with pytest.raises(SystemExit, match='PROTECCIÓN'):
        gcp.solo_ensayo(url)
    assert gcp.solo_ensayo(f'{gcp.BUCKET}/ensayo/historia') and gcp.solo_ensayo(f'{gcp.REPORTE}/ensayo/**')


def test_produccion_no_baja_ni_sube_el_ensayo():
    texto = (RAIZ / 'produccion' / 'correr.sh').read_text(encoding='utf-8')
    assert "EXCLUIR='^(crudo|prueba_corrupta|ensayo)/'" in texto
    assert texto.count('--exclude="$EXCLUIR"') == 2


def _bash() -> str | None:
    for candidato in (r'C:\Program Files\Git\bin\bash.exe', '/bin/bash', '/usr/bin/bash'):
        if Path(candidato).exists():
            return candidato
    return None


def _posix(p: Path) -> str:
    """Ruta para bash: /c/... en Git Bash de Windows, la misma en Linux."""
    s = p.as_posix()
    return f'/{s[0].lower()}{s[2:]}' if sys.platform == 'win32' and s[1:2] == ':' else s


@pytest.mark.skipif(_bash() is None, reason='no hay bash')
def test_correr_sh_en_ensayo_solo_usa_el_prefijo(tmp_path):
    """Corre produccion/correr.sh de verdad, con un gcloud falso que anota sus argumentos."""
    binario = tmp_path / 'bin'
    binario.mkdir()
    (binario / 'gcloud').write_bytes(b'#!/usr/bin/env bash\necho "$@" >> "$LOG_GCLOUD"\nexit 0\n')
    log = tmp_path / 'gcloud.log'
    datos = tmp_path / 'datos_ensayo'
    env = {**os.environ, 'LOG_GCLOUD': log.as_posix(), 'CHURN_DATOS': str(datos),
           'CHURN_PYTHON': Path(sys.executable).as_posix(),
           'CHURN_BUCKET': f'{gcp.BUCKET}/ensayo', 'CHURN_REPORTE': f'{gcp.REPORTE}/ensayo'}
    script = f'chmod +x "{_posix(binario)}/gcloud"; export PATH="{_posix(binario)}:$PATH"; ' \
             f'bash "{_posix(RAIZ / "produccion" / "correr.sh")}"'
    r = subprocess.run([_bash(), '-c', script], env=env, capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stdout + r.stderr
    lineas = log.read_text(encoding='utf-8').splitlines()
    urls = [x for linea in lineas for x in linea.split() if x.startswith('gs://')]
    assert len(lineas) == 3 and urls                       # baja, sube y publica el reporte
    assert not [u for u in urls if es_produccion(u)], lineas
    assert all('--exclude=^(crudo|prueba_corrupta|ensayo)/' in x for x in lineas if 'rsync' in x)
    assert (datos / 'reporte' / 'reporte.html').exists()   # procesó (nada) en la carpeta del ensayo
    shutil.rmtree(datos)
