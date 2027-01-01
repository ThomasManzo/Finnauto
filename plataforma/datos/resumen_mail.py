"""El resumen de la mañana: un mail por persona con lo que hay para resolver en cada empresa. Apagado mientras FINAUTO_RESUMEN_PARA esté vacío.

Va sin importes: el mail pasa por servidores que no son nuestros. La plata se mira en la plataforma.
"""
from datetime import time

from django.conf import settings
from django.utils import timezone
from django.utils.html import strip_tags

from . import models as m
from .auditoria import registrar
from .avisos import mandar_mail

HORA = time(7, 30)
ENVIADO = 'resumen_enviado'
MAXIMO = 8


def de_una(cliente):
    from .inicio import pantalla_inicio
    r = pantalla_inicio(cliente, interno=False)
    avisos = [*r['avisos'], *r['avisos_resto']]
    renglones = [f"- {a['chip']}: {' '.join(strip_tags(str(a['bajada'])).split())}" for a in avisos[:MAXIMO]]
    if len(avisos) > MAXIMO:
        renglones.append(f'- Y {len(avisos) - MAXIMO} más.')
    return [cliente.nombre, *(renglones or ['- Nada para resolver.']), '']


def mandar(ahora):
    """Uno por día y por persona. Si uno no sale, se vuelve a intentar en la próxima tanda. Devuelve el mensaje y si anduvo."""
    local, para = timezone.localtime(ahora), list(dict.fromkeys(settings.FINAUTO_RESUMEN_PARA))
    if not para or not settings.EMAIL_HOST or local.time() < HORA:
        return '', True
    dia = local.date().isoformat()
    ya = {d.get('para') for d in m.RegistroAcceso.objects.filter(accion=ENVIADO, detalle__dia=dia).values_list('detalle', flat=True)}
    faltan = [p for p in para if p not in ya]
    if not faltan:
        return '', True
    texto = '\n'.join([linea for c in m.Cliente.objects.filter(activo=True).order_by('nombre') for linea in de_una(c)] + ['El detalle y los importes están en la plataforma, en Inicio.'])
    salieron = 0
    for persona in faltan:
        if mandar_mail(f'Finauto: para hoy, {local:%d/%m}', texto, [persona]):
            registrar(ENVIADO, detalle=dict(dia=dia, para=persona))
            salieron += 1
    return f'Resumen del día: {salieron} de {len(faltan)} mails enviados.', salieron == len(faltan)
