"""El respaldo diario en otro lugar que el servidor. Sirve cualquier almacenamiento que hable S3 (Cloudflare R2, por ejemplo).

Acá no hay forma de borrar un respaldo: cuánto se conservan se define en el almacenamiento, para que ni siquiera alguien con
acceso al servidor pueda eliminarlos.
"""
import base64
import hashlib
import hmac
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, time, timedelta, timezone as zona
from http.client import HTTPException
from pathlib import Path
from uuid import uuid4
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from django.conf import settings
from django.db import close_old_connections, connection
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import respaldo
from .auditoria import registrar
from .avisos import HORAS_SIN_BAJADA, SinRedireccion, hora
from .models import RegistroAcceso
from .respaldo import ErrorRespaldo

VARIABLES = ('FINAUTO_RESPALDO_URL', 'FINAUTO_RESPALDO_USUARIO', 'FINAUTO_RESPALDO_SECRETO')
NOMBRE = re.compile(r'finauto_\d{4}-\d{2}-\d{2}_\d{6}\.respaldo')
HORA_RESPALDO = time(3, 0)
REINTENTO = timedelta(hours=1)
VACIO = hashlib.sha256(b'').hexdigest()
BIEN, MAL = 'respaldo_afuera', 'respaldo_afuera_fallo'


def configurado():
    return all(os.environ.get(v, '').strip() for v in VARIABLES)


# --- Hablar con el almacenamiento -------------------------------------------------------------

@sensitive_variables()
def firmar(metodo, url, usuario, secreto, region, momento, contenido, otros=None):
    """La firma de Amazon (versión 4): prueba que conocemos la clave sin mandarla."""
    partes = urllib.parse.urlsplit(url)
    fecha = momento.strftime('%Y%m%dT%H%M%SZ')
    encabezados = {'host': partes.netloc, 'x-amz-content-sha256': contenido, 'x-amz-date': fecha, **(otros or {})}
    nombres = ';'.join(sorted(encabezados))
    consulta = '&'.join(sorted(partes.query.split('&'))) if partes.query else ''
    pedido = '\n'.join([metodo, partes.path or '/', consulta,
                        *(f'{n}:{encabezados[n]}' for n in sorted(encabezados)), '', nombres, contenido])
    alcance = f'{fecha[:8]}/{region}/s3/aws4_request'
    texto = '\n'.join(['AWS4-HMAC-SHA256', fecha, alcance, hashlib.sha256(pedido.encode()).hexdigest()])
    llave = ('AWS4' + secreto).encode()
    for parte in (fecha[:8], region, 's3', 'aws4_request'):
        llave = hmac.new(llave, parte.encode(), hashlib.sha256).digest()
    firma = hmac.new(llave, texto.encode(), hashlib.sha256).hexdigest()
    encabezados['Authorization'] = f'AWS4-HMAC-SHA256 Credential={usuario}/{alcance}, SignedHeaders={nombres}, Signature={firma}'
    return encabezados


@sensitive_variables()
def pedir(metodo, camino='', consulta=None, archivo=None, contenido=VACIO, largo=0, otros=None):
    if not configurado():
        raise ErrorRespaldo('Falta configurar el almacenamiento de los respaldos: ' + ', '.join(VARIABLES) + '.')
    base, usuario, secreto = (os.environ[v].strip() for v in VARIABLES)
    if not base.startswith('https://') and not settings.DEBUG:
        raise ErrorRespaldo('FINAUTO_RESPALDO_URL tiene que empezar con https://.')
    url = base.rstrip('/') + ('/' + camino if camino else '')
    if consulta:
        url += '?' + urllib.parse.urlencode(consulta, quote_via=urllib.parse.quote, safe='')
    encabezados = firmar(metodo, url, usuario, secreto, os.environ.get('FINAUTO_RESPALDO_REGION', '').strip() or 'auto',
                         datetime.now(zona.utc), contenido, otros)
    if archivo:
        encabezados.update({'Content-Length': str(largo), 'Content-Type': 'application/octet-stream'})
    try:
        return urllib.request.build_opener(SinRedireccion()).open(
            urllib.request.Request(url, data=archivo, headers=encabezados, method=metodo), timeout=120)
    except (OSError, HTTPException, ValueError) as error:
        # La respuesta puede repetir la dirección o el usuario; alcanza con el número.
        numero = getattr(error, 'code', None)
        fallo = ErrorRespaldo('El almacenamiento de respaldos no contestó bien%s.' % (f' (HTTP {numero})' if numero else ''))
        fallo.http = numero
        raise fallo from None


