"""Qué está fallando, a quién se le avisa y la señal de vida del servidor.

Los mensajes dicen el cliente, la fuente y desde cuándo. Nunca importes ni lo que contestó un banco o una tienda.
"""
import smtplib
import urllib.parse
import urllib.request
from datetime import timedelta
from email.errors import MessageError
from http.client import HTTPException

from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import models as m
from .auditoria import registrar
from .estado_bajadas import FUENTES

FALLOS_PARA_AVISAR = 3
HORAS_SIN_BAJADA = 26
RECORDAR = timedelta(hours=24)


def hora(instante):
    return timezone.localtime(instante).strftime('%d/%m a las %H:%M')


def problemas_de_bajadas(ahora):
    abiertos = {}
    for b in m.Bajada.objects.filter(activa=True, cliente__activo=True).select_related('cliente'):
        ultima = b.ultimo_exito or b.ultimo_intento
        vieja = ultima and ahora - ultima > timedelta(hours=HORAS_SIN_BAJADA)
        # Una bajada buena de madrugada puede tener la próxima a más de 26 horas: si está en fecha, no es un problema.
        en_fecha = not b.fallos_seguidos and b.proximo_intento and b.proximo_intento > ahora
        if b.fallos_seguidos >= FALLOS_PARA_AVISAR or (vieja and not en_fecha):
            ultima = f'la última buena fue el {hora(b.ultimo_exito)}' if b.ultimo_exito else 'todavía no tuvo una buena'
            veces = f'falló {b.fallos_seguidos} veces seguidas; ' if b.fallos_seguidos > 1 else ''
            abiertos[b.cliente_id, 'bajada:' + b.fuente] = f'{FUENTES[b.fuente][0]}: {veces}{ultima}.'
    return abiertos


def problemas_de_envios(ahora):
    """Un tipo de archivos que una computadora dejó de mandar, o que manda y no se puede importar. Cada tipo por su lado: que ande uno no tapa a otro."""
    abiertos = {}
    for l in m.LlaveEnvio.objects.filter(activa=True, cliente__activo=True):
        for tipo in l.tipos:
            problemas, ultimo = [], parse_datetime(l.contactos[tipo]) if tipo in l.contactos else None
            if ahora - (ultimo or l.creada) > timedelta(hours=HORAS_SIN_BAJADA):
                problemas.append(f'no se comunica desde el {hora(ultimo)}' if ultimo else 'todavía no se comunicó nunca')
            if tipo in l.con_problemas:
                problemas.append('lo último que mandó no entró bien')
            if problemas:
                abiertos[l.cliente_id, f'envio:{l.pk}:{tipo}'] = f"Computadora «{l.nombre}», {tipo}: {'; '.join(problemas)}."
    return abiertos


def anotar(abiertos, ahora):
    """Compara lo que falla ahora con lo que ya estaba anotado."""
    anotados = {(a.cliente_id, a.clave): a for a in m.Aviso.objects.all()}
    for (cliente, clave), texto in abiertos.items():
        aviso = anotados.pop((cliente, clave), None) or m.Aviso(cliente_id=cliente, clave=clave, desde=ahora)
        if aviso.cerrado_en:
            # Volvió a fallar antes de que saliera el mail de "arreglado": sigue siendo el mismo problema.
            # Al que ya le dijimos que se arregló hay que avisarle de nuevo.
            aviso.cerrado_en = None
            aviso.recibieron = [p for p in settings.FINAUTO_AVISOS_PARA if p not in aviso.recibieron]
        aviso.texto = texto
        aviso.save()
    for aviso in anotados.values():
        if aviso.avisado_en is None:
            aviso.delete()  # Se arregló antes de avisar: no hay nada que contar.
        elif aviso.cerrado_en is None:
            aviso.cerrado_en = ahora
            aviso.recibieron = []
            aviso.save(update_fields=['cerrado_en', 'recibieron'])


def en_pausa(aviso):
    """Dejó de estar en falla porque nadie la corre, no porque se haya arreglado."""
    tipo, _, fuente = aviso.clave.partition(':')
    if tipo == 'envio':
        llave, _, que = fuente.partition(':')
        return not m.LlaveEnvio.objects.filter(pk=llave, activa=True, cliente__activo=True, tipos__contains=que).exists()
    return tipo == 'bajada' and not m.Bajada.objects.filter(
        cliente=aviso.cliente_id, fuente=fuente, activa=True, cliente__activo=True).exists()


def cierre(aviso):
    tipo, _, fuente = aviso.clave.partition(':')
    if tipo == 'envio':
        return f"{aviso.texto.partition(':')[0]}: " + ('esa computadora ya no lo manda.' if en_pausa(aviso) else 'volvió a mandar bien.')
    if tipo != 'bajada':
        return 'el respaldo diario volvió a funcionar.'
    return f'{FUENTES[fuente][0]}: ' + ('quedó pausada sin arreglarse.' if en_pausa(aviso) else 'volvió a funcionar.')


