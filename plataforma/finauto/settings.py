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

LANGUAGE_CODE = "es-ar"
TIME_ZONE = "America/Argentina/Buenos_Aires"
USE_TZ = True
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "datos"]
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
LOGIN_REDIRECT_URL = "estado"
LOGOUT_REDIRECT_URL = "login"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


def configurar_base():
    url = os.environ.get("FINAUTO_DB_URL")
    if not url:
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
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 12}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
MIDDLEWARE.insert(0, 'datos.seguridad.ProxySeguro')
MIDDLEWARE.insert(MIDDLEWARE.index('django.contrib.auth.middleware.AuthenticationMiddleware') + 1,
                  'datos.seguridad.SesionLimitada')
TEST_RUNNER = 'datos.pruebas.runner.Runner'
DEFAULT_EXCEPTION_REPORTER_FILTER = 'datos.seguridad.FiltroErrores'

# Primero validamos el entorno; una configuración incompleta no arranca Postgres.
DATABASES = {"default": configurar_base()}
