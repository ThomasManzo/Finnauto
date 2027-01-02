"""La puerta por donde una computadora del cliente (o de Finauto) le manda archivos a la plataforma.

La computadora manda un paquete con los mismos archivos que hoy deja en Drive y acá se importan con los comandos de siempre.
Cada computadora tiene su llave: sirve para un solo cliente y solo para los tipos de paquete que se le dieron. De la llave
se guarda la huella, no la llave: con lo que hay en la base nadie puede mandar nada.
"""
import hashlib
import io
import json
import logging
import re
import zipfile
from datetime import timedelta
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import models as m
from .auditoria import registrar
from .bajadas import candado_de
from .seguridad import ip_del_pedido

registro = logging.getLogger(__name__)
# Qué comando importa cada paquete y cómo recibe lo que llegó: la carpeta entera o el único archivo.
PAQUETES = {'csv': ('importar_csv', 'carpeta'), 'tango': ('importar_tango', 'carpeta'), 'bancos': ('importar_bancos', 'carpeta'),
            'planilla': ('importar_planilla', 'carpeta'), 'cargas': ('importar_cargas', 'archivo'),
            'cargado': ('cargado_a_mano', 'archivo')}
RANGOS = 'rangos.json'  # Con el Excel de cargas puede venir qué bloques viejos de Ventas hay que sumar: ["Hoja!A1:X20"].
EXTENSIONES = {'.csv', '.json', '.xlsx'}
MAXIMO, MAXIMO_ABIERTO, MAXIMO_ARCHIVOS = 30 * 2**20, 120 * 2**20, 100
MAXIMO_EXCEL, PARTES_EXCEL = 200 * 2**20, 1000  # Un Excel también es un paquete: esto es lo que ocupa al abrirlo.
MAXIMO_POR_DIA = 300 * 2**20  # De cada archivo distinto se guarda el original: sin tope, una llave perdida llena el disco.
RECHAZOS, VENTANA = 20, timedelta(minutes=15)
RESULTADO = re.compile(r'\[(ok|parcial|fallo)\]')


class Rechazado(Exception):
    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo, self.mensaje = codigo, mensaje


class Apagada(Rechazado):
    pass


def huella(llave):
    return hashlib.sha256(llave.encode()).hexdigest()


def quien_manda(request, codigo, tipo):
    """La llave tiene que ser de ese cliente y de ese tipo. Por qué se rechazó no se dice: ayudaría a quien prueba."""
    ip = ip_del_pedido(request)
    recientes = m.RegistroAcceso.objects.filter(accion='envio_rechazado', ip=ip, momento__gt=timezone.now() - VENTANA)
    if recientes.count() >= RECHAZOS:
        raise Rechazado(429, 'Demasiados intentos. Probá más tarde.')
    esquema, _, llave = request.headers.get('Authorization', '').partition(' ')
    encontrada = None
    if esquema == 'Bearer' and llave:
        encontrada = m.LlaveEnvio.objects.select_related('cliente').filter(
            huella=huella(llave), activa=True, cliente__activo=True, cliente__codigo=codigo).first()
    if encontrada is None or tipo not in encontrada.tipos or tipo not in PAQUETES:
        registrar('envio_rechazado', request=request, modelo='llaveenvio', independiente=True)
        raise Rechazado(401, 'Llave no válida para este envío.')
    return encontrada


def controlar_excel(datos):
    """Un Excel armado con mala intención ocupa poco cerrado y agota la memoria al abrirlo. Si está roto lo dice el importador, no esto."""
    try:
        partes = zipfile.ZipFile(io.BytesIO(datos)).infolist()
    except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError):
        return
    # El tamaño declarado alcanza: al leer, zipfile no entrega más que eso.
    if len(partes) > PARTES_EXCEL or sum(p.file_size for p in partes) > MAXIMO_EXCEL:
        raise Rechazado(413, 'Un Excel del paquete es demasiado grande.')


