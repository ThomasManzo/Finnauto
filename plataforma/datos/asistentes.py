"""Preguntarle a la plataforma desde el Claude o el ChatGPT de cada persona: quién dio permiso, con qué llave entra cada programa y qué se le contesta.

La IA corre en la cuenta de esa persona y la paga ella. Acá solo se leen datos: se contesta lo mismo que esa persona ve en sus pantallas, con las mismas
reglas, y cada pregunta queda anotada a su nombre. Se entra con OAuth, como pide el protocolo MCP (modelcontextprotocol.io, versión 2026-07-28). Los dos
programas que se aceptan están escritos acá abajo, con la única dirección a la que pueden volver: nadie más se puede presentar.
"""
import base64
import hashlib
import re
import secrets
from datetime import timedelta
from html import unescape

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.html import strip_tags
from django.utils.safestring import SafeString

from . import models as m
from .acceso import para_usuario
from .auditoria import registrar
from .gestion import por_cobrar, por_pagar
from .respuestas import Frena, herramienta, plata, responder

# Publicadas por cada empresa en esa misma dirección (leídas el 02/01/2027).
PROGRAMAS = {
    'https://claude.ai/oauth/mcp-oauth-client-metadata': ('Claude', 'https://claude.ai/api/mcp/auth_callback'),
    'https://chatgpt.com/oauth/client.json': ('ChatGPT', 'https://chatgpt.com/connector_platform_oauth_redirect'),
}
ALCANCE = 'consultar'
DURA_CODIGO, DURA_LLAVE, DURA_RENUEVA, REPITE = timedelta(minutes=2), timedelta(hours=1), timedelta(days=30), timedelta(minutes=1)
POR_MINUTO = 30
DIAS, RENGLONES = 90, 60


class Invalido(Exception):
    """Lo que se le contesta al programa que quiere entrar: el código del error, como lo nombra OAuth."""


huella = lambda llave: hashlib.sha256(llave.encode()).hexdigest()
sello = lambda usuario: salted_hmac('finauto_asistente', usuario.password).hexdigest()  # Al cambiar la contraseña, lo autorizado antes deja de valer.


def puede(acceso, cliente):
    return settings.FINAUTO_ASISTENTES and acceso.puede_guardar(m.Asistente, cliente)


def vigentes(cliente):
    return m.Asistente.objects.filter(cliente=cliente, cortado_en=None, renueva_vence__gt=timezone.now()).select_related('creado_por').order_by('-pk')


# --- Entrar ------------------------------------------------------------------------------------------

def autorizar(acceso, cliente, programa, desafio):
    """La persona dijo que sí. Devuelve un código de un solo uso, que el programa cambia enseguida por sus llaves."""
    codigo, ahora = secrets.token_urlsafe(32), timezone.now()
    with transaction.atomic():
        # Un permiso por programa y por persona: el nuevo reemplaza al anterior.
        for viejo in vigentes(cliente).filter(creado_por=acceso.usuario, programa=programa):
            cortar(viejo)
        acceso.guardar(m.Asistente(cliente=cliente, creado_por=acceso.usuario, programa=programa, sello=sello(acceso.usuario), desafio=desafio, codigo=huella(codigo), renueva_vence=ahora + DURA_CODIGO))
    return codigo


def cortar(asistente):
    m.Asistente.objects.filter(pk=asistente.pk, cortado_en=None).update(cortado_en=timezone.now())


def sirve(asistente):
    """Se mira en cada pedido: si le sacaron el acceso, cambió la contraseña o se apagó el cliente, deja de andar en el momento."""
    persona = asistente.creado_por
    return asistente.cortado_en is None and persona.is_active and constant_time_compare(asistente.sello, sello(persona)) and puede(para_usuario(persona), asistente.cliente)


def _entregar(asistente, anterior='', desde=None):
    llave, renueva, ahora = secrets.token_urlsafe(32), secrets.token_urlsafe(32), timezone.now()
    asistente.llave, asistente.llave_vence = huella(llave), ahora + DURA_LLAVE
    asistente.renueva, asistente.renueva_vence, asistente.renueva_antes, asistente.renovado_en = huella(renueva), ahora + DURA_RENUEVA, anterior, desde or ahora
    asistente.save()
    return dict(access_token=llave, token_type='Bearer', expires_in=int(DURA_LLAVE.total_seconds()), refresh_token=renueva, scope=ALCANCE)


