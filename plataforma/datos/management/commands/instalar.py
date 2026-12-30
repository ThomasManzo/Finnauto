import os

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.views.decorators.debug import sensitive_variables


class Command(BaseCommand):
    help = ('Deja la base lista para esta versión: la pone al día y ajusta el usuario limitado, con la contraseña de FINAUTO_DB_CLAVE_APP. '
            'Se corre con el usuario dueño, antes de prender la versión nueva.')

    def add_arguments(self, parser):
        parser.add_argument('--nombre', default='finauto_app')

    @sensitive_variables()
    def handle(self, nombre, **opciones):
        clave = os.environ.get('FINAUTO_DB_CLAVE_APP', '')
        if len(clave) < 20:  # Antes de tocar nada: sin ella la web no podría entrar.
            raise CommandError('Falta FINAUTO_DB_CLAVE_APP, de al menos 20 caracteres. No se cambió nada.')
        call_command('migrate', interactive=False, stdout=self.stdout)
        try:
            call_command('usuario_base', nombre=nombre, clave=clave, stdout=self.stdout)
        except CommandError as error:  # Su mensaje habla solo del usuario: la base ya cambió.
            raise CommandError(f'La base quedó al día, pero el usuario limitado no: {error} Hasta arreglarlo y repetir, no prendas la versión nueva.') from None
        self.stdout.write('Base lista. Ahora se puede prender la versión nueva.')
