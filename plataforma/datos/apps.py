from django.apps import AppConfig


class DatosConfig(AppConfig):
    name = 'datos'

    def ready(self):
        from . import seguridad  # Conecta los avisos de ingreso y salida de Django.
