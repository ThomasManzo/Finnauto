import sys

from django.core.management.base import BaseCommand, CommandError
from django.views.decorators.debug import sensitive_variables

from datos.bajadas import Fallo
from datos.planillas_google import SECRETO, abrir, entrar
from datos.secretos import ErrorSecreto, guardar_secreto


class Command(BaseCommand):
    help = 'Guarda, cifrado, el permiso para leer planillas de Google. Entra por la entrada estándar y no se muestra.'

    @sensitive_variables()
    def handle(self, **opciones):
        if sys.stdin.isatty():  # Pegada acá, la clave quedaría a la vista.
            raise CommandError('Pasale el archivo así: planilla_google < archivo.json')
        texto = sys.stdin.read()
        try:
            usuario, _ = abrir(texto)
            entrar(texto)  # Si Google no lo acepta, no se guarda.
            guardar_secreto(None, SECRETO, texto)
        except (Fallo, ErrorSecreto) as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f'Guardado. Compartí la planilla, como lector, con: {usuario}')
