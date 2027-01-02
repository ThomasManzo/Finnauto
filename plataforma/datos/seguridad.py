import os
import re
from contextvars import ContextVar
from datetime import timedelta
from ipaddress import ip_address, ip_network
from urllib.parse import urlencode

from asgiref.sync import sync_to_async
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.views import INTERNAL_RESET_SESSION_TOKEN, LoginView, PasswordResetConfirmView
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.dispatch import receiver
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.debug import SafeExceptionReporterFilter

from .auditoria import conexion_independiente, registrar

# Thomas (21/12/2026): a la tercera clave equivocada, se bloquea.
FALLOS_USUARIO = 3
FALLOS_IP = 20
VENTANA = timedelta(minutes=15)
DURACION_SESION = timedelta(hours=8)
_fallo_sin_pedido = ContextVar('fallo_sin_pedido', default=False)


def proxy_confiable(request):
    try:
        return settings.FINAUTO_DETRAS_DE_PROXY and any(
            ip_address(request.META.get('REMOTE_ADDR', '')) in ip_network(red)
            for red in settings.FINAUTO_PROXIES_CONFIABLES)
    except ValueError:
        return False


def ip_del_pedido(request):
    if request is None:
        return None
    valor = request.META.get('REMOTE_ADDR', '')
    if proxy_confiable(request):
        # De derecha a izquierda: lo último lo agregaron nuestros proxies; la primera dirección ajena es la persona.
        # Lo que está más a la izquierda lo puede haber inventado cualquiera.
        cadena = iter(reversed([v.strip() for v in request.META.get('HTTP_X_FORWARDED_FOR', valor).split(',')]))
        try:
            for valor in cadena:
                if not any(ip_address(valor) in ip_network(red) for red in settings.FINAUTO_PROXIES_CONFIABLES):
                    break
            # El de borde se saltea una sola vez: anotó quién le habló. Lo anterior a eso lo puede inventar quien entra usando el mismo proveedor.
            if any(ip_address(valor) in ip_network(red) for red in settings.FINAUTO_PROXIES_BORDE):
                valor = next(cadena, valor)
        except ValueError:
            return None
    try:
        return str(ip_address(valor))
    except ValueError:
        return None


