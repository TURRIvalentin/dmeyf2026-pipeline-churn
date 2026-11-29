"""Operación en Google Cloud con un solo script (Windows, Linux o Cloud Shell). Necesita gcloud con
la sesión iniciada. Muestra cada comando de gcloud antes de correrlo. Los nombres salen de
config.toml [gcp].

Uso: python infra/gcp.py <comando> [argumentos]

  Una sola vez:
    habilitar-apis           habilita Compute Engine e IAM (no tiene costo)
    crear-buckets            bucket de datos y bucket del reporte, privados
    crear-cuenta-servicio    cuenta de la VM, con acceso solo a esos dos buckets
    crear-vm                 crea la VM (tiene costo mientras está encendida)
    preparar-vm              instala Python y el repo en la VM (necesita gh para la clave del repo)
    subir-datos              sube datos/ al bucket (sin el crudo)

  Cada vez:
    encender | apagar | estado
    subir-input ARCHIVO      copia el archivo del mes a input/ del bucket
    correr                   procesa el mes en la VM (baja estado, procesa, sube salida y reporte)
    bajar-salida MES         baja output/churn_MES.csv a la carpeta actual
    actualizar-codigo        git pull en la VM
    ssh                      abre una terminal en la VM

  Reporte:
    link-reporte             link para abrirlo (pide iniciar sesión con una cuenta autorizada)
    compartir-reporte EMAIL  da acceso de lectura al reporte a una cuenta de Google

  Entorno de ensayo (simulacros; NUNCA toca el estado de producción):
    reiniciar-ensayo         borra ensayo/ y copia ahí el estado de producción actual
    borrar-ensayo            borra ensayo/ de los dos buckets (y la carpeta de la VM si está encendida)
    subir-input, correr, bajar-salida, link-reporte y estado aceptan --ensayo: usan el prefijo
    ensayo/ en los buckets y ~/datos_ensayo en la VM.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
with open(RAIZ / 'config.toml', 'rb') as f:
    G = tomllib.load(f)['gcp']
SA = f'{G["cuenta_servicio"]}@{G["proyecto"]}.iam.gserviceaccount.com'
BUCKET, REPORTE = f'gs://{G["bucket_datos"]}', f'gs://{G["bucket_reporte"]}'
DIR_REPO = Path(G['repo']).name
# Entorno de ensayo: un prefijo en cada bucket y otra carpeta en la VM.
ENSAYO = 'ensayo'
DATOS_VM, DATOS_VM_ENSAYO = '$HOME/datos', '$HOME/datos_ensayo'
# Lo que se copia de producción al reiniciar el ensayo (input/ y output/ no: el registro ya tiene los hashes).
COPIA_ENSAYO = ('catalogo', 'definicion', 'historia', 'target', 'produccion', 'resultados')


def bucket(ensayo: bool = False) -> str:
    return f'{BUCKET}/{ENSAYO}' if ensayo else BUCKET


def bucket_reporte(ensayo: bool = False) -> str:
    return f'{REPORTE}/{ENSAYO}' if ensayo else REPORTE


def solo_ensayo(url: str) -> str:
    """Protección: todo lo que reiniciar-ensayo y borrar-ensayo escriben o borran tiene que estar en ensayo/."""
    if not any(url.startswith(f'{b}/{ENSAYO}/') for b in (BUCKET, REPORTE)):
        raise SystemExit(f'PROTECCIÓN: {url} no es del entorno de ensayo; no se toca')
    return url


def _gcloud() -> str:
    for candidato in (os.environ.get('GCLOUD'), shutil.which('gcloud'), shutil.which('gcloud.cmd'),
                      Path(os.environ.get('LOCALAPPDATA', '')) / 'Google/Cloud SDK/google-cloud-sdk/bin/gcloud.cmd'):
        if candidato and Path(candidato).exists():
            return str(candidato)
    raise SystemExit('No encuentro gcloud: instalarlo o indicar la ruta en la variable GCLOUD')


def gc(*args, chequear=True, capturar=False, mostrar=True) -> subprocess.CompletedProcess:
    cmd = [_gcloud(), *args, f'--project={G["proyecto"]}']
    if mostrar:
        print('$ gcloud ' + ' '.join(args), flush=True)
    r = subprocess.run(cmd, capture_output=capturar, text=True)
    if chequear and r.returncode != 0:
        raise SystemExit(f'falló (código {r.returncode})' + (f': {r.stderr.strip()[-800:]}' if capturar else ''))
    return r


def ssh(comando: str, chequear=True) -> subprocess.CompletedProcess:
    return gc('compute', 'ssh', G['vm'], f'--zone={G["zona"]}', '--quiet', f'--command={comando}', chequear=chequear)


def existe(*args) -> bool:
    return gc(*args, chequear=False, capturar=True, mostrar=False).returncode == 0


def habilitar_apis(_):
    gc('services', 'enable', 'compute.googleapis.com', 'iam.googleapis.com')


def crear_buckets(_):
    for b in (BUCKET, REPORTE):
        if existe('storage', 'buckets', 'describe', b):
            print(f'{b} ya existe')
            continue
        gc('storage', 'buckets', 'create', b, f'--location={G["region"]}', '--uniform-bucket-level-access',
           '--public-access-prevention')


def crear_cuenta_servicio(_):
    if not existe('iam', 'service-accounts', 'describe', SA):
        gc('iam', 'service-accounts', 'create', G['cuenta_servicio'], '--display-name=VM del pipeline de churn')
    # objectAdmin: leer y escribir objetos. legacyBucketReader: storage.buckets.get, que pide rsync.
    for b in (BUCKET, REPORTE):
        for rol in ('roles/storage.objectAdmin', 'roles/storage.legacyBucketReader'):
            gc('storage', 'buckets', 'add-iam-policy-binding', b, f'--member=serviceAccount:{SA}', f'--role={rol}')


def crear_vm(a):
    if not a.si:
        raise SystemExit(f'Esto crea {G["vm"]} ({G["tipo"]}, disco de {G["disco_gb"]} GB) en {G["zona"]}: tiene costo '
                         'mientras está encendida y el disco cobra aunque esté apagada. Repetir con --si para confirmar.')
    gc('compute', 'instances', 'create', G['vm'], f'--zone={G["zona"]}', f'--machine-type={G["tipo"]}',
       f'--image-family={G["imagen_familia"]}', f'--image-project={G["imagen_proyecto"]}',
       f'--boot-disk-size={G["disco_gb"]}GB', '--boot-disk-type=pd-balanced', f'--service-account={SA}',
       '--scopes=cloud-platform', f'--max-run-duration={G["max_horas_encendida"]}h',
       '--instance-termination-action=STOP')
    print('VM creada y ENCENDIDA. Apagarla con: python infra/gcp.py apagar')


def preparar_vm(_):
    gc('compute', 'scp', str(RAIZ / 'infra' / 'preparar_vm.sh'), f'{G["vm"]}:preparar_vm.sh', f'--zone={G["zona"]}',
       '--quiet')
    clave = gc('compute', 'ssh', G['vm'], f'--zone={G["zona"]}', '--quiet', '--command=bash preparar_vm.sh clave',
               capturar=True).stdout.strip().splitlines()[-1]
    gh = shutil.which('gh') or r'C:\Program Files\GitHub CLI\gh.exe'
    ya = subprocess.run([gh, 'repo', 'deploy-key', 'list', '--repo', G['repo']], capture_output=True, text=True)
    if clave.split()[1] not in ya.stdout:
        tmp = RAIZ / 'infra' / '.clave_vm.pub'
        tmp.write_text(clave + '\n', encoding='utf-8')
        try:
            subprocess.run([gh, 'repo', 'deploy-key', 'add', str(tmp), '--repo', G['repo'], '--title', G['vm']],
                           check=True)       # clave de solo lectura, solo para este repo
        finally:
            tmp.unlink(missing_ok=True)
    ssh(f'bash preparar_vm.sh instalar {G["repo"]}')


def subir_datos(_):
    # Carpeta por carpeta, sin el crudo ni la prueba corrupta. No se usa --exclude: en Windows,
    # cmd.exe interpreta el "|" de la regex, y con una lista separada por comas gcloud usa solo la última.
    for carpeta in sorted(p for p in (RAIZ / 'datos').iterdir() if p.is_dir()):
        if carpeta.name not in ('crudo', 'prueba_corrupta', ENSAYO):
            gc('storage', 'rsync', str(carpeta), f'{BUCKET}/{carpeta.name}', '--recursive')


def encender(_):
    gc('compute', 'instances', 'start', G['vm'], f'--zone={G["zona"]}')


def apagar(_):
    gc('compute', 'instances', 'stop', G['vm'], f'--zone={G["zona"]}')


def _vm_encendida() -> bool:
    r = gc('compute', 'instances', 'describe', G['vm'], f'--zone={G["zona"]}', '--format=value(status)',
           chequear=False, capturar=True, mostrar=False)
    return r.stdout.strip() == 'RUNNING'


def estado(a):
    gc('compute', 'instances', 'describe', G['vm'], f'--zone={G["zona"]}', '--format=value(status,machineType.basename())')
    r = gc('storage', 'cat', f'{bucket(a.ensayo)}/produccion/registro.json', chequear=False, capturar=True)
    entorno = 'ENSAYO' if a.ensayo else 'producción'
    if r.returncode != 0:
        print(f'{entorno}: no hay registro todavía')
        return
    reg = json.loads(r.stdout)
    procesados = ', '.join(f'{m} ({v["estado"]})' for m, v in sorted(reg.get('procesados', {}).items()) if m >= '202001')
    print(f'{entorno}: último mes procesado {reg.get("ultimo_mes")} | desde 202001: {procesados or "ninguno"} | '
          f'rechazos registrados: {len(reg.get("rechazos", {}))}')


def subir_input(a):
    ruta = Path(a.archivo)
    if not ruta.is_file():
        raise SystemExit(f'No existe {ruta}')
    gc('storage', 'cp', str(ruta), f'{bucket(a.ensayo)}/input/{ruta.name}')


def correr(a):
    script = f'{DIR_REPO}/produccion/correr.sh'
    if a.ensayo:
        # La carpeta de la VM se borra en cada corrida: el estado del ensayo sale siempre del bucket.
        # Sin comillas, "&&" ni "|": en Windows el comando pasa por cmd.exe.
        comando = (f'rm -rf {DATOS_VM_ENSAYO}; CHURN_DATOS={DATOS_VM_ENSAYO} CHURN_BUCKET={bucket(True)} '
                   f'CHURN_REPORTE={bucket_reporte(True)} bash {script}')
    else:
        comando = f'bash {script}'
    r = ssh(comando, chequear=False)
    print(f'código {r.returncode}: 0 procesado o nada que hacer, 2 salida de emergencia, 3 archivo rechazado, '
          '4 no se pudo leer el bucket')
    sys.exit(r.returncode)


def bajar_salida(a):
    destino = '.'
    if a.ensayo:
        destino = 'salidas_ensayo'
        Path(destino).mkdir(exist_ok=True)
    gc('storage', 'cp', f'{bucket(a.ensayo)}/output/churn_{a.mes}.csv', destino)


def reiniciar_ensayo(_):
    """Deja ensayo/ como una copia exacta del estado de producción actual. Producción solo se LEE."""
    for b in (BUCKET, REPORTE):
        gc('storage', 'rm', solo_ensayo(f'{b}/{ENSAYO}/**'), chequear=False)   # si no había nada, avisa y sigue
    for carpeta in COPIA_ENSAYO:
        gc('storage', 'rsync', f'{BUCKET}/{carpeta}', solo_ensayo(f'{bucket(True)}/{carpeta}'), '--recursive')
    print('Ensayo reiniciado con el estado de producción. La carpeta de la VM se limpia sola en cada corrida.')
    estado(argparse.Namespace(ensayo=True))


def borrar_ensayo(_):
    for b in (BUCKET, REPORTE):
        gc('storage', 'rm', solo_ensayo(f'{b}/{ENSAYO}/**'), chequear=False)
    if _vm_encendida():
        ssh(f'rm -rf {DATOS_VM_ENSAYO}')
    else:
        print(f'La VM está apagada: {DATOS_VM_ENSAYO} queda en su disco (no se usa). Para borrarlo, con la VM '
              f'encendida: python infra/gcp.py borrar-ensayo')


def actualizar_codigo(_):
    ssh(f'git -C {DIR_REPO} pull --ff-only')


def abrir_ssh(_):
    os.execv(_gcloud(), [_gcloud(), 'compute', 'ssh', G['vm'], f'--zone={G["zona"]}', f'--project={G["proyecto"]}'])


def link_reporte(a):
    prefijo = f'{ENSAYO}/' if getattr(a, 'ensayo', False) else ''
    print(f'https://storage.cloud.google.com/{G["bucket_reporte"]}/{prefijo}reporte.html')


def compartir_reporte(a):
    gc('storage', 'buckets', 'add-iam-policy-binding', REPORTE, f'--member=user:{a.email}',
       '--role=roles/storage.objectViewer')
    link_reporte(a)


COMANDOS = {'habilitar-apis': habilitar_apis, 'crear-buckets': crear_buckets,
            'crear-cuenta-servicio': crear_cuenta_servicio, 'crear-vm': crear_vm, 'preparar-vm': preparar_vm,
            'subir-datos': subir_datos, 'encender': encender, 'apagar': apagar, 'estado': estado,
            'subir-input': subir_input, 'correr': correr, 'bajar-salida': bajar_salida,
            'actualizar-codigo': actualizar_codigo, 'ssh': abrir_ssh, 'link-reporte': link_reporte,
            'compartir-reporte': compartir_reporte, 'reiniciar-ensayo': reiniciar_ensayo,
            'borrar-ensayo': borrar_ensayo}
CON_ENSAYO = ('subir-input', 'correr', 'bajar-salida', 'link-reporte', 'estado')

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='comando', required=True)
    for nombre in COMANDOS:
        p = sub.add_parser(nombre)
        if nombre in CON_ENSAYO:
            p.add_argument('--ensayo', action='store_true', help='entorno de ensayo (prefijo ensayo/)')
        if nombre == 'crear-vm':
            p.add_argument('--si', action='store_true', help='confirma la creación')
        if nombre == 'subir-input':
            p.add_argument('archivo')
        if nombre == 'bajar-salida':
            p.add_argument('mes')
        if nombre == 'compartir-reporte':
            p.add_argument('email')
    args = ap.parse_args()
    COMANDOS[args.comando](args)