def abrir_paquete(contenido, carpeta):
    """Deja los archivos en la carpeta. Nada se escribe afuera de ella ni ocupa más de lo permitido, diga lo que diga el paquete."""
    try:
        paquete = zipfile.ZipFile(io.BytesIO(contenido))
        partes = paquete.infolist()
        if not partes or len(partes) > MAXIMO_ARCHIVOS:
            raise Rechazado(400, 'El paquete está vacío o trae demasiados archivos.')
        queda, vistos = MAXIMO_ABIERTO, set()
        for parte in partes:
            ruta = PurePosixPath(parte.filename)
            if (parte.is_dir() or ruta.is_absolute() or not 1 <= len(ruta.parts) <= 3 or ruta.suffix.lower() not in EXTENSIONES
                    or any(p.startswith('.') or re.search(r'[\\:\x00-\x1f]', p) for p in ruta.parts) or ruta in vistos):
                raise Rechazado(400, 'El paquete trae un archivo que no corresponde.')
            vistos.add(ruta)
            # Se corta por lo que sale de verdad, no por el tamaño que declara.
            with paquete.open(parte) as origen:
                datos = origen.read(queda + 1)
            if ruta.suffix.lower() == '.json' and len(datos) > MAXIMO:
                raise Rechazado(413, 'Una lista del paquete es demasiado grande.')  # Abierta ocupa muchas veces más.
            queda -= len(datos)
            if queda < 0:
                raise Rechazado(413, 'El paquete es demasiado grande.')
            controlar_excel(datos)  # Todos: un Excel puede venir con otro nombre y el importador lo abre igual.
            destino = Path(carpeta, *ruta.parts)
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(datos)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError):
        raise Rechazado(400, 'El paquete llegó roto. Volvé a mandarlo.') from None
    return [Path(carpeta, *r.parts) for r in sorted(vistos)]


def controlar_vigencia(llave, tipo):
    """Mientras llega o se importa un paquete la pueden apagar, cambiar o quitarle un tipo."""
    ahora = m.LlaveEnvio.objects.filter(pk=llave.pk, huella=llave.huella, activa=True, cliente__activo=True).first()
    if ahora is None or tipo not in ahora.tipos:
        raise Apagada(401, 'Llave no válida para este envío.')


class Salida(io.StringIO):
    """Cada comando escribe un renglón al terminar un archivo: antes de seguir con el próximo se mira si la llave sigue valiendo."""
    def __init__(self, revisar):
        super().__init__()
        self.revisar = revisar

    def write(self, texto):
        self.revisar()
        return super().write(texto)


def leer_rangos(archivos):
    if not archivos:
        return []
    try:
        if archivos[0].stat().st_size > 2**16:
            raise ValueError
        rangos = json.loads(archivos[0].read_text(encoding='utf-8'))
        if not isinstance(rangos, list) or len(archivos) > 1 or len(rangos) > 20 or not all(isinstance(r, str) and len(r) < 100 for r in rangos):
            raise ValueError
    except (ValueError, RecursionError):
        raise Rechazado(400, 'La lista de bloques no tiene la forma esperada.') from None
    return rangos


def importar(cliente, tipo, archivos, carpeta, revisar=lambda: None):
    """Corre el comando de siempre. Devuelve si salió todo bien y lo que dijo de cada archivo."""
    comando, recibe = PAQUETES[tipo]
    opciones = {}
    if tipo == 'cargas':
        opciones['rangos_mostrador'] = leer_rangos([a for a in archivos if a.name == RANGOS])
        archivos = [a for a in archivos if a.name != RANGOS]
    if recibe == 'archivo' and len(archivos) != 1:
        raise Rechazado(400, 'Este paquete tiene que traer un solo archivo.')
    salida = Salida(revisar)
    try:
        call_command(comando, '--cliente', cliente.codigo, f'--{recibe}', str(archivos[0] if recibe == 'archivo' else carpeta), stdout=salida, **opciones)
    except CommandError as error:
        return False, [str(error)]
    lineas = [l for l in salida.getvalue().splitlines() if l.strip()]
    estados = [e for l in lineas for e in RESULTADO.findall(l)[:1]]
    return bool(estados) and set(estados) == {'ok'}, lineas


