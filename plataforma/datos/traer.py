"""En la Mac, la plataforma toma sola los archivos que cada cliente ya deja en su carpeta. Solo los lee.

Importa con los comandos de siempre y sus frenos: lo repetido no cambia nada y un archivo con errores no pisa lo último bueno.
En el servidor no hay carpetas que mirar: ahí los archivos llegan con `herramientas/enviar.py`.
"""
import io
import json
import logging
import subprocess
import sys
import time
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections, connection
from django.utils import timezone

from . import models as m
from .bajadas import Fallo, candado_de
from .recepcion import EXTENSIONES, PAQUETES, RESULTADO

registro = logging.getLogger(__name__)
COMANDOS = {comando: recibe for comando, recibe in PAQUETES.values()}
FUENTE = 'carpetas'             # Con qué nombre se anota cómo estaba cada carpeta la última vez.
ESPERA = timedelta(hours=3)     # De cada versión se guarda el original: más seguido, la base crece sin que se note en los números.
REINTENTO = timedelta(hours=6)
QUIETO = 60                     # Segundos sin cambios para dar por terminado un archivo.
CLAVE = 'finauto:traer'


def configuracion():
    """{código de cliente: [(comando, ruta, opciones)]}, o vacío si esta máquina no tiene carpetas para mirar."""
    if not settings.ARCHIVOS_CLIENTES:
        return {}
    try:
        datos = json.loads(Path(settings.ARCHIVOS_CLIENTES).expanduser().read_text(encoding='utf-8'))
        pasos = {c['codigo']: [(comando, Path(ruta).expanduser(), otros) for comando, ruta, *otros in c['pasos']] for c in datos['clientes']}
    except (OSError, ValueError, KeyError, TypeError):
        raise Fallo('No se pudo leer la lista de carpetas de los clientes.') from None
    if any(comando not in COMANDOS for lista in pasos.values() for comando, _, _ in lista):
        raise Fallo('La lista de carpetas pide un comando que no existe.')
    return pasos


def mirar(ruta):
    """Una huella de los archivos (nombre, tamaño y hora) sin abrirlos, y si alguno todavía se está escribiendo."""
    archivos = [ruta] if ruta.is_file() else [a for patron in ('*', '*/*') for a in ruta.glob(patron) if a.suffix.lower() in EXTENSIONES and a.name[0] not in '.~']
    vistos = sorted((str(a.relative_to(ruta.parent)), e.st_size, e.st_mtime_ns) for a in archivos for e in [a.stat()])
    if not vistos:
        raise Fallo('No hay archivos en la carpeta.')
    return sha256(json.dumps(vistos).encode()).hexdigest(), time.time() - max(t for _, _, t in vistos) / 1e9 < QUIETO


def importar(cliente, comando, ruta, otros):
    salida = io.StringIO()
    call_command(comando, '--cliente', cliente.codigo, f'--{COMANDOS[comando]}', str(ruta), *otros, stdout=salida)
    estados = [e for l in salida.getvalue().splitlines() for e in RESULTADO.findall(l)[:1]]
    if not estados or set(estados) != {'ok'}:
        raise Fallo('Algún archivo no entró. Se ve en Conexiones.')


def traer_uno(cliente, comando, ruta, otros, forzar=False):
    """Devuelve qué pasó, o None si no había nada nuevo."""
    nombre = f"{comando} {sha256(json.dumps([str(ruta), otros]).encode()).hexdigest()[:12]}"
    antes, ahora = m.Guardado.objects.filter(cliente=cliente, fuente=FUENTE, nombre=nombre).first(), timezone.now()
    try:
        huella, escribiendo = mirar(ruta)
    except OSError:
        return False, 'No se puede leer la carpeta.'
    except Fallo as fallo:
        return False, str(fallo)
    mal = bool(antes) and bytes(antes.contenido) == b'mal'
    if antes and antes.sha256 == huella and not (mal and (forzar or ahora - antes.actualizado > REINTENTO)):
        return None
    if escribiendo or antes and not mal and not forzar and ahora - antes.actualizado < ESPERA:
        return None
    try:
        importar(cliente, comando, ruta, otros)
        bien, mensaje = True, 'Al día.'
    except (Fallo, CommandError) as error:
        bien, mensaje = False, str(error)
    except Exception as error:  # El detalle puede traer datos del cliente: queda solo qué clase de error fue.
        registro.error('No se pudo importar una carpeta (%s).', type(error).__name__)
        close_old_connections()
        bien, mensaje = False, 'No se pudo importar.'
    m.Guardado.objects.update_or_create(cliente=cliente, fuente=FUENTE, nombre=nombre, defaults=dict(sha256=huella, contenido=b'' if bien else b'mal'))
    return bien, mensaje


def traer(escribir, codigo=None, forzar=False):
    """Una pasada por todas las carpetas, o por las de un cliente. Si ya hay otra trabajando, se retira."""
    with candado_de(CLAVE, 60 if forzar else 0) as tomado:
        if not tomado:
            escribir('Ya se están trayendo los archivos.')
            return True
        todo = True
        for cual, pasos in configuracion().items():
            cliente = m.Cliente.objects.filter(codigo=cual, activo=True).first()
            if cliente is None or codigo and cual != codigo:
                continue
            for comando, ruta, otros in pasos:
                if resultado := traer_uno(cliente, comando, ruta, otros, forzar):
                    todo = todo and resultado[0]
                    escribir(f'{cual} · {comando}: {resultado[1]}')
        return todo


def se_puede(cliente):
    try:
        return cliente.codigo in configuracion()
    except Fallo:
        return False


def trayendo():
    """Si hay una pasada en curso. Solo mira, sin tomar el candado."""
    with connection.cursor() as cursor:
        cursor.execute("""SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted AND objsubid = 1
            AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
            AND (classid::bigint << 32 | objid::bigint) = hashtextextended(%s, 0))""", [CLAVE])
        return cursor.fetchone()[0]


def traer_ya(cliente):
    """Arranca en otro proceso: la página no espera."""
    subprocess.Popen([sys.executable, 'manage.py', 'traer', '--cliente', cliente.codigo, '--ahora'], cwd=Path(__file__).parents[1],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
