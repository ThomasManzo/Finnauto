import json
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from psycopg.conninfo import conninfo_to_dict

DEBUG = os.environ.get("FINAUTO_DEBUG") == "1"
SECRET_KEY = os.environ.get("FINAUTO_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Definí FINAUTO_SECRET_KEY para iniciar Finauto.")
    SECRET_KEY = "django-insecure-solo-para-desarrollo-local"

# En el servidor, el mail y los respaldos se cargan juntos en una sola variable. Completa las que están vacías; no pisa ninguna.
if os.environ.get("FINAUTO_SERVICIOS", "").strip():
    try:
        servicios = json.loads(os.environ["FINAUTO_SERVICIOS"])
        if not all(isinstance(v, str) and k.startswith(("FINAUTO_MAIL_", "FINAUTO_RESPALDO_", "FINAUTO_AVISOS_PARA", "FINAUTO_RESUMEN_PARA")) for k, v in servicios.items()):
            raise ValueError
    except (ValueError, AttributeError):
        raise ImproperlyConfigured("FINAUTO_SERVICIOS no tiene la forma esperada.") from None
    os.environ.update({k: v for k, v in servicios.items() if not os.environ.get(k, "").strip()})
    del servicios

# Con una clave repetida, quien consigue una tiene también lo que protegen las otras.
CLAVES = [v.strip() for nombre in ("FINAUTO_SECRET_KEY", "FINAUTO_CLAVE_RESPALDO", "FINAUTO_CLAVES_CIFRADO")
          for v in os.environ.get(nombre, "").split(",") if v.strip()]
if len(CLAVES) != len(set(CLAVES)):
    raise ImproperlyConfigured("FINAUTO_SECRET_KEY, FINAUTO_CLAVE_RESPALDO y FINAUTO_CLAVES_CIFRADO tienen que ser todas distintas.")

LANGUAGE_CODE = "es-ar"
TIME_ZONE = "America/Argentina/Buenos_Aires"
USE_TZ = True
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
                  "django.contrib.staticfiles", "datos"]
# Los estilos, las letras y el logo salen de la plataforma: las pantallas no piden nada a otros sitios.
STATIC_URL = "/static/"
# collectstatic los junta acá al publicar una versión; la carpeta no va al repo.
STATIC_ROOT = Path(__file__).resolve().parent.parent / "estaticos"
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
}]
ROOT_URLCONF = "finauto.urls"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "portada"
LOGOUT_REDIRECT_URL = "login"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


def configurar_base():
    url = os.environ.get("FINAUTO_DB_URL")
    if not url:
        # Un servidor mal configurado tiene que frenar, no abrir una base local vacía.
        if not DEBUG:
            raise ImproperlyConfigured("Definí FINAUTO_DB_URL para iniciar Finauto en un servidor.")
        from embedded_postgres import get_server

        # El directorio padre también protege el socket local de Postgres.
        carpeta = Path.home() / "finauto-plataforma"
        carpeta.mkdir(mode=0o700, exist_ok=True)
        carpeta.chmod(0o700)
        pg = carpeta / "pg"
        pg.mkdir(mode=0o700, exist_ok=True)
        pg.chmod(0o700)
        servidor = get_server(pg)
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "postgres",
            "USER": "postgres",
            "HOST": str(servidor.get_postmaster_info().socket_dir),
            "PORT": servidor.get_postmaster_info().port,
        }

    if not url.startswith(("postgres://", "postgresql://")):
        raise ImproperlyConfigured("FINAUTO_DB_URL tiene que ser una URL de Postgres.")
    from psycopg import ProgrammingError

    try:
        opciones = conninfo_to_dict(url)
    except ProgrammingError:
        raise ImproperlyConfigured("FINAUTO_DB_URL no es una URL válida de Postgres.") from None
    if not opciones.get("dbname"):
        raise ImproperlyConfigured("Incluí el nombre de la base en FINAUTO_DB_URL.")
    base = {"ENGINE": "django.db.backends.postgresql"}
    for parametro, campo in (
        ("dbname", "NAME"), ("user", "USER"), ("password", "PASSWORD"),
        ("host", "HOST"), ("port", "PORT"),
    ):
        base[campo] = opciones.pop(parametro, "")
    base["OPTIONS"] = opciones
    return base


def lista_entorno(nombre):
    return [valor.strip() for valor in os.environ.get(nombre, '').split(',') if valor.strip()]


