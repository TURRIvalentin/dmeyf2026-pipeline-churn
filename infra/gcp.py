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
    publicar-clave-host      la VM publica su clave de host (Windows: SSH sin preguntas al cambiar la IP)

  App en Cloud Run (link con clave, sin login):
    deploy-app [--nueva-clave]  despliega o actualiza la app y muestra el link para compartir
    baja-app --si               borra todo lo creado para la app (servicio, imagen, bucket de subidas, cuenta)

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
    copiar-reporte-al-repo   copia el reporte de producción a docs/reporte/ (verifica que no haya datos por cliente)

  Entorno de ensayo (simulacros; NUNCA toca el estado de producción):
    reiniciar-ensayo         borra ensayo/ y copia ahí el estado de producción actual
    borrar-ensayo            borra ensayo/ de los dos buckets (y la carpeta de la VM si está encendida)
    subir-input, correr, bajar-salida, link-reporte y estado aceptan --ensayo: usan el prefijo
    ensayo/ en los buckets y ~/datos_ensayo en la VM.
"""
import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import tempfile
import uuid
import shutil
import subprocess
import sys
import time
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
# App en Cloud Run: corre con su propia cuenta de servicio y sube los archivos a un bucket aparte.
NUBE = bool(os.environ.get('CHURN_NUBE'))                      # lo define la imagen de Cloud Run (Dockerfile)
SA_APP = f'{G["app_cuenta"]}@{G["proyecto"]}.iam.gserviceaccount.com'
SUBIDAS = f'gs://{G["bucket_subidas"]}'
VM_SSH = f'{G["usuario_vm"]}@{G["vm"]}'          # el usuario de la VM que tiene el repo, el entorno y ~/datos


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


# Adónde va lo que muestran los comandos, línea por línea: la consola, o la app (que lo reemplaza para
# mostrarlo en vivo).
salida = print
ENTORNO = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONUTF8': '1'}
WINDOWS = os.name == 'nt'          # gcloud usa PuTTY (plink) en Windows y OpenSSH en el resto


def gc(*args, chequear=True, capturar=False, mostrar=True) -> subprocess.CompletedProcess:
    """Corre gcloud. Sin `capturar`, la salida se pasa en vivo a `salida`; con `capturar`, se devuelve."""
    cmd = [_gcloud(), *args, f'--project={G["proyecto"]}']
    if mostrar:
        salida('$ gcloud ' + ' '.join(args))
    comun = dict(text=True, encoding='utf-8', errors='replace', stdin=subprocess.DEVNULL, env=ENTORNO)
    if capturar:
        r = subprocess.run(cmd, capture_output=True, **comun)
    else:
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1, **comun) as p:
            for linea in p.stdout:
                salida(linea.rstrip('\r\n'))
        r = subprocess.CompletedProcess(cmd, p.returncode)
    if chequear and r.returncode != 0:
        raise SystemExit(f'falló (código {r.returncode})' + (f': {r.stderr.strip()[-800:]}' if capturar else ''))
    return r


def huella_host() -> str | None:
    """Huella SHA256 de la clave ed25519 de la VM, leída por la API de Compute (guest attributes: la
    publica el agente de la VM al arrancar). None si todavía no está publicada."""
    r = gc('compute', 'instances', 'get-guest-attributes', G['vm'], f'--zone={G["zona"]}', '--query-path=hostkeys/',
           '--format=json', chequear=False, capturar=True, mostrar=False)
    try:
        for item in json.loads(r.stdout or '[]'):
            if item.get('namespace') == 'hostkeys' and item.get('key') == 'ssh-ed25519':
                blob = base64.b64decode(item['value'].split()[0], validate=True)
                return 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')
    except (ValueError, KeyError, binascii.Error):
        pass
    return None


def _flags_clave_host() -> list[str]:
    """En Windows, gcloud usa PuTTY, que recuerda la clave del host por IP y vuelve a preguntar cada vez
    que la VM arranca con otra IP. Se le pasa la huella exacta de la clave (obtenida por la API, no por la
    red), así no pregunta y sigue verificando la identidad de la VM. En Linux y Cloud Shell, gcloud usa
    OpenSSH con un alias fijo por instancia y no hace falta."""
    if not WINDOWS:
        return []
    huella = huella_host()
    if huella is None:
        salida('(aviso: la VM todavía no publicó su clave; PuTTY puede preguntar por la clave del host)')
        return []
    return [f'--ssh-flag=-hostkey {huella}']


def ssh(comando: str, chequear=True) -> subprocess.CompletedProcess:
    # En Cloud Run cada instancia genera su clave SSH: va a la metadata de la VM con vencimiento.
    vence = ['--ssh-key-expire-after=8h'] if NUBE else []
    return gc('compute', 'ssh', VM_SSH, f'--zone={G["zona"]}', '--quiet', *vence, *_flags_clave_host(),
              f'--command={comando}', chequear=chequear)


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
       '--instance-termination-action=STOP', *METADATA_CLAVE_HOST)
    print('VM creada y ENCENDIDA. Apagarla con: python infra/gcp.py apagar')


# La VM publica su clave pública de host en cada arranque (ver infra/publicar_clave_host.sh y _flags_clave_host).
METADATA_CLAVE_HOST = ('--metadata=enable-guest-attributes=TRUE',
                       f'--metadata-from-file=startup-script={RAIZ / "infra" / "publicar_clave_host.sh"}')


def publicar_clave_host(_=None):
    """Instala el script de arranque que publica la clave de host. Sin costo; vale desde el próximo arranque."""
    gc('compute', 'instances', 'add-metadata', G['vm'], f'--zone={G["zona"]}', *METADATA_CLAVE_HOST)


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


# ----------------------------------------------------------------------------- operación
# Funciones que devuelven valores: las usan la línea de comandos (abajo) y la app (app/app.py).

def encender(_=None):
    gc('compute', 'instances', 'start', G['vm'], f'--zone={G["zona"]}')


def apagar(_=None):
    gc('compute', 'instances', 'stop', G['vm'], f'--zone={G["zona"]}')


def estado_vm() -> str:
    """RUNNING, TERMINATED, STAGING, STOPPING... o DESCONOCIDO si no se pudo consultar."""
    r = gc('compute', 'instances', 'describe', G['vm'], f'--zone={G["zona"]}', '--format=value(status)',
           chequear=False, capturar=True, mostrar=False)
    return r.stdout.strip() or 'DESCONOCIDO'


def _vm_encendida() -> bool:
    return estado_vm() == 'RUNNING'


def esperar_ssh(intentos: int = 12, pausa: float = 10) -> bool:
    """Después de encender, la VM tarda alrededor de un minuto en aceptar SSH."""
    for i in range(intentos):
        if ssh('true', chequear=False).returncode == 0:
            return True
        salida(f'(la VM todavía no acepta SSH; reintento {i + 1} de {intentos})')
        time.sleep(pausa)
    return False


def leer_texto_bucket(ruta: str, ensayo: bool) -> str | None:
    """Lee un archivo de texto del estado (ruta relativa al bucket del entorno). Solo lectura."""
    r = gc('storage', 'cat', f'{bucket(ensayo)}/{ruta}', chequear=False, capturar=True, mostrar=False)
    return r.stdout if r.returncode == 0 and r.stdout.strip() else None


def leer_json_bucket(ruta: str, ensayo: bool) -> dict | None:
    texto = leer_texto_bucket(ruta, ensayo)
    return json.loads(texto) if texto else None


def leer_jsons_bucket(patron: str, ensayo: bool) -> list[dict]:
    """Todos los JSON que coinciden con un comodín (p. ej. produccion/meses/*/resumen.json), en una sola
    llamada: gcloud los devuelve uno detrás del otro. Solo lectura."""
    texto, out, i = leer_texto_bucket(patron, ensayo) or '', [], 0
    decodificador = json.JSONDecoder()
    while i < len(texto):
        while i < len(texto) and texto[i].isspace():
            i += 1
        if i >= len(texto):
            break
        objeto, i = decodificador.raw_decode(texto, i)
        out.append(objeto)
    return out


def registro(ensayo: bool) -> dict | None:
    return leer_json_bucket('produccion/registro.json', ensayo)


def resumen_mes(mes: int, ensayo: bool) -> dict | None:
    return leer_json_bucket(f'produccion/meses/{mes}/resumen.json', ensayo)


def subir_archivo(ruta: Path, ensayo: bool) -> str:
    ruta = Path(ruta)
    if not ruta.is_file():
        raise SystemExit(f'No existe {ruta}')
    destino = f'{bucket(ensayo)}/input/{ruta.name}'
    gc('storage', 'cp', str(ruta), destino)
    return destino


def comando_correr(ensayo: bool) -> str:
    script = f'{DIR_REPO}/produccion/correr.sh'
    if not ensayo:
        return f'bash {script}'
    # La carpeta de la VM se borra en cada corrida: el estado del ensayo sale siempre del bucket.
    # Sin comillas, "&&" ni "|": en Windows el comando pasa por cmd.exe.
    return (f'rm -rf {DATOS_VM_ENSAYO}; CHURN_DATOS={DATOS_VM_ENSAYO} CHURN_BUCKET={bucket(True)} '
            f'CHURN_REPORTE={bucket_reporte(True)} bash {script}')


CODIGOS = {0: 'procesado, o nada para procesar', 2: 'salida de emergencia', 3: 'archivo rechazado',
           4: 'no se pudo leer el bucket'}


def correr_mes(ensayo: bool) -> int:
    """Corre el pipeline en la VM y devuelve el código (ver CODIGOS)."""
    return ssh(comando_correr(ensayo), chequear=False).returncode


def carpeta_salidas(ensayo: bool) -> Path:
    return RAIZ / ('salidas_ensayo' if ensayo else 'salidas')


def bajar_archivo_salida(mes: int, ensayo: bool) -> Path:
    carpeta = carpeta_salidas(ensayo)
    carpeta.mkdir(exist_ok=True)
    gc('storage', 'cp', f'{bucket(ensayo)}/output/churn_{mes}.csv', str(carpeta))
    return carpeta / f'churn_{mes}.csv'


def url_reporte(ensayo: bool) -> str:
    prefijo = f'{ENSAYO}/' if ensayo else ''
    return f'https://storage.cloud.google.com/{G["bucket_reporte"]}/{prefijo}reporte.html'


# ----------------------------------------------------------------------------- subida directa (app en la nube)
# Cloud Run no acepta pedidos de más de 32 MB y un mes pesa ~90 MB: el navegador sube el archivo directo a
# SUBIDAS con una URL firmada (la firma la hace la cuenta de la app con la API de IAM, sin claves), y la app
# lo trae y lo sube a input/ con subir_archivo, igual que siempre.

def firmar_subida(nombre: str) -> dict:
    """URL firmada (PUT, 30 min) para subir un archivo a SUBIDAS/app_subidas/<al azar>/<nombre>."""
    objeto = f'{SUBIDAS}/app_subidas/{uuid.uuid4().hex}/{Path(nombre).name}'
    # --region explícita: si no, sign-url la busca con storage.buckets.get, un permiso que la app no necesita
    r = gc('storage', 'sign-url', objeto, '--http-verb=PUT', '--duration=30m', '--headers=content-type=text/csv',
           f'--region={G["region"]}', f'--impersonate-service-account={SA_APP}', '--format=value(signed_url)',
           capturar=True, mostrar=False)
    return {'url': r.stdout.strip().splitlines()[-1], 'objeto': objeto, 'nombre': Path(nombre).name}


def traer_subida(objeto: str, destino: Path) -> Path:
    """Baja el archivo subido por el navegador y lo borra de SUBIDAS. Nunca lee de otro bucket."""
    if not objeto.startswith(f'{SUBIDAS}/app_subidas/'):
        raise SystemExit(f'PROTECCIÓN: {objeto} no es una subida de la app')
    Path(destino).parent.mkdir(parents=True, exist_ok=True)
    gc('storage', 'cp', objeto, str(destino))
    gc('storage', 'rm', objeto, chequear=False)
    return Path(destino)


# ----------------------------------------------------------------------------- línea de comandos

def estado(a):
    gc('compute', 'instances', 'describe', G['vm'], f'--zone={G["zona"]}', '--format=value(status,machineType.basename())')
    reg = registro(a.ensayo)
    entorno = 'ENSAYO' if a.ensayo else 'producción'
    if reg is None:
        salida(f'{entorno}: no hay registro todavía')
        return
    procesados = ', '.join(f'{m} ({v["estado"]})' for m, v in sorted(reg.get('procesados', {}).items()) if m >= '202001')
    salida(f'{entorno}: último mes procesado {reg.get("ultimo_mes")} | desde 202001: {procesados or "ninguno"} | '
           f'rechazos registrados: {len(reg.get("rechazos", {}))}')


def subir_input(a):
    subir_archivo(Path(a.archivo), a.ensayo)


def correr(a):
    codigo = correr_mes(a.ensayo)
    salida(f'código {codigo}: ' + '; '.join(f'{k} {v}' for k, v in CODIGOS.items()))
    sys.exit(codigo)


def bajar_salida(a):
    salida(f'salida en {bajar_archivo_salida(int(a.mes), a.ensayo)}')


def meses_solo_en_ensayo(reg_ensayo: dict | None, reg_produccion: dict | None) -> list[tuple[str, str]]:
    """(mes, estado) procesados en el ensayo después del último mes de producción: lo que se pierde al
    reiniciar (un simulacro en curso)."""
    tope = str((reg_produccion or {}).get('ultimo_mes', ''))
    return [(m, v.get('estado', '')) for m, v in sorted((reg_ensayo or {}).get('procesados', {}).items())
            if m > tope]


def reiniciar_ensayo(_=None, origen: str = 'línea de comandos'):
    """Deja ensayo/ como una copia exacta del estado de producción actual. Producción solo se LEE.
    Deja constancia en ensayo/REINICIO.json: cuándo, quién, desde dónde y qué había antes."""
    antes = registro(True)
    for b in (BUCKET, REPORTE):
        gc('storage', 'rm', solo_ensayo(f'{b}/{ENSAYO}/**'), chequear=False)   # si no había nada, avisa y sigue
    for carpeta in COPIA_ENSAYO:
        gc('storage', 'rsync', f'{BUCKET}/{carpeta}', solo_ensayo(f'{bucket(True)}/{carpeta}'), '--recursive')
    cuenta = gc('config', 'get-value', 'account', chequear=False, capturar=True, mostrar=False).stdout.strip()
    constancia = {'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'cuenta': cuenta, 'origen': origen,
                  'antes': {'ultimo_mes': (antes or {}).get('ultimo_mes'),
                            'procesados': sorted((antes or {}).get('procesados', {})),
                            'rechazos': sorted((antes or {}).get('rechazos', {}))}}
    gc('storage', 'cp', _archivo_temporal(constancia), solo_ensayo(f'{bucket(True)}/REINICIO.json'))
    salida(f'Ensayo reiniciado con el estado de producción (antes: último mes {constancia["antes"]["ultimo_mes"]}). '
           'La carpeta de la VM se limpia sola en cada corrida.')
    estado(argparse.Namespace(ensayo=True))


def borrar_ensayo(_):
    for b in (BUCKET, REPORTE):
        gc('storage', 'rm', solo_ensayo(f'{b}/{ENSAYO}/**'), chequear=False)
    if _vm_encendida():
        ssh(f'rm -rf {DATOS_VM_ENSAYO}')
    else:
        salida(f'La VM está apagada: {DATOS_VM_ENSAYO} queda en su disco (no se usa). Para borrarlo, con la VM '
               f'encendida: python infra/gcp.py borrar-ensayo')


def actualizar_codigo(_=None):
    ssh(f'git -C {DIR_REPO} pull --ff-only')


def abrir_ssh(_):
    os.execv(_gcloud(), [_gcloud(), 'compute', 'ssh', VM_SSH, f'--zone={G["zona"]}', f'--project={G["proyecto"]}'])


def link_reporte(a):
    salida(url_reporte(getattr(a, 'ensayo', False)))


# ----------------------------------------------------------------------------- app en Cloud Run

APIS_APP = ('run.googleapis.com', 'artifactregistry.googleapis.com', 'cloudbuild.googleapis.com',
            'iamcredentials.googleapis.com')


def permisos_app() -> list[tuple[str, str, str]]:
    """(tipo de recurso, recurso, rol) de la cuenta de la app: lo mismo que hace la app local, acotado a
    cada recurso. deploy-app los da y baja-app los saca, de esta misma lista."""
    p = [('bucket', b, r) for b in (BUCKET, REPORTE) for r in ('roles/storage.objectAdmin',
                                                               'roles/storage.legacyBucketReader')]
    return p + [('bucket', SUBIDAS, 'roles/storage.objectAdmin'),
                ('vm', G['vm'], 'roles/compute.instanceAdmin.v1'),         # prender, apagar, clave SSH temporal
                ('cuenta', SA, 'roles/iam.serviceAccountUser'),              # SSH a una VM que corre con esa cuenta
                ('cuenta', SA_APP, 'roles/iam.serviceAccountTokenCreator'),  # firmar URLs sin clave
                ('proyecto', G['proyecto'], 'roles/compute.viewer')]         # gcloud compute ssh lee el proyecto


def _binding(accion: str, tipo: str, recurso: str, rol: str, chequear=True):
    m = f'--member=serviceAccount:{SA_APP}'
    comando = {'bucket': ('storage', 'buckets', f'{accion}-iam-policy-binding', recurso),
               'vm': ('compute', 'instances', f'{accion}-iam-policy-binding', recurso, f'--zone={G["zona"]}'),
               'cuenta': ('iam', 'service-accounts', f'{accion}-iam-policy-binding', recurso),
               'proyecto': ('projects', f'{accion}-iam-policy-binding', recurso, '--condition=None')}[tipo]
    return gc(*comando, m, f'--role={rol}', '--format=none', chequear=chequear)


ROL_BUILD = 'roles/run.builder'      # la cuenta que usa Cloud Build para compilar la imagen desde el código


def _cuenta_build() -> str:
    """`gcloud run deploy --source` compila con la cuenta de Compute por defecto del proyecto."""
    r = gc('projects', 'describe', G['proyecto'], '--format=value(projectNumber)', capturar=True, mostrar=False)
    return f'{r.stdout.strip()}-compute@developer.gserviceaccount.com'


def _binding_build(accion: str, chequear=True):
    return gc('projects', f'{accion}-iam-policy-binding', G['proyecto'], '--condition=None',
              f'--member=serviceAccount:{_cuenta_build()}', f'--role={ROL_BUILD}', '--format=none', chequear=chequear)


def _servicio_app() -> dict | None:
    r = gc('run', 'services', 'describe', G['app_servicio'], f'--region={G["region"]}', '--format=json',
           chequear=False, capturar=True, mostrar=False)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def _clave_actual(servicio: dict | None) -> str | None:
    for c in (servicio or {}).get('spec', {}).get('template', {}).get('spec', {}).get('containers', []):
        for v in c.get('env', []):
            if v.get('name') == 'CHURN_CLAVE':
                return v.get('value')
    return None


def _urls_app(servicio: dict) -> list[str]:
    urls = [servicio.get('status', {}).get('url')]
    urls += json.loads(servicio.get('metadata', {}).get('annotations', {}).get('run.googleapis.com/urls', '[]'))
    return sorted({u for u in urls if u})


def _archivo_temporal(contenido) -> str:
    f = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
    json.dump(contenido, f)
    f.close()
    return f.name


def deploy_app(a):
    """Despliega (o actualiza) la app en Cloud Run. La clave del link se conserva salvo --nueva-clave."""
    gc('services', 'enable', *APIS_APP)
    if not existe('iam', 'service-accounts', 'describe', SA_APP):
        gc('iam', 'service-accounts', 'create', G['app_cuenta'], '--display-name=App del pipeline de churn')
    if not existe('storage', 'buckets', 'describe', SUBIDAS):
        gc('storage', 'buckets', 'create', SUBIDAS, f'--location={G["region"]}', '--uniform-bucket-level-access',
           '--public-access-prevention')
    gc('storage', 'buckets', 'update', SUBIDAS, '--lifecycle-file=' + _archivo_temporal(
        {'rule': [{'action': {'type': 'Delete'}, 'condition': {'age': 1}}]}))
    for permiso in permisos_app():
        _binding('add', *permiso)
    _binding_build('add')
    clave = None if getattr(a, 'nueva_clave', False) else _clave_actual(_servicio_app())
    clave = clave or secrets.token_urlsafe(24)
    gc('run', 'deploy', G['app_servicio'], f'--source={RAIZ}', f'--region={G["region"]}',
       f'--service-account={SA_APP}', '--allow-unauthenticated', '--min-instances=0', '--max-instances=1',
       '--cpu=1', '--memory=2Gi', '--timeout=3600', '--no-cpu-throttling', '--concurrency=20',
       f'--set-env-vars=CHURN_CLAVE={clave}', '--quiet')
    servicio = _servicio_app() or {}
    urls = _urls_app(servicio)
    gc('storage', 'buckets', 'update', SUBIDAS, '--cors-file=' + _archivo_temporal(
        [{'origin': urls, 'method': ['PUT'], 'responseHeader': ['Content-Type'], 'maxAgeSeconds': 3600}]))
    salida('\nApp desplegada. Link para compartir (incluye la clave; no lo publiques):')
    salida(f'  {servicio.get("status", {}).get("url") or urls[0]}/?clave={clave}')


def _bucket_de_builds() -> list[str]:
    """Buckets que crea `gcloud run deploy --source` para el código (solo código: .gcloudignore saca datos/)."""
    r = gc('storage', 'buckets', 'list', '--format=value(name)', chequear=False, capturar=True, mostrar=False)
    nombres = r.stdout.split()
    return [f'gs://{n}' for n in nombres if n in (f'{G["proyecto"]}_cloudbuild',
                                                   f'run-sources-{G["proyecto"]}-{G["region"]}')]


def baja_app(a):
    """Borra todo lo creado para la app. No toca la VM (salvo las claves SSH de la app), ni los buckets de
    datos y del reporte (salvo los permisos de la app), ni ningún estado."""
    if not a.si:
        raise SystemExit('Esto borra el servicio de Cloud Run, la imagen, el bucket de subidas, la cuenta de la app '
                         'y sus permisos. Repetir con --si para confirmar.')
    gc('run', 'services', 'delete', G['app_servicio'], f'--region={G["region"]}', '--quiet', chequear=False)
    gc('artifacts', 'repositories', 'delete', 'cloud-run-source-deploy', f'--location={G["region"]}', '--quiet',
       chequear=False)
    for b in _bucket_de_builds():
        gc('storage', 'rm', '--recursive', b, chequear=False)
    for permiso in permisos_app():
        _binding('remove', *permiso, chequear=False)
    _binding_build('remove', chequear=False)
    gc('storage', 'rm', '--recursive', SUBIDAS, chequear=False)
    # claves SSH temporales que dejó la app en la VM (las de gcloud llevan la cuenta en "userName")
    r = gc('compute', 'instances', 'describe', G['vm'], f'--zone={G["zona"]}', '--format=json', capturar=True,
           chequear=False, mostrar=False)
    items = json.loads(r.stdout or '{}').get('metadata', {}).get('items', []) if r.returncode == 0 else []
    claves = next((i['value'] for i in items if i.get('key') == 'ssh-keys'), None)
    if claves is not None:
        quedan = [x for x in claves.splitlines() if SA_APP not in x]
        if len(quedan) != len(claves.splitlines()):
            ruta = tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf-8')
            ruta.write('\n'.join(quedan))
            ruta.close()
            gc('compute', 'instances', 'add-metadata', G['vm'], f'--zone={G["zona"]}',
               f'--metadata-from-file=ssh-keys={ruta.name}')
    gc('iam', 'service-accounts', 'delete', SA_APP, '--quiet', chequear=False)
    salida('App dada de baja. Las APIs quedan habilitadas (no tienen costo).')


# ----------------------------------------------------------------------------- copia del reporte en el repo

ARCHIVOS_REPORTE = ('reporte.html', 'series.csv', 'medicion.csv', 'curvas.csv', 'alertas.csv')


def ids_de_clientes(reg: dict | None) -> set[str]:
    """Todos los numero_de_cliente de las salidas de producción (para verificar que no se filtre ninguno)."""
    ids = set()
    for mes in (reg or {}).get('procesados', {}):
        texto = leer_texto_bucket(f'output/churn_{mes}.csv', False) or ''
        filas = texto.splitlines()
        if filas:
            i = filas[0].split(',').index('numero_de_cliente')
            ids.update(f.split(',')[i] for f in filas[1:] if f)
    return ids


def datos_de_clientes(carpeta: Path, ids: set[str]) -> list[str]:
    """Problemas que impiden publicar: una columna por cliente o cualquier número que sea un id real."""
    problemas = []
    for ruta in sorted(Path(carpeta).iterdir()):
        texto = ruta.read_text(encoding='utf-8')
        if ruta.suffix == '.csv' and 'numero_de_cliente' in texto.splitlines()[0].split(','):
            problemas.append(f'{ruta.name}: tiene la columna numero_de_cliente')
        encontrados = sorted(set(re.findall(r'(?<![\d.])\d{5,}(?![\d.])', texto)) & ids)
        if encontrados:
            problemas.append(f'{ruta.name}: {len(encontrados)} ids de clientes (p. ej. {encontrados[0]})')
    return problemas


def copiar_reporte_al_repo(_=None):
    """Copia el reporte de PRODUCCIÓN (raíz del bucket del reporte, nunca ensayo/) a docs/reporte/, solo si no
    tiene datos por cliente, con una línea arriba que dice que es una copia estática."""
    tmp = Path(tempfile.mkdtemp())
    for archivo in ARCHIVOS_REPORTE:
        gc('storage', 'cp', f'{REPORTE}/{archivo}', str(tmp / archivo))
    reg = registro(False) or {}
    problemas = datos_de_clientes(tmp, ids_de_clientes(reg))
    if problemas:
        raise SystemExit('No se copia: el reporte tiene datos por cliente:\n  ' + '\n  '.join(problemas))
    aviso = (f'<p style="padding:8px 12px;border:1px solid #d0d7de;border-radius:8px;background:#f6f8fa">'
             f'Copia estática al {time.strftime("%d/%m/%Y")}, último mes procesado {reg.get("ultimo_mes", "—")}. '
             f'El reporte vivo se actualiza en cada corrida.</p>')
    html = (tmp / 'reporte.html').read_text(encoding='utf-8')
    (tmp / 'reporte.html').write_text(html.replace('<body>', '<body>' + aviso, 1), encoding='utf-8', newline='\n')
    destino = RAIZ / 'docs' / 'reporte'
    destino.mkdir(parents=True, exist_ok=True)
    for archivo in ARCHIVOS_REPORTE:
        (destino / archivo).write_bytes((tmp / archivo).read_bytes().replace(b'\r\n', b'\n'))
    salida(f'Reporte de producción copiado a {destino} (último mes {reg.get("ultimo_mes")}); sin datos por cliente.')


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
            'borrar-ensayo': borrar_ensayo, 'publicar-clave-host': publicar_clave_host,
            'deploy-app': deploy_app, 'baja-app': baja_app,
            'copiar-reporte-al-repo': copiar_reporte_al_repo}
CON_ENSAYO = ('subir-input', 'correr', 'bajar-salida', 'link-reporte', 'estado')

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='comando', required=True)
    for nombre in COMANDOS:
        p = sub.add_parser(nombre)
        if nombre in CON_ENSAYO:
            p.add_argument('--ensayo', action='store_true', help='entorno de ensayo (prefijo ensayo/)')
        if nombre in ('crear-vm', 'baja-app'):
            p.add_argument('--si', action='store_true', help='confirma')
        if nombre == 'deploy-app':
            p.add_argument('--nueva-clave', action='store_true', help='genera otra clave para el link')
        if nombre == 'subir-input':
            p.add_argument('archivo')
        if nombre == 'bajar-salida':
            p.add_argument('mes')
        if nombre == 'compartir-reporte':
            p.add_argument('email')
    args = ap.parse_args()
    COMANDOS[args.comando](args)
