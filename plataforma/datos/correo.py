"""Las facturas que llegan por mail: cada cliente tiene su dirección y lo que llega espera en «Por mail» hasta que una persona lo confirma.

El mail lo recibe Cloudflare (`correo/trabajador.js`) y lo manda entero a `/recibir-mail/`. La dirección lleva un código al azar: quien la conoce puede
dejar una factura en la bandeja y nada más. De quién dice ser el mail no se comprueba, y por eso nada entra solo en los números.
"""
import email
import hashlib
import json
import logging
import re
import secrets
from datetime import timedelta
from email import policy

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import models as m
from .auditoria import registrar
from .gestion import FIRMAS, MEGAS, Gestion, adjuntos, limpiar_nombre
from .lectura import leer_comprobante, misma_factura

registro = logging.getLogger(__name__)
LETRAS = 'abcdefghjkmnpqrstuvwxyz23456789'  # Sin las que se confunden al dictarla.
LARGO = 12
MAXIMO = 26 * 2**20       # Cloudflare corta en 25 MB.
PARTES, ARCHIVOS = 200, 20
RENGLONES, CORTES = 1_200_000, 20_000  # Se cuentan antes de abrirlo: abierto, un mail hecho de pedacitos ocupa muchas veces más. Uno de 25 MB tiene unos 700.000.
POR_DIA, EN_ESPERA = 200, 300  # Si la dirección cae en malas manos, no puede llenar la base.
IMAGEN_MINIMA = 40 * 1024  # Los logos de las firmas también vienen como imágenes: pesan menos que la foto de una factura.
DIAS_DESCARTADAS, DIAS_CODIGO = 60, 2
ESPERA, CARGADA, DESCARTADA = m.Recibida.Estado.ESPERA, m.Recibida.Estado.CARGADA, m.Recibida.Estado.DESCARTADA


def direccion(buzon):
    usuario, dominio = settings.FINAUTO_MAIL_FACTURAS.split('@')
    return f'{usuario}+{buzon.codigo}@{dominio}'


def codigo_de(para):
    """El código de «facturas+código@dominio». Vacío si no es una dirección nuestra."""
    usuario, dominio = settings.FINAUTO_MAIL_FACTURAS.split('@')
    x = re.fullmatch(rf'{re.escape(usuario)}\+([a-z0-9]{{{LARGO}}})@{re.escape(dominio)}', (para or '').strip().lower())
    return x[1] if x else ''


# --- Lo que llega ---------------------------------------------------------------------------------

class Rechazado(Exception):
    """El mail vuelve a quien lo mandó, con el motivo."""


class Apagado(Exception):
    pass


def texto_de(mensaje, campo, largo):
    try:
        return ' '.join(''.join(c if c.isprintable() else ' ' for c in str(mensaje.get(campo) or '')).split())[:largo]
    except Exception:  # Un encabezado mal armado no puede frenar la factura.
        return ''


def archivos_de(mensaje):
    """Las facturas del mail, también las de un mail reenviado como adjunto. Se mira el contenido, no el nombre ni lo que el mail dice que es."""
    encontrados = {}
    for n, parte in enumerate(mensaje.walk()):
        if n >= PARTES:
            raise Rechazado('El mail trae demasiadas partes.')
        if parte.is_multipart():
            continue
        try:
            contenido = parte.get_payload(decode=True) or b''
        except (ValueError, LookupError, AssertionError):
            continue
        tipo = next((t for firma, t in FIRMAS if contenido.startswith(firma)), None)
        if tipo is None or tipo != 'application/pdf' and len(contenido) < IMAGEN_MINIMA:
            continue
        if len(contenido) > MEGAS * 2**20:
            raise Rechazado(f'Un archivo pesa más de {MEGAS} MB. Mandalo más liviano.')  # El mail entero: si entrara solo el resto, nadie se enteraría.
        try:
            nombre = parte.get_filename() or ''
        except Exception:
            nombre = ''
        encontrados.setdefault(hashlib.sha256(contenido).hexdigest(), dict(nombre=limpiar_nombre(nombre, 'factura'), tipo=tipo, contenido=contenido))
    if len(encontrados) > ARCHIVOS:
        raise Rechazado(f'El mail trae más de {ARCHIVOS} archivos. Mandalos en varios mails.')
    if not encontrados:
        raise Rechazado('El mail no trae ninguna factura adjunta en PDF, JPG o PNG.')
    return encontrados