def canjear(cliente_codigo, datos):
    """El código por las llaves, o las llaves vencidas por otras. Lo que se corta acá tiene que quedar cortado aunque se conteste que no."""
    with transaction.atomic():
        respuesta = _canjear(cliente_codigo, datos)
    if respuesta is None:
        raise Invalido('invalid_grant')
    return respuesta


def _canjear(cliente_codigo, datos):
    suyos = m.Asistente.objects.select_for_update(of=('self',)).select_related('creado_por', 'cliente').filter(cliente__codigo=cliente_codigo, cliente__activo=True, programa=datos.get('client_id', ''))
    ahora = timezone.now()
    if datos.get('grant_type') == 'authorization_code':
        x = suyos.filter(codigo=huella(datos.get('code', ''))).first()
        if x is None:
            return None
        if x.llave or not sirve(x):  # Un código que aparece dos veces lo pudo haber copiado alguien: se corta todo.
            return cortar(x)
        prueba = base64.urlsafe_b64encode(hashlib.sha256(datos.get('code_verifier', '').encode()).digest()).decode().rstrip('=')
        if x.renueva_vence <= ahora or datos.get('redirect_uri') != PROGRAMAS[x.programa][1] or not constant_time_compare(prueba, x.desafio):
            return None
        registrar('asistente_conectado', usuario=x.creado_por, cliente_id=x.cliente_id, modelo='asistente', detalle={'programa': PROGRAMAS[x.programa][0]})
        return _entregar(x)
    if datos.get('grant_type') == 'refresh_token':
        presentada = huella(datos.get('refresh_token', ''))
        if x := suyos.filter(renueva=presentada).first():
            return _entregar(x, presentada) if sirve(x) and x.renueva_vence > ahora else None
        if x := suyos.filter(renueva_antes=presentada).first():
            # La respuesta se pudo perder en el camino y el programa prueba otra vez. Más tarde, es una llave vieja que alguien guardó.
            # El minuto corre desde la primera vez: repetirla no lo estira.
            return _entregar(x, presentada, x.renovado_en) if sirve(x) and x.renovado_en > ahora - REPITE else cortar(x)
        return None
    raise Invalido('unsupported_grant_type')


def quien_entra(cliente_codigo, llave):
    """El permiso de esa llave, si vale para ese cliente."""
    if not llave or not settings.FINAUTO_ASISTENTES:
        return None
    x = m.Asistente.objects.select_related('creado_por', 'cliente').filter(llave=huella(llave), llave_vence__gt=timezone.now(), cliente__codigo=cliente_codigo, cliente__activo=True, programa__in=PROGRAMAS).first()
    return x if x and sirve(x) else None


# --- Contestar ----------------------------------------------------------------------------------------