@transaction.atomic
def anotar_contacto(llave, tipo, bien=None):
    # Se relee con candado: otro tipo pudo terminar mientras tanto.
    llave = m.LlaveEnvio.objects.select_for_update().get(pk=llave.pk)
    llave.contactos = llave.contactos | {tipo: timezone.now().isoformat()}
    if bien is not None:
        llave.con_problemas = sorted(set(llave.con_problemas) - {tipo} | (set() if bien else {tipo}))
    llave.save(update_fields=['contactos', 'con_problemas'])


def recibido_hoy(cliente_id):
    desde = timezone.now() - timedelta(days=1)
    return sum(d.get('bytes', 0) for d in m.RegistroAcceso.objects.filter(accion='envio_recibido', cliente_id=cliente_id, momento__gt=desde).values_list('detalle', flat=True))


def procesar(llave, tipo, contenido):
    if len(contenido) > MAXIMO:
        raise Rechazado(413, 'El paquete es demasiado grande.')
    if recibido_hoy(llave.cliente_id) + len(contenido) > MAXIMO_POR_DIA:
        raise Rechazado(429, 'Esta computadora ya mandó demasiado por hoy.')
    with TemporaryDirectory(prefix='finauto-recibir-') as carpeta:
        archivos = abrir_paquete(contenido, carpeta)
        controlar_vigencia(llave, tipo)
        return importar(llave.cliente, tipo, archivos, carpeta, lambda: controlar_vigencia(llave, tipo))


@csrf_exempt  # No entra una persona con su sesión: entra una computadora con su llave.
@never_cache
@require_POST
def recibir(request, codigo, tipo):
    try:
        llave = quien_manda(request, codigo, tipo)
    except Rechazado as error:
        return JsonResponse({'bien': False, 'mensaje': error.mensaje}, status=error.codigo)
    if request.headers.get('X-Finauto-Sin-Cambios') == '1':
        anotar_contacto(llave, tipo)
        return JsonResponse({'bien': True, 'lineas': []})
    try:
        contenido = request.read(MAXIMO + 1)
    except OSError:
        return JsonResponse({'bien': False, 'mensaje': 'El paquete no terminó de llegar.'}, status=400)
    with candado_de(f'finauto:recibir:{llave.cliente_id}') as tomado:
        if not tomado:
            return JsonResponse({'bien': False, 'mensaje': 'Ya se está recibiendo otro paquete de este cliente.'}, status=409)
        # El resultado se anota con el candado tomado: si no, el de un paquete viejo podría quedar arriba del nuevo.
        try:
            bien, lineas = procesar(llave, tipo, contenido)
            respuesta, codigo_http = {'bien': bien, 'lineas': lineas}, 200 if bien else 422
        except Apagada as error:
            return JsonResponse({'bien': False, 'mensaje': error.mensaje}, status=error.codigo)
        except Rechazado as error:
            respuesta, codigo_http = {'bien': False, 'mensaje': error.mensaje}, error.codigo
        except Exception as error:
            # El detalle puede traer datos del cliente: queda solo qué clase de error fue.
            registro.error('No se pudo importar un paquete recibido (%s).', type(error).__name__)
            respuesta, codigo_http = {'bien': False, 'mensaje': 'La plataforma no pudo importar el paquete.'}, 500
        anotar_contacto(llave, tipo, respuesta['bien'])
        guardado = 0 if codigo_http in (400, 413, 429) else len(contenido)
        registrar('envio_recibido', request=request, nombre_usuario=f'equipo: {llave.nombre}', cliente_id=llave.cliente_id,
                  modelo='llaveenvio', detalle={'tipo': tipo, 'bien': respuesta['bien'], 'bytes': guardado})
    return JsonResponse(respuesta, status=codigo_http)