class Salud:
    """Dice si la plataforma llega a su base. No muestra datos ni pide ingreso."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info != '/salud/':
            return self.get_response(request)
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
            respuesta = HttpResponse('ok', content_type='text/plain')
        except DatabaseError:
            respuesta = HttpResponse('sin base', content_type='text/plain', status=503)
        respuesta['Cache-Control'] = 'no-store'
        return respuesta


class ProxySeguro:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # SecurityMiddleware sólo recibe el encabezado agregado por nuestro proxy.
        if not proxy_confiable(request):
            request.META.pop('HTTP_X_FORWARDED_PROTO', None)
        elif 'HTTP_X_FORWARDED_PROTO' in request.META:
            request.META['HTTP_X_FORWARDED_PROTO'] = request.META['HTTP_X_FORWARDED_PROTO'].split(',')[-1].strip()
        return self.get_response(request)


class PaginaCerrada:
    """Le dice al navegador que una página nuestra solo corre nuestro programa y no manda nada afuera. Si un texto malicioso llegara a colarse, no hace nada."""
    # Los gráficos y la cinta ponen estilos al dibujar, y el logo viaja adentro de la página: por eso esas dos excepciones.
    REGLA = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
             "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        # Un PDF o una foto los abre el navegador con su propio visor: la regla es para las páginas.
        if respuesta.get('Content-Type', '').startswith('text/html'):
            # Solo al dar permiso a Claude o a ChatGPT: el formulario termina en su sitio.
            afuera = getattr(respuesta, 'puede_ir_a', '')
            respuesta['Content-Security-Policy'] = self.REGLA.replace("form-action 'self'", f"form-action 'self' {afuera}".strip())
        return respuesta


class SesionLimitada:
    """Corta la sesión vencida y los archivos que nadie pidió. Un archivo ocupa el disco apenas se mira el formulario, antes de saber quién lo manda."""
    MAXIMO, SIN_INGRESAR = 60 * 2**20, 2**16

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            limite = request.session.get('vence_ingreso')
            if limite is None or timezone.now().timestamp() >= limite:
                logout(request)
        if int(request.META.get('CONTENT_LENGTH') or 0) > (self.SIN_INGRESAR if request.content_type == 'multipart/form-data' and not request.user.is_authenticated else self.MAXIMO):
            return HttpResponse(status=413)
        return self.get_response(request)


class IngresoProtegido(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        nombre = username if username is not None else kwargs.get('username', '')
        nombre = nombre or ''
        ip = ip_del_pedido(request)
        if request is not None:
            request._fallo_registrado = False
        else:
            _fallo_sin_pedido.set(False)
        # Los candados cubren el conteo, la contraseña y el registro del fallo.
        # Pedidos simultáneos del mismo usuario o IP esperan su turno.
        with conexion_independiente() as c, c.transaction():
            for clave in sorted({f'usuario:{nombre}', f'ip:{ip}'} if ip else {f'usuario:{nombre}'}):
                c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [clave])
            ahora = timezone.now()
            bloqueado = False
            for campo, valor, limite in [('nombre_usuario', nombre, FALLOS_USUARIO), ('ip', ip, FALLOS_IP)]:
                if valor is None:
                    continue
                ultimo = c.execute(
                    f"SELECT max(momento) FROM datos_registroacceso WHERE accion='ingreso_fallido' "
                    f"AND {campo}=%s AND momento>%s", [valor, ahora - VENTANA]).fetchone()[0]
                # Una vez alcanzado el umbral, se espera desde el último fallo.
                if ultimo:
                    anteriores = c.execute(
                        f"SELECT count(*) FROM datos_registroacceso WHERE accion='ingreso_fallido' "
                        f"AND {campo}=%s AND momento>%s AND momento<=%s",
                        [valor, ultimo - VENTANA, ultimo]).fetchone()[0]
                    bloqueado |= anteriores >= limite
            usuario = None if bloqueado else super().authenticate(request, username=nombre, password=password, **kwargs)
            if usuario is None:
                # Emitimos la señal antes de soltar los candados. Django volverá a emitirla;
                # la marca evita contar dos veces el mismo intento.
                user_login_failed.send(sender=type(self), credentials={'username': nombre},
                                       request=request, conexion=c, bloqueado=bloqueado)
        if bloqueado:
            raise PermissionDenied('No se pudo iniciar sesión.')
        return usuario

    async def aauthenticate(self, request, **kwargs):
        # El ingreso asincrónico pasa por el mismo freno que el común.
        return await sync_to_async(self.authenticate)(request, **kwargs)


class Entrar(LoginView):
    """Si alguien de finauto entra desde un equipo que no había usado, queda anotado y sale un mail (avisos.avisar_equipos_nuevos). No le pide nada más."""
    MARCA, PERSONAS, DURA = 'finauto_equipo', 10, 365 * 24 * 60 * 60

    def conocidas(self):
        """{persona: [cuándo entró, con qué contraseña]} de este navegador. Va firmado: no se puede inventar. Cada una vence por su lado."""
        try:
            leidas = signing.loads(self.request.COOKIES.get(self.MARCA, ''), salt=self.MARCA)
            return {p: v for p, v in leidas.items() if v[0] > timezone.now().timestamp() - self.DURA}
        except (signing.BadSignature, AttributeError, TypeError, IndexError):
            return {}

    def form_valid(self, form):
        from .acceso import es_del_equipo
        persona, antes = form.get_user(), self.conocidas()
        respuesta = super().form_valid(form)
        if not es_del_equipo(persona):
            return respuesta  # Un cliente no deja marca ni toca las del equipo.
        # Al cambiar la contraseña, las marcas viejas dejan de valer: el próximo ingreso avisa.
        codigo, sello = str(persona.pk), salted_hmac(self.MARCA, persona.password).hexdigest()[:16]
        if antes.pop(codigo, [0, ''])[1] != sello:
            registrar('equipo_nuevo', usuario=persona, request=self.request, detalle={'navegador': navegador(self.request.META.get('HTTP_USER_AGENT', ''))})
        # El navegador la manda solo a esta pantalla.
        quedan = dict([*antes.items(), (codigo, [int(timezone.now().timestamp()), sello])][-self.PERSONAS:])
        respuesta.set_cookie(self.MARCA, signing.dumps(quedan, salt=self.MARCA), max_age=self.DURA, path=reverse('login'),
                             secure=settings.SESSION_COOKIE_SECURE, httponly=True, samesite='Strict')
        return respuesta


def navegador(texto):
    """«Chrome en Mac». Lo que dice el navegador lo escribe quien entra: al mail van solo estos nombres."""
    programa = next((n for k, n in (('Edg', 'Edge'), ('Firefox', 'Firefox'), ('Chrome', 'Chrome'), ('Safari', 'Safari')) if k in texto), 'Otro navegador')
    equipo = next((n for k, n in (('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Android', 'Android'), ('Windows', 'Windows'), ('Mac', 'Mac'), ('Linux', 'Linux')) if k in texto), 'otro equipo')
    return f'{programa} en {equipo}'


class ElegirClave(PasswordResetConfirmView):
    """El link que recibe cada persona. El código pasa enseguida a la sesión: en la dirección queda solo a quién corresponde, y así dos links abiertos a la vez no se mezclan."""
    template_name = 'registration/clave.html'
    success_url = reverse_lazy('login')
    LINKS = 5

    def dispatch(self, request, *args, **kwargs):
        codigos = dict(request.session.get('codigos', {}))
        if request.user.is_authenticated:
            logout(request)  # Si en esa computadora había entrado otra persona, sale.
        quien = request.GET.get('u', '')[:50]
        if 't' in request.GET:
            codigos.pop(quien, None)
            request.session['codigos'] = dict([*codigos.items(), (quien, request.GET['t'][:100])][-self.LINKS:])
            return redirect(f"{reverse('clave')}?{urlencode({'u': quien})}")
        # Sin un código no se anota nada: cada visita suelta dejaría una fila en la base.
        if codigos or request.session.get(INTERNAL_RESET_SESSION_TOKEN):
            request.session['codigos'] = codigos
            request.session[INTERNAL_RESET_SESSION_TOKEN] = codigos.get(quien, '')
        return super().dispatch(request, uidb64=quien, token=self.reset_url_token)

    def get_user(self, uidb64):
        # Si después de recibir el link pasó a ser del equipo, ese link ya no sirve.
        from .acceso import es_del_equipo
        persona = super().get_user(uidb64)
        return None if persona is None or es_del_equipo(persona) else persona

    @transaction.atomic
    def form_valid(self, form):
        from .acceso import es_del_equipo
        # Se relee con candado: si el mismo link se confirma dos veces a la vez, vale la primera.
        persona = type(self.user).objects.select_for_update().get(pk=self.user.pk)
        if not persona.is_active or es_del_equipo(persona) or not self.token_generator.check_token(persona, self.request.session[INTERNAL_RESET_SESSION_TOKEN]):
            self.validlink = False
            return self.render_to_response(self.get_context_data())
        form.user = persona
        respuesta = super().form_valid(form)
        quien = self.request.GET.get('u', '')[:50]
        # Solo el de esta persona: en otra pestaña puede estar abierto el de otra.
        self.request.session['codigos'] = {u: c for u, c in self.request.session.get('codigos', {}).items() if u != quien}
        registrar('clave_elegida', nombre_usuario=persona.get_username(), request=self.request)
        return respuesta


class FiltroErrores(SafeExceptionReporterFilter):
    # Las pantallas de error (incluida la de desarrollo) tapan también nuestras variables:
    # claves de cifrado y la URL de la base, que puede traer la contraseña.
    hidden_settings = re.compile('API|AUTH|TOKEN|KEY|SECRET|PASS|SIGNATURE|HTTP_COOKIE|CLAVE|CIFRADO|DB_URL|DATABASE|LATIDO',
                                 flags=re.I)

    @staticmethod
    def secretos_conocidos():
        # Valores que nunca pueden verse: contraseña de la base, claves de cifrado y la de Django.
        valores = [connection.settings_dict.get('PASSWORD'), settings.SECRET_KEY,
                   os.environ.get('FINAUTO_CLAVE_RESPALDO'), os.environ.get('FINAUTO_RESPALDO_SECRETO'),
                   settings.EMAIL_HOST_PASSWORD, settings.FINAUTO_URL_LATIDO,
                   *os.environ.get('FINAUTO_CLAVES_CIFRADO', '').split(',')]
        # Sin largo mínimo: una contraseña corta también se tapa (en la pantalla de error, tapar de más no hace daño).
        return [v.strip() for v in valores if v and v.strip()]

    def get_traceback_frame_variables(self, request, tb_frame):
        # Django sólo tapa las variables marcadas a mano. Además tapamos cualquier variable
        # cuyo contenido incluya un valor secreto, esté donde esté (por ejemplo, los datos de conexión).
        from django.template.defaultfilters import pprint
        secretos = self.secretos_conocidos()
        filtradas = []
        for nombre, valor in super().get_traceback_frame_variables(request, tb_frame):
            # Formateamos una sola vez, con el mismo `pprint` de Django (no falla si la variable no se
            # puede mostrar), y le pasamos a la pantalla ese texto ya armado: así una consulta pendiente
            # no se ejecuta de más.
            texto = pprint(valor)
            filtradas.append((nombre, self.cleansed_substitute if any(s in texto for s in secretos)
                              else TextoYaFormateado(texto)))
        return filtradas


class TextoYaFormateado:
    # La pantalla de error vuelve a formatear cada variable; esto le devuelve el texto que ya armamos.
    def __init__(self, texto):
        self.texto = texto

    def __repr__(self):
        return self.texto


@receiver(user_login_failed)
def ingreso_fallido(sender, credentials, request=None, conexion=None, bloqueado=False, **kwargs):
    if request is None and conexion is None and _fallo_sin_pedido.get():
        _fallo_sin_pedido.set(False)
        return
    if request is not None and getattr(request, '_fallo_registrado', False):
        return
    registrar('ingreso_bloqueado' if bloqueado else 'ingreso_fallido',
              nombre_usuario=credentials.get('username', ''), request=request,
              independiente=True, conexion=conexion)
    if request is not None:
        request._fallo_registrado = True
    elif conexion is not None:
        _fallo_sin_pedido.set(True)


@receiver(user_logged_in)
def ingreso_correcto(sender, user, request, **kwargs):
    # Django no cambia el identificador si la misma persona vuelve a entrar con la sesión abierta:
    # lo cambiamos siempre, porque acá también se renuevan las 8 horas.
    request.session.cycle_key()
    request.session['vence_ingreso'] = (timezone.now() + DURACION_SESION).timestamp()
    request.session.set_expiry(0)
    registrar('ingreso_correcto', usuario=user, request=request)


@receiver(user_logged_out)
def salida(sender, user, request, **kwargs):
    registrar('salida', usuario=user, request=request)
