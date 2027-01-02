"""El resumen de la mañana: un mail por persona con lo que hay para resolver en cada empresa. Apagado mientras FINAUTO_RESUMEN_PARA esté vacío.

Va sin importes: el mail pasa por servidores que no son nuestros. La plata se mira en la plataforma.
"""
import smtplib
from collections import Counter
from datetime import time
from email.errors import MessageError

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.db import connection, transaction
from django.utils import timezone

from . import models as m
from .auditoria import registrar

HORA = time(7, 30)
ENVIADO = 'resumen_enviado'
RECHAZADO = 'resumen_rechazado'


def de_una(cliente):
    from .inicio import pantalla_inicio
    r = pantalla_inicio(cliente, interno=False)
    avisos = [*r['avisos'], *r['avisos_resto']]
    # Solo la etiqueta, que la pone la plataforma, y cuántos: un nombre escrito por alguien puede traer un importe.
    renglones = [f'- {que}' + f' ({n})' * (n > 1) for que, n in Counter(a['chip'] for a in avisos).items()]
    return [cliente.nombre, *(renglones or ['- Nada para resolver.']), '']


def intentar(asunto, texto, persona):
    """True si salió, False si seguro que no, None si se cortó con el mail ya en viaje: ese pudo haber llegado y no se repite."""
    conexion = get_connection()
    try:
        conexion.open()
        mail = EmailMessage(asunto, texto, to=[persona], connection=conexion)
        mail.message()
    except (smtplib.SMTPException, OSError, MessageError, ValueError):
        return False
    try:
        return bool(mail.send())
    except (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused):  # El servidor contestó que no.
        return False
    except (smtplib.SMTPException, OSError):
        return None
    finally:
        conexion.close()


def ya_salio(dia, persona):
    veces = lambda accion: m.RegistroAcceso.objects.filter(accion=accion, detalle__dia=dia, detalle__para=persona).count()
    return veces(ENVIADO) > veces(RECHAZADO)


def reservar(dia, persona):
    """Lo anota como mandado, si no estaba. De a uno: dos tandas a la vez no pueden mandar el mismo."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('finauto:resumen', 0))")
        if ya_salio(dia, persona):
            return False
        registrar(ENVIADO, detalle=dict(dia=dia, para=persona))
        return True


def mandar(ahora):
    """Uno por día y por persona. Se anota antes de mandarlo: si se corta en el medio, ese día no llega, pero no llega dos veces. Si el correo lo rechaza, se vuelve a
    intentar en la próxima tanda. Devuelve el mensaje y si anduvo."""
    local, para = timezone.localtime(ahora), list(dict.fromkeys(settings.FINAUTO_RESUMEN_PARA))
    if not para or not settings.EMAIL_HOST or local.time() < HORA:
        return '', True
    dia = local.date().isoformat()
    if all(ya_salio(dia, p) for p in para):
        return '', True
    # Primero se arma: si fallara después de anotarlo, ese día no le llegaría a nadie.
    texto = '\n'.join([linea for c in m.Cliente.objects.filter(activo=True).order_by('nombre') for linea in de_una(c)] + ['El detalle y los importes están en la plataforma, en Inicio.'])
    faltan = [p for p in para if reservar(dia, p)]
    if not faltan:
        return '', True
    salieron = 0
    for persona in faltan:
        salio = intentar(f'Finauto: para hoy, {local:%d/%m}', texto, persona)
        if salio:
            salieron += 1
        elif salio is False:
            registrar(RECHAZADO, detalle=dict(dia=dia, para=persona))
    return f'Resumen del día: {salieron} de {len(faltan)} mails enviados.', salieron == len(faltan)
