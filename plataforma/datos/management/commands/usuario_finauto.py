from getpass import GetPassWarning, getpass
import warnings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = 'Crea un acceso de lectura para la pantalla interna de finauto.'

    def add_arguments(self, parser):
        parser.add_argument('--usuario', required=True)

    def handle(self, *, usuario, **opciones):
        modelo = get_user_model()
        persona = modelo.objects.filter(username=usuario).first()
        if persona and input('La persona ya existe. ¿Cambiar su contraseña y agregar el permiso de lectura? [sí/no] ').strip().lower() not in ('sí', 'si'):
            self.stdout.write('No se cambió nada.')
            return
        persona = persona or modelo(username=usuario)
        # Si la terminal no puede ocultar lo que se escribe, cancelamos antes de leer.
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            try:
                clave = getpass('Contraseña: ')
                repetida = getpass('Repetí la contraseña: ')
            except GetPassWarning:
                raise CommandError('Esta terminal no puede ocultar la contraseña: no se cambió nada.') from None
        if clave != repetida:
            raise CommandError('Las contraseñas no coinciden.')
        try:
            validate_password(clave, persona)
        except ValidationError:
            # No repetimos lo que se escribió, ni siquiera en un error del validador.
            raise CommandError('La contraseña es demasiado débil. Elegí una más larga y difícil de adivinar.') from None
        with transaction.atomic():
            persona.set_password(clave)
            persona.save()
            persona.user_permissions.add(Permission.objects.get(content_type__app_label='datos',
                content_type__model='cliente', codename='ver_todos_los_clientes'))
        self.stdout.write('Acceso de lectura listo. Los permisos anteriores se conservaron.')
