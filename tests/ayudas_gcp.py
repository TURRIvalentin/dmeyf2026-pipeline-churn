"""gcloud falso para los tests de infra/gcp.py y de la app: anota cada comando y no se conecta a nada."""
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
if 'gcp' not in sys.modules:                       # el mismo módulo que usa app/operacion.py
    _spec = importlib.util.spec_from_file_location('gcp', RAIZ / 'infra' / 'gcp.py')
    sys.modules['gcp'] = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(sys.modules['gcp'])
gcp = sys.modules['gcp']

ENSAYO_DATOS, ENSAYO_REPORTE = f'{gcp.BUCKET}/ensayo/', f'{gcp.REPORTE}/ensayo/'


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


class GcloudFalso:
    """Reemplaza gcp.gc y gcp.ssh. `registros`: lo que devuelve cada lectura sucesiva de registro.json."""

    def __init__(self, estado_vm='TERMINATED', registros=None, resumen=None, textos=None, servicio=None,
                 instancia=None, existe=True, registro_produccion=None):
        self.gc_cmds, self.ssh_cmds = [], []
        self.estado = estado_vm
        self.registros = list(registros or [{'ultimo_mes': 202006, 'procesados': {}, 'rechazos': {}}])
        self.resumen = resumen
        self.textos = textos or {}          # final de la ruta -> contenido (p. ej. 'reporte/series.csv')
        self.servicio = servicio            # JSON de `gcloud run services describe`
        self.instancia = instancia          # JSON de `gcloud compute instances describe --format=json`
        self.existe = existe                # lo que devuelven los describe de cuentas y buckets
        self.registro_produccion = registro_produccion   # si se da, el de producción difiere del de ensayo

    def gc(self, *args, **_):
        args = list(args)
        self.gc_cmds.append(args)
        salida = ''
        if args[:3] == ['compute', 'instances', 'start']:
            self.estado = 'RUNNING'
        elif args[:3] == ['compute', 'instances', 'stop']:
            self.estado = 'TERMINATED'
        elif args[:3] == ['compute', 'instances', 'describe'] and '--format=json' in args:
            salida = json.dumps(self.instancia or {})
        elif args[:3] == ['compute', 'instances', 'describe']:
            salida = self.estado
        elif args[:3] == ['run', 'services', 'describe']:
            if self.servicio is None:
                return SimpleNamespace(returncode=1, stdout='', stderr='no existe')
            salida = json.dumps(self.servicio)
        elif args[1:3] in (['service-accounts', 'describe'], ['buckets', 'describe']) and not self.existe:
            return SimpleNamespace(returncode=1, stdout='', stderr='no existe')
        elif args[:2] == ['projects', 'describe']:
            salida = '123456789\n'
        elif args[:2] == ['storage', 'sign-url']:
            salida = 'https://storage.googleapis.com/firmada?X-Goog-Signature=abc\n'
        elif (args[:2] == ['storage', 'cat'] and args[2].endswith('registro.json') and self.registro_produccion
              and '/ensayo/' not in args[2]):
            salida = json.dumps(self.registro_produccion)
        elif args[:2] == ['storage', 'cat'] and args[2].endswith('registro.json'):
            salida = json.dumps(self.registros[0] if len(self.registros) == 1 else self.registros.pop(0))
        elif args[:2] == ['storage', 'cat'] and any(args[2].endswith(k) for k in self.textos):
            salida = next(v for k, v in self.textos.items() if args[2].endswith(k))
        elif args[:2] == ['storage', 'cat'] and args[2].endswith('resumen.json') and self.resumen:
            salida = json.dumps(self.resumen)
        elif args[:3] == ['compute', 'instances', 'get-guest-attributes']:
            salida = '[]'
        return SimpleNamespace(returncode=0, stdout=salida, stderr='')

    def ssh(self, comando, **_):
        self.ssh_cmds.append(comando)
        return SimpleNamespace(returncode=0)

    def instalar(self, monkeypatch):
        monkeypatch.setattr(gcp, 'gc', self.gc)
        monkeypatch.setattr(gcp, 'ssh', self.ssh)
        return self
