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


DATABASES = {"default": configurar_base()}