def codigo_de_gmail(mensaje):
    """Para reenviar solo, Gmail manda antes un número a la dirección nueva y la persona lo tiene que escribir en su cuenta."""
    x = re.search(r'\(#(\d{6,12})\)', texto_de(mensaje, 'Subject', 300))
    return x[1] if x and re.search(r'forwarding-noreply@google\.com>?$', texto_de(mensaje, 'From', 300)) else ''


def ya_cargada(recibida):
    """Si esa factura ya está en otro archivo: el mismo, o la misma factura en otro."""
    suyos = adjuntos(recibida.cliente).exclude(origen='Compra')
    misma = misma_factura(recibida.leido)
    return suyos.filter(sha256=recibida.sha256).exists() or bool(misma) and suyos.filter(**misma).exists()


@transaction.atomic
def guardar(buzon, mensaje):
    """Cuántas quedaron en la bandeja. Un archivo que ya está esperando no se repite."""
    cliente = m.Cliente.objects.select_for_update().get(pk=buzon.cliente_id)
    if not cliente.activo or not m.Buzon.objects.filter(pk=buzon.pk, activo=True).exists():
        raise Apagado  # La apagaron mientras el mail terminaba de llegar.
    if codigo := codigo_de_gmail(mensaje):
        m.Buzon.objects.filter(pk=buzon.pk).update(codigo_gmail=codigo, codigo_llego=timezone.now())
        return 0
    archivos, ahora = archivos_de(mensaje), timezone.now()
    suyas = m.Recibida.objects.filter(cliente=cliente)
    suyas.filter(estado=DESCARTADA, resuelto_en__lt=ahora - timedelta(days=DIAS_DESCARTADAS)).delete()
    if suyas.filter(estado=ESPERA).count() + len(archivos) > EN_ESPERA or suyas.filter(llego__gt=ahora - timedelta(days=1)).count() + len(archivos) > POR_DIA:
        raise OverflowError
    datos, nuevas = dict(de=texto_de(mensaje, 'From', 200), asunto=texto_de(mensaje, 'Subject', 200), llego=ahora, estado=ESPERA, resuelto_en=None, resuelto_por=None), 0
    for huella, archivo in archivos.items():
        antes = suyas.filter(sha256=huella).first()
        # Una ya cargada vuelve solo si después quitaron ese comprobante; una descartada vuelve: la mandaron de nuevo.
        if antes and (antes.estado == ESPERA or antes.estado == CARGADA and ya_cargada(antes)):
            continue
        m.Recibida.objects.update_or_create(cliente=cliente, sha256=huella, defaults=dict(datos, **archivo, **({} if antes else dict(leido={}, leido_en=None))))
        nuevas += 1
    return nuevas


@csrf_exempt  # No entra una persona con su sesión: entra un mail. Lo que vale es el código de la dirección.
@never_cache
@require_POST
def recibir_mail(request):
    """400 y 404: el mail vuelve a quien lo mandó, con el motivo. Cualquier otra cosa que no sea 200: se reintenta más tarde."""
    codigo = codigo_de(request.headers.get('X-Finauto-Para')) if settings.FINAUTO_MAIL_FACTURAS else ''
    buzon = m.Buzon.objects.filter(codigo=codigo, activo=True, cliente__activo=True).first() if codigo else None
    if buzon is None:
        return JsonResponse({'motivo': 'Esa dirección no existe.'}, status=404)
    try:
        contenido = request.read(MAXIMO + 1)
    except OSError:
        return JsonResponse({'motivo': 'El mail no terminó de llegar.'}, status=503)
    try:
        if len(contenido) > MAXIMO or contenido.count(b'\n') + contenido.count(b'\r') > RENGLONES or contenido.count(b'\n--') > CORTES:
            raise Rechazado('El mail es demasiado grande.')
        try:
            mensaje = email.message_from_bytes(contenido, policy=policy.default)
            nuevas = guardar(buzon, mensaje)
        except RecursionError:
            raise Rechazado('El mail no se pudo leer.') from None
    except Apagado:
        return JsonResponse({'motivo': 'Esa dirección no existe.'}, status=404)
    except Rechazado as error:
        return JsonResponse({'motivo': str(error)}, status=400)
    except OverflowError:
        return JsonResponse({'motivo': 'Hay demasiadas facturas esperando.'}, status=429)
    except Exception as error:  # El detalle puede traer datos del cliente: queda solo qué clase de error fue.
        registro.error('No se pudo guardar un mail recibido (%s).', type(error).__name__)
        return JsonResponse({'motivo': 'No se pudo guardar.'}, status=503)
    registrar('mail_recibido', request=request, nombre_usuario='mail', cliente_id=buzon.cliente_id, modelo='recibida', filas=nuevas, detalle={'bytes': len(contenido)})
    return JsonResponse({'nuevas': nuevas})