ALLOWED_HOSTS = ['127.0.0.1', 'localhost'] if DEBUG else lista_entorno('FINAUTO_ALLOWED_HOSTS')
CSRF_TRUSTED_ORIGINS = lista_entorno('FINAUTO_CSRF_TRUSTED_ORIGINS')
# La dirección que Render le pone a la web. Sirve para probar antes de conectar el dominio propio; la escribe Render, no quien entra.
if not DEBUG and (de_render := os.environ.get('RENDER_EXTERNAL_HOSTNAME', '').strip()):
    ALLOWED_HOSTS.append(de_render)
    CSRF_TRUSTED_ORIGINS.append('https://' + de_render)
if not DEBUG and (not ALLOWED_HOSTS or not CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured('Definí FINAUTO_ALLOWED_HOSTS y FINAUTO_CSRF_TRUSTED_ORIGINS.')
FINAUTO_DETRAS_DE_PROXY = os.environ.get('FINAUTO_DETRAS_DE_PROXY') == '1'
FINAUTO_PROXIES_CONFIABLES = lista_entorno('FINAUTO_PROXIES_CONFIABLES')
if FINAUTO_DETRAS_DE_PROXY:
    from ipaddress import ip_network
    if not FINAUTO_PROXIES_CONFIABLES:
        raise ImproperlyConfigured('Definí FINAUTO_PROXIES_CONFIABLES al habilitar el proxy.')
    try:
        for red in FINAUTO_PROXIES_CONFIABLES:
            ip_network(red)
    except ValueError:
        raise ImproperlyConfigured('FINAUTO_PROXIES_CONFIABLES contiene una red inválida.') from None
# Delante de Render está Cloudflare: la persona es quien le habló a Cloudflare. Solo dentro de Render, que es donde lo sabemos.
# Redes públicas de https://www.cloudflare.com/ips/ (31/12/2026). Si aparece una nueva, se anota la de Cloudflare en lugar de la persona.
FINAUTO_PROXIES_BORDE = (
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22', '141.101.64.0/18', '108.162.192.0/18', '190.93.240.0/20',
    '188.114.96.0/20', '197.234.240.0/22', '198.41.128.0/17', '162.158.0.0/15', '104.16.0.0/13', '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22',
    '2400:cb00::/32', '2606:4700::/32', '2803:f800::/32', '2405:b500::/32', '2405:8100::/32', '2a06:98c0::/29', '2c0f:f248::/32',
) if FINAUTO_DETRAS_DE_PROXY and os.environ.get('RENDER_EXTERNAL_HOSTNAME') else ()
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') if FINAUTO_DETRAS_DE_PROXY else None
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_SAVE_EVERY_REQUEST = False
AUTHENTICATION_BACKENDS = ['datos.seguridad.IngresoProtegido']
PASSWORD_RESET_TIMEOUT = 3 * 24 * 60 * 60  # Lo que dura el link para elegir la contraseña.
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 12}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
MIDDLEWARE.insert(MIDDLEWARE.index('django.middleware.security.SecurityMiddleware') + 1, 'datos.seguridad.PaginaCerrada')
MIDDLEWARE.insert(0, 'datos.seguridad.ProxySeguro')
MIDDLEWARE.insert(MIDDLEWARE.index('django.contrib.auth.middleware.AuthenticationMiddleware') + 1,
                  'datos.seguridad.SesionLimitada')
# «runserver» anota cada pedido con la dirección completa, también con el desarrollo apagado.
LOGGING = {
    'version': 1, 'disable_existing_loggers': False,
    'filters': {'sin_consulta': {'()': 'finauto.registros.SinConsulta'}},
    'handlers': {'pedidos': {'class': 'logging.StreamHandler', 'filters': ['sin_consulta']}},
    'loggers': {'django.server': {'handlers': ['pedidos'], 'level': 'INFO', 'propagate': False}},
}
if not DEBUG:
    # En la Mac los estilos los sirve runserver. En el servidor, WhiteNoise, con un nombre distinto por versión.
    MIDDLEWARE.insert(MIDDLEWARE.index('django.middleware.security.SecurityMiddleware') + 1,
                      'whitenoise.middleware.WhiteNoiseMiddleware')
    STORAGES = {
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    }
    # Sin esto, Django no escribe los errores en ningún lado cuando el desarrollo está apagado.
    LOGGING['formatters'] = {'simple': {'()': 'finauto.registros.SinDatos', 'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'}}
    LOGGING['handlers']['salida'] = {'class': 'logging.StreamHandler', 'formatter': 'simple'}
    LOGGING['root'] = {'handlers': ['salida'], 'level': 'WARNING'}
