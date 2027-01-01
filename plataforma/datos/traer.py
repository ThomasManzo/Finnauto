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

from . import models as m, planillas_google
from .bajadas import Fallo, candado_de
from .recepcion import EXTENSIONES, PAQUETES, RESULTADO

registro = logging.getLogger(__name__)
COMANDOS = {comando: recibe for comando, recibe in PAQUETES.values()}
FUENTE = 'carpetas'             # Con qué nombre se anota cómo estaba cada carpeta la última vez.
ESPERA = timedelta(hours=3)     # De cada versión se guarda el original: más seguido, la base crece sin que se note en los números.
REINTENTO = timedelta(hours=6)
QUIETO = 60                     # Segundos sin cambios para dar por terminado un archivo.
CLAVE = 'finauto:traer'
PLANILLA = 'planilla_google'     # Cómo se anota lo que pasó al renovar una planilla de Google.
ESPERA_BOTON = 1200             # Segundos que el botón espera a que termine otra pasada.


def leer_configuracion():
    return json.loads(Path(settings.ARCHIVOS_CLIENTES).expanduser().read_text(encoding='utf-8')) if settings.ARCHIVOS_CLIENTES else {'clientes': []}


def planillas(codigo):
    """Las planillas de Google de un cliente que se bajan antes de importar: [(número, dónde queda)]."""
    try:
        return [(p['planilla'], Path(p['archivo']).expanduser()) for c in leer_configuracion()['clientes'] if c['codigo'] == codigo for p in c.get('google', ())]
    except (OSError, ValueError, KeyError, TypeError):
        raise Fallo('No se pudo leer la lista de planillas de los clientes.') from None


def configuracion():
    """{código de cliente: [(comando, ruta, opciones)]}, o vacío si esta máquina no tiene carpetas para mirar."""
    try:
        datos = leer_configuracion()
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
        raise Fallo('Algún archivo no entró.')


def nombrar(comando, ruta, otros):
    return f"{comando} {sha256(json.dumps([str(ruta), otros]).encode()).hexdigest()[:12]}"


def traer_uno(cliente, comando, ruta, otros, forzar=False):
    """Devuelve qué pasó, o None si no había nada nuevo."""
    nombre = nombrar(comando, ruta, otros)
    antes, ahora = m.Guardado.objects.filter(cliente=cliente, fuente=FUENTE, nombre=nombre).first(), timezone.now()
    # Se guarda también qué salió mal: si no, lo que pasa en otro proceso no lo ve nadie.
    anotar = lambda huella, mal='': m.Guardado.objects.update_or_create(cliente=cliente, fuente=FUENTE, nombre=nombre, defaults=dict(sha256=huella, contenido=mal.encode()))
    try:
        huella, escribiendo = mirar(ruta)
    except (OSError, Fallo) as error:
        mensaje = str(error) if isinstance(error, Fallo) else 'No se puede leer la carpeta.'
        anotar('', mensaje)
        return False, mensaje
    mal = bool(antes) and bytes(antes.contenido) != b''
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
    try:
        if bien and mirar(ruta)[0] != huella:
            bien, mensaje = False, 'Los archivos cambiaron mientras se leían. Se leen de nuevo en la próxima.'
    except (OSError, Fallo):
        bien, mensaje = False, 'No se puede leer la carpeta.'
    anotar(huella, '' if bien else mensaje)
    return bien, mensaje


def renovar(cliente, forzar=False):
    """Baja las planillas de Google que cambiaron. Devuelve lo que falló. Sin permiso cargado no hace nada: queda la copia que haya."""
    mal, anotar = [], lambda nombre, mensaje: m.Guardado.objects.update_or_create(cliente=cliente, fuente=FUENTE, nombre=nombre, defaults=dict(sha256='', contenido=mensaje.encode()))
    try:
        lista = planillas(cliente.codigo) if planillas_google.hay_permiso() else ()
        anotar(PLANILLA, '')
    except Fallo as fallo:  # Lo mal anotado de un cliente no frena a los demás.
        anotar(PLANILLA, str(fallo))
        return [str(fallo)]
    for planilla, archivo in lista:
        nombre = nombrar(PLANILLA, archivo, planilla)
        antes = m.Guardado.objects.filter(cliente=cliente, fuente=FUENTE, nombre=nombre).first()
        if antes and not forzar and timezone.now() - antes.actualizado < ESPERA:
            continue
        mensaje = ''
        try:
            planillas_google.renovar(planillas_google.pase(), planilla, archivo)
        except Fallo as fallo:
            mensaje = str(fallo)
            mal.append(mensaje)
        anotar(nombre, mensaje)
    return mal


def problemas(cliente):
    """Lo que no se pudo traer la última vez: [(de qué, qué pasó)]."""
    from .computadoras import TIPOS
    de = {PLANILLA: 'Planilla de Google', **{comando: TIPOS[tipo] for tipo, (comando, _) in PAQUETES.items()}}
    nombres = [nombrar(*paso) for paso in configuracion().get(cliente.codigo, ())]
    try:
        nombres += [nombrar(PLANILLA, archivo, planilla) for planilla, archivo in planillas(cliente.codigo)]
    except Fallo:
        nombres.append(PLANILLA)
    return [(de.get(nombre.split()[0], ''), bytes(texto).decode()) for nombre, texto in m.Guardado.objects.filter(cliente=cliente, fuente=FUENTE, nombre__in=nombres).exclude(contenido=b'').order_by('nombre').values_list('nombre', 'contenido')]


def traer(escribir, codigo=None, forzar=False):
    """Una pasada por todas las carpetas, o por las de un cliente. Si ya hay otra trabajando, se retira."""
    with candado_de(CLAVE, ESPERA_BOTON if forzar else 0) as tomado:
        if not tomado:
            escribir('Ya se están trayendo los archivos.')
            return not forzar  # La pasada de cada rato puede saltearse; lo que pidió una persona, no.
        todo = True
        for cual, pasos in configuracion().items():
            cliente = m.Cliente.objects.filter(codigo=cual, activo=True).first()
            if cliente is None or codigo and cual != codigo:
                continue
            for mensaje in renovar(cliente, forzar):
                todo = False
                escribir(f'{cual} · planilla de Google: {mensaje}')
            for comando, ruta, otros in pasos:
                if resultado := traer_uno(cliente, comando, ruta, otros, forzar):
                    todo = todo and resultado[0]
                    escribir(f'{cual} · {comando}: {resultado[1]}')
            try:
                from .seguimiento import fotografiar  # Esa pantalla usa casi todo lo demás.
                fotografiar(cliente, timezone.localdate())
            except Exception as error:  # Sin la foto de un día solo falta una comparación.
                registro.error('No se pudo guardar la foto de la caja (%s).', type(error).__name__)
                close_old_connections()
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
