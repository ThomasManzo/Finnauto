"""Puerta de entrada del servidor: Gunicorn arranca la plataforma desde acá."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'finauto.settings')
application = get_wsgi_application()