def redactar(problemas, cerrados):
    lineas, pausados = [], [a for a in cerrados if en_pausa(a)]
    cerrados = [a for a in cerrados if a not in pausados]
    for titulo, avisos, frase in (('Hay que mirar:', problemas, lambda a: f'{a.texto} Desde el {hora(a.desde)}.'),
                                  ('Resuelto:', cerrados, cierre), ('En pausa:', pausados, cierre)):
        if avisos:
            lineas += [titulo] + [f"- {a.cliente.nombre if a.cliente else 'Servidor'} · {frase(a)}" for a in avisos] + ['']
    asunto = (f'Finauto: {len(problemas)} para mirar' if problemas else
              f'Finauto: {len(pausados)} en pausa' if pausados else 'Finauto: todo en orden otra vez')
    return asunto, '\n'.join(lineas + ['El detalle está en la plataforma, en Conexiones.'])


def mandar_mail(asunto, texto, para):
    """Devuelve si salió. El motivo no se muestra: los servidores de mail repiten direcciones en sus errores."""
    try:
        return bool(EmailMessage(asunto, texto, to=para).send())
    except (smtplib.SMTPException, OSError, MessageError, ValueError):
        return False


def avisar(abiertos, ahora):
    """Un solo mail por persona, con todo lo que toca. Devuelve qué pasó y si lo que había para avisar llegó."""
    anotar(abiertos, ahora)
    para = settings.FINAUTO_AVISOS_PARA
    avisos = list(m.Aviso.objects.select_related('cliente').order_by('cliente__nombre', 'clave'))
    cerrados = [a for a in avisos if a.cerrado_en]
    for a in avisos:
        if not a.cerrado_en and a.avisado_en and ahora - a.avisado_en >= RECORDAR:
            a.recibieron = []
    tocan = [a for a in avisos if not a.recibieron or set(para) - set(a.recibieron)]
    if not tocan:
        return 'Sin avisos nuevos.', True
    if not (settings.EMAIL_HOST and para):
        return f'Avisos sin mandar: {len(tocan)}. Falta configurar el mail.', False
    # Si hay uno nuevo, van también los que siguen abiertos: el mail tiene que mostrar la foto completa.
    problemas = [a for a in avisos if not a.cerrado_en]
    # Uno por persona: con todos juntos, si el servidor rechaza una dirección no nos enteramos.
    faltan = 0
    for persona in para:
        mios = [a for a in tocan if persona not in a.recibieron]
        if not mios:
            continue
        lleva = problemas + [a for a in mios if a.cerrado_en]
        if not mandar_mail(*redactar(problemas, [a for a in mios if a.cerrado_en]), [persona]):
            faltan += 1
            continue
        for a in lleva:
            a.recibieron = [*(p for p in a.recibieron if p != persona), persona]
            a.avisado_en = ahora
            a.save(update_fields=['recibieron', 'avisado_en'])
    m.Aviso.objects.filter(pk__in=[a.pk for a in cerrados if set(para) <= set(a.recibieron)]).delete()
    if faltan:
        quienes = '' if faltan == len(para) else f' a {faltan} de {len(para)} personas'
        return f'No se pudo mandar el mail de avisos{quienes}; se vuelve a intentar en la próxima tanda.', False
    return f'Mail de avisos enviado: {len(problemas)} para mirar, {len(cerrados)} resueltos.', True


def avisar_equipos_nuevos(ahora):
    """Un mail por cada vez que alguien de finauto entró desde un equipo nuevo. Quién ya lo recibió queda en el registro de accesos."""
    anotados = m.RegistroAcceso.objects.filter(momento__lte=ahora)  # Sin límite para atrás: uno que no salió no se pierde.
    ya = {(d.get('ingreso'), d.get('para')) for d in anotados.filter(accion='equipo_nuevo_avisado').values_list('detalle', flat=True)}
    faltan = [(r, p) for r in anotados.filter(accion='equipo_nuevo').order_by('pk') for p in dict.fromkeys(settings.FINAUTO_AVISOS_PARA) or [''] if (r.pk, p) not in ya]
    if not faltan:
        return '', True
    if not (settings.EMAIL_HOST and settings.FINAUTO_AVISOS_PARA):
        return f'Ingresos desde un equipo nuevo sin avisar: {len(faltan)}. Falta configurar el mail.', False
    salieron = 0
    for r, persona in faltan:
        texto = (f"«{r.nombre_usuario}» entró a la plataforma desde un equipo que no había usado.\n\n"
                 f"{hora(r.momento)}, {r.detalle.get('navegador', '')}, dirección {r.ip or 'desconocida'}.\n\nSi no fue esa persona, hay que cambiar su contraseña ya.")
        if mandar_mail('Finauto: ingreso desde un equipo nuevo', texto, [persona]):
            registrar('equipo_nuevo_avisado', detalle={'ingreso': r.pk, 'para': persona})
            salieron += 1
    return f'Ingresos desde un equipo nuevo: {salieron} de {len(faltan)} mails enviados.', salieron == len(faltan)


class SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def dar_senal(bien):
    """El servicio de afuera avisa si esta señal deja de llegar. No lleva nombres ni datos."""
    url = settings.FINAUTO_URL_LATIDO
    if not url:
        return 'Señal de vida sin configurar.', True
    if not bien:
        partes = urllib.parse.urlsplit(url)
        url = partes._replace(path=partes.path.rstrip('/') + '/fail').geturl()
    try:
        with urllib.request.build_opener(SinRedireccion()).open(url, timeout=10):
            return 'Señal de vida enviada.', True
    except (OSError, HTTPException, ValueError):
        return 'No se pudo mandar la señal de vida.', False