# Va primero de todo: el control de salud del proveedor llega sin el dominio ni HTTPS.
MIDDLEWARE.insert(0, 'datos.seguridad.Salud')

# Mail y señal de vida. Sin configurar, la plataforma funciona igual y no le escribe a nadie.
EMAIL_HOST = os.environ.get('FINAUTO_MAIL_SERVIDOR', '').strip()
EMAIL_HOST_USER = os.environ.get('FINAUTO_MAIL_USUARIO', '').strip()
EMAIL_HOST_PASSWORD = os.environ.get('FINAUTO_MAIL_CLAVE', '')
DEFAULT_FROM_EMAIL = os.environ.get('FINAUTO_MAIL_DE', '').strip()
EMAIL_TIMEOUT = 20
EN_RENDER = os.environ.get('RENDER') == 'true'  # Lo pone Render en todos sus programas. Da los valores de siempre a lo que no es secreto.
# Donde llegan las facturas. Cada cliente tiene la suya: facturas+código@… La recibe Cloudflare (ver correo/trabajador.js). Vacío, no se ofrece.
FINAUTO_MAIL_FACTURAS = os.environ.get('FINAUTO_MAIL_FACTURAS', 'facturas@finauto.com.ar' if EN_RENDER else '').strip().lower()
if FINAUTO_MAIL_FACTURAS and FINAUTO_MAIL_FACTURAS.count('@') != 1:
    raise ImproperlyConfigured('FINAUTO_MAIL_FACTURAS tiene que ser una dirección de mail.')
FINAUTO_AVISOS_PARA = lista_entorno('FINAUTO_AVISOS_PARA')
FINAUTO_RESUMEN_PARA = lista_entorno('FINAUTO_RESUMEN_PARA')  # Solo gente de finauto: lleva lo de todas las empresas. Vacío, no se manda.
try:
    EMAIL_PORT = int(os.environ.get('FINAUTO_MAIL_PUERTO') or 587)
except ValueError:
    raise ImproperlyConfigured('FINAUTO_MAIL_PUERTO tiene que ser un número.') from None
if EMAIL_HOST and not (EMAIL_HOST_USER and EMAIL_HOST_PASSWORD and DEFAULT_FROM_EMAIL):
    raise ImproperlyConfigured('Con FINAUTO_MAIL_SERVIDOR definí también FINAUTO_MAIL_USUARIO, FINAUTO_MAIL_CLAVE y FINAUTO_MAIL_DE.')
# Siempre cifrado: 465 abre directo con TLS y el resto lo pide antes de mandar la clave.
EMAIL_USE_SSL = EMAIL_PORT == 465
EMAIL_USE_TLS = not EMAIL_USE_SSL
FINAUTO_URL_LATIDO = os.environ.get('FINAUTO_URL_LATIDO', '').strip().rstrip('/')
if FINAUTO_URL_LATIDO and not FINAUTO_URL_LATIDO.startswith('https://'):
    raise ImproperlyConfigured('FINAUTO_URL_LATIDO tiene que empezar con https://.')
TEST_RUNNER = 'datos.pruebas.runner.Runner'
DEFAULT_EXCEPTION_REPORTER_FILTER = 'datos.seguridad.FiltroErrores'

# Primero validamos el entorno; una configuración incompleta no arranca Postgres.
DATABASES = {"default": configurar_base()}

# En la Mac no hay una tanda que corra cada pocos minutos: lo que se pide en Conexiones arranca en el momento.
BAJAR_AL_MOMENTO = DEBUG

# Títulos de Ámbito en la cinta de Inicio. Apagado, la plataforma no le pide nada al medio.
FINAUTO_NOTICIAS = os.environ.get('FINAUTO_NOTICIAS') == '1'

# Que cada dueño pueda preguntar desde su Claude o su ChatGPT (ver asistentes.py). Apagado, esas direcciones no existen.
FINAUTO_ASISTENTES = os.environ.get('FINAUTO_ASISTENTES', '1' if EN_RENDER else '') == '1'
# Carpeta de esta máquina con el logo de cada cliente (<codigo>.png). Vacía: se ve la inicial.
LOGOS_CLIENTES = os.environ.get('FINAUTO_LOGOS', '').strip()
# Solo en la Mac: la lista privada de carpetas de donde se toman los archivos de cada cliente. Vacía, no se mira ninguna.
ARCHIVOS_CLIENTES = os.environ.get('FINAUTO_ARCHIVOS', '').strip()