def huella_archivo(ruta, tipo='sha256'):
    with open(ruta, 'rb') as archivo:
        return hashlib.file_digest(archivo, tipo)


def subir(ruta):
    sha = huella_archivo(ruta).hexdigest()
    # Con esto, si dos suben el mismo nombre a la vez, el almacenamiento acepta uno solo y no pisa nada.
    # La segunda huella la exigen los almacenamientos que no dejan borrar por un tiempo.
    otros = {'if-none-match': '*', 'content-md5': base64.b64encode(huella_archivo(ruta, lambda: hashlib.md5(usedforsecurity=False)).digest()).decode()}
    try:
        with open(ruta, 'rb') as archivo, pedir('PUT', ruta.name, archivo=archivo, contenido=sha, largo=ruta.stat().st_size, otros=otros):
            return sha
    except ErrorRespaldo as error:
        if getattr(error, 'http', None) == 412:
            raise ErrorRespaldo('Ya hay un respaldo afuera con ese nombre. No se pisó.') from None
        raise


def bajar(nombre, destino):
    if not NOMBRE.fullmatch(nombre):
        raise ErrorRespaldo('Ese nombre no es de un respaldo de Finauto.')
    ruta = Path(destino) / nombre
    parcial = ruta.with_name(f'.{nombre}.{uuid4().hex}.parcial')
    try:
        with pedir('GET', nombre) as respuesta, open(os.open(parcial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as archivo:
            while bloque := respuesta.read(1024 * 1024):
                archivo.write(bloque)
        os.link(parcial, ruta)  # Falla si el nombre ya existe: nunca pisa ni borra un archivo anterior.
    except FileExistsError:
        raise ErrorRespaldo('Ese archivo ya está en la carpeta. No se pisó.') from None
    except (OSError, HTTPException):
        raise ErrorRespaldo('No se pudo bajar el respaldo completo.') from None
    except ErrorRespaldo as error:
        if getattr(error, 'http', None) == 404:
            raise ErrorRespaldo('Ese respaldo no está afuera.') from None
        raise
    finally:
        parcial.unlink(missing_ok=True)
    return ruta


def listar(prefijo='finauto_'):
    nombres, sigue = [], None
    while True:
        consulta = {'list-type': '2', 'prefix': prefijo, **({'continuation-token': sigue} if sigue else {})}
        with pedir('GET', consulta=consulta) as respuesta:
            try:
                raiz = ElementTree.fromstring(respuesta.read())
            except ElementTree.ParseError:
                raise ErrorRespaldo('El almacenamiento contestó una lista ilegible.') from None
        nombres += [n.text for n in raiz.iterfind('.//{*}Contents/{*}Key') if NOMBRE.fullmatch(n.text or '')]
        sigue = raiz.findtext('{*}NextContinuationToken')
        if not sigue:
            return sorted(nombres)


# --- El de todos los días ---------------------------------------------------------------------

def hacer():
    """Crear, probar que se recupera, subir y comprobar que llegó igual. Si algo falla no cuenta como hecho."""
    with TemporaryDirectory(prefix='finauto-respaldo-') as carpeta:
        ruta, inventario = respaldo.crear(connection.get_connection_params(), carpeta)
        if respaldo.probar(ruta)[1]:
            raise ErrorRespaldo('El respaldo no se pudo recuperar igual. No se subió.')
        sha = subir(ruta)
        vuelta = Path(carpeta) / 'vuelta'
        vuelta.mkdir(mode=0o700)
        if huella_archivo(bajar(ruta.name, vuelta)).hexdigest() != sha:
            raise ErrorRespaldo('El respaldo llegó distinto al almacenamiento.')
        # Después de perder el servidor nadie se acuerda del nombre: hay que poder encontrarlo en la lista.
        if ruta.name not in listar(ruta.name):
            raise ErrorRespaldo('El respaldo se guardó, pero no aparece en la lista del almacenamiento.')
        filas = sum(cantidad for cantidad, _ in inventario['tablas'].values())
        detalle = {'archivo': ruta.name, 'sha256': sha, 'bytes': ruta.stat().st_size}
        registrar(BIEN, filas=filas, detalle=dict(detalle, sello=sello(detalle)))
        return f'{ruta.name}, {filas} filas'


@sensitive_variables()
def sello(detalle):
    """Prueba que la constancia la dejó este programa, con la clave que hoy abre los respaldos. Quien solo entre a la base no la puede inventar."""
    respaldo.cifrador()  # Si falta la clave o está mal, lo dice.
    clave = os.environ['FINAUTO_CLAVE_RESPALDO'].strip().encode()
    texto = '|'.join(str(detalle.get(k, '')) for k in ('archivo', 'sha256', 'bytes'))
    return hmac.new(clave, b'constancia|' + texto.encode(), hashlib.sha256).hexdigest()


def constancias(accion, ahora):
    """Las del futuro no cuentan: un reloj mal puesto frenaría los respaldos y los avisos hasta esa fecha."""
    return RegistroAcceso.objects.filter(accion=accion, momento__lte=ahora).order_by('-momento')


def ultimo_bueno(ahora):
    """Cuándo se hizo la última copia que se comprobó afuera y se puede abrir con la clave de hoy. La fecha sale del nombre, que va sellado."""
    fechas = []
    for detalle in constancias(BIEN, ahora).values_list('detalle', flat=True)[:50]:
        try:
            if NOMBRE.fullmatch(detalle['archivo']) and hmac.compare_digest(detalle['sello'], sello(detalle)):
                fechas.append(timezone.make_aware(datetime.strptime(detalle['archivo'], 'finauto_%Y-%m-%d_%H%M%S.respaldo')))
        except (KeyError, TypeError, ValueError):
            continue
    return max((f for f in fechas if f <= ahora), default=None)


def diario(ahora):
    """Lo que corre la tanda. Devuelve un mensaje, o nada si no toca."""
    if not configurado():
        return None
    local, malo = timezone.localtime(ahora), constancias(MAL, ahora).values_list('momento', flat=True).first()
    try:
        bueno = ultimo_bueno(ahora)
    except ErrorRespaldo as error:
        return f'Respaldo del día: {error}'
    if local.time() < HORA_RESPALDO or (bueno and timezone.localdate(bueno) >= local.date()):
        return None
    if malo and ahora - malo < REINTENTO and (not bueno or malo > bueno):
        return None
    try:
        return 'Respaldo del día guardado afuera: ' + hacer() + '.'
    except ErrorRespaldo as error:
        motivo = str(error)
    except Exception as error:
        # Disco lleno, base cortada… Si siguiera de largo, la tanda terminaría acá y los avisos no saldrían. El texto puede traer datos: va solo el tipo.
        close_old_connections()
        motivo = f'No se pudo hacer ({type(error).__name__}).'
    registrar(MAL, detalle={'motivo': motivo})
    return f'Respaldo del día: {motivo}'


def problema(ahora):
    if not configurado():
        # En la Mac es normal. En un servidor, un disco roto se llevaría todo.
        return None if settings.DEBUG else 'El respaldo diario no está configurado.'
    try:
        bueno = ultimo_bueno(ahora)
    except ErrorRespaldo as error:
        return str(error)
    if not bueno:
        return 'Todavía no hay ningún respaldo bueno guardado afuera.'
    return f'El último respaldo bueno es del {hora(bueno)}.' if ahora - bueno > timedelta(hours=HORAS_SIN_BAJADA) else None