def leer(recibida):
    """Se abre aparte y una sola vez. La tanda adelanta la lectura; si alguien entra antes, se lee en el momento."""
    if recibida.leido_en is None:
        recibida.leido, recibida.leido_en = leer_comprobante(recibida.cliente, bytes(recibida.contenido), recibida.tipo), timezone.now()
        # Solo estos dos campos: mientras se leía, la pudieron cargar o descartar.
        m.Recibida.objects.filter(pk=recibida.pk).update(leido=recibida.leido, leido_en=recibida.leido_en)
    return recibida


def leer_pendientes(cuantas=20):
    faltan = m.Recibida.objects.filter(estado=ESPERA, leido_en=None, cliente__activo=True).select_related('cliente').order_by('pk')[:cuantas]
    return len([leer(r) for r in faltan])


# --- Lo que hace una persona ------------------------------------------------------------------------

def en_espera(cliente):
    return m.Recibida.objects.filter(cliente=cliente, estado=ESPERA).defer('contenido').order_by('-llego', '-pk')


def buzon_de(cliente):
    return m.Buzon.objects.filter(cliente=cliente, activo=True).first()


class Bandeja(Gestion):
    def crear(self):
        """La dirección del cliente. Si ya tenía una, deja de andar: sirve también para cambiarla."""
        with transaction.atomic():
            self._trabar()
            if viejo := buzon_de(self.cliente):
                viejo.activo = False
                self.acceso.guardar(viejo)
            return self._guardar(m.Buzon, codigo=''.join(secrets.choice(LETRAS) for _ in range(LARGO)))

    @transaction.atomic
    def apagar(self):
        self._trabar()
        if buzon := buzon_de(self.cliente):
            buzon.activo = False
            self.acceso.guardar(buzon)

    def una(self, pk, estado=ESPERA):
        return m.Recibida.objects.filter(cliente=self.cliente, pk=pk, estado=estado).first() if str(pk or '').isdigit() else None

    def _pasar(self, pk, desde, hasta):
        self._trabar()
        recibida = self.una(pk, desde)
        if recibida is None:
            raise ValidationError('Alguien ya resolvió esa factura.')
        recibida.estado, recibida.resuelto_en, recibida.resuelto_por = hasta, None if hasta == ESPERA else timezone.now(), None if hasta == ESPERA else self.acceso.usuario
        return self.acceso.guardar(recibida)

    @transaction.atomic
    def descartar(self, pk):
        return self._pasar(pk, ESPERA, DESCARTADA)

    @transaction.atomic
    def recuperar(self, pk):
        return self._pasar(pk, DESCARTADA, ESPERA)

    @transaction.atomic
    def cargada(self, pk):
        recibida = self._pasar(pk, ESPERA, CARGADA)
        m.Recibida.objects.filter(pk=recibida.pk).update(contenido=b'')  # Desde acá el archivo es el del comprobante: no se guarda dos veces.
        return recibida

    def borrador_de(self, recibida):
        """El archivo, como si la persona lo acabara de subir: desde acá sigue el camino de siempre."""
        return self._guardar(m.Adjunto, nombre=recibida.nombre, tipo=recibida.tipo, sha256=recibida.sha256, contenido=bytes(recibida.contenido), leido=recibida.leido)