def _lista(nombre, titulo, descripcion, esquema):
    alcance = [dict(type='oauth2', scopes=[ALCANCE])]
    return dict(name=nombre, title=titulo, description=descripcion, inputSchema=esquema, annotations=dict(title=titulo, readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
                securitySchemes=alcance, _meta=dict(securitySchemes=alcance))


def herramientas(acceso, cliente):
    guia = herramienta(acceso, cliente.codigo)
    lista = [_lista('para_resolver', 'Qué hay para resolver', f'Lo que hoy pide atención en {cliente.nombre}: vencimientos, descubiertos, falta de caja, cosas para revisar. Es lo mismo que muestra la pantalla de Inicio.', dict(type='object', additionalProperties=False, properties={})),
             _lista('vencimientos', 'Vencimientos', f'Lo que {cliente.nombre} tiene para pagar o para cobrar, vencido y por vencer, uno por uno y con el total ya sumado.', dict(type='object', additionalProperties=False, required=['lado'], properties=dict(
                 lado=dict(type='string', enum=['pagar', 'cobrar']), dias=dict(type='integer', minimum=0, maximum=DIAS, description='Hasta cuántos días para adelante. Sin decirlo, 30.'), vencidos=dict(type='boolean', description='Si incluye lo ya vencido. Sin decirlo, sí.'))))]
    if guia['input_schema']['properties']['medida']['enum']:
        lista.insert(0, _lista('consultar', 'Consultar los números', guia['description'], guia['input_schema']))
    return lista


def leido(texto):
    """Los avisos de Inicio vienen armados para una página: acá van como texto."""
    return unescape(strip_tags(texto)) if isinstance(texto, SafeString) else str(texto)


def para_resolver(acceso, cliente, pedido):
    from .inicio import pantalla_inicio
    if pedido:
        raise Frena('no_se_puede', 'No lleva ningún dato.')
    r = pantalla_inicio(cliente, interno=False)
    avisos = [*r['avisos'], *r['avisos_resto']]
    return '\n'.join([f"{len(avisos)} cosa{'s' * (len(avisos) != 1)} para resolver hoy en {cliente.nombre}." if avisos else f'Nada para resolver hoy en {cliente.nombre}.', *(f"- {leido(a['titulo'])}. {' '.join(map(leido, a['lineas']))}" for a in avisos)])


def vencimientos(acceso, cliente, pedido):
    lado, dias, vencidos = pedido.get('lado'), pedido.get('dias', 30), pedido.get('vencidos', True)
    if set(pedido) - {'lado', 'dias', 'vencidos'} or lado not in ('pagar', 'cobrar') or type(dias) is not int or not 0 <= dias <= DIAS or type(vencidos) is not bool:
        raise Frena('no_se_puede', f'El lado es «pagar» o «cobrar» y los días van de 0 a {DIAS}.')
    hoy = timezone.localdate()
    todas = [f for f in (por_pagar if lado == 'pagar' else por_cobrar)(cliente, hoy) if not f.get('aparte')]
    filas = sorted((f for f in todas if f['cuando'] and (f['cuando'] - hoy).days <= dias and (vencidos or f['cuando'] >= hoy)), key=lambda f: (f['cuando'], f['quien']))
    sin_fecha = sum(not f['cuando'] for f in todas)
    sumas = {}
    for f in filas:
        nombre = ('Vencido' if f['cuando'] < hoy else 'Por vencer', f['moneda'])
        cantidad, suma = sumas.get(nombre, (0, 0))
        sumas[nombre] = cantidad + 1, suma + f['importe']
    lineas = [f"Para {lado} en {cliente.nombre}, {'vencido y ' * vencidos}hasta el {hoy + timedelta(days=dias):%d/%m/%Y}: " + ('; '.join(f'{que.lower()}, {n} por {plata(suma, moneda)}' for (que, moneda), (n, suma) in sumas.items()) or 'nada') + '.']
    lineas += [f"- {f['cuando']:%d/%m/%Y}{' (vencido)' * (f['cuando'] < hoy)}: {f['quien']}, {plata(f['importe'], f['moneda'])}. {f['concepto']}{'. El banco ya lo debitó o lo parece' * bool(f.get('debito'))}".rstrip('. ') for f in filas[:RENGLONES]]
    return '\n'.join(lineas + [f'Hay {len(filas) - RENGLONES} más que no entran en la lista; el total los incluye.'] * (len(filas) > RENGLONES) + [f'Aparte, {sin_fecha} sin fecha.'] * bool(sin_fecha))


PROPIAS = {'para_resolver': (para_resolver, 'inicio'), 'vencimientos': (vencimientos, 'pagos')}


def contestar(asistente, request, nombre, pedido):
    """(texto, si salió mal). Solo lee."""
    acceso, cliente = para_usuario(asistente.creado_por, request), asistente.cliente
    hace_un_minuto = timezone.now() - timedelta(minutes=1)
    if m.RegistroAcceso.objects.filter(usuario=asistente.creado_por, accion__in=('respuesta', 'respuesta_asistente'), momento__gt=hace_un_minuto).count() >= POR_MINUTO:
        return 'Demasiadas preguntas seguidas. Esperá un minuto.', True
    if nombre == 'consultar':
        r = responder(acceso, cliente.codigo, pedido)
        return '\n'.join([r['frase'], *(f'- {a}' for a in r['avisos']), *(['Opciones: ' + '; '.join(map(str, r['opciones']))] if r['opciones'] else [])]), r['estado'] not in ('ok', 'aclarar', 'sin_dato')
    hacer, pantalla = PROPIAS[nombre]
    mal = False
    try:
        if pantalla not in dict((c.pk, p) for c, p in acceso.pantallas()).get(cliente.pk, ()):
            raise Frena('sin_permiso', 'Tu usuario no puede ver eso.')
        texto = hacer(acceso, cliente, pedido)
    except Frena as f:
        texto, mal = f.frase, True
    acceso._registrar('respuesta_asistente', m.Cliente, cliente_id=cliente.pk, detalle={'que': nombre, 'pedido': repr(pedido)[:200], 'bien': not mal})
    return re.sub(r'[\xa0\u202f]', ' ', texto), mal
