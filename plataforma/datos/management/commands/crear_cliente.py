from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_slug
from django.core.exceptions import ValidationError

from datos.models import Cliente


class Command(BaseCommand):
    help = "Da de alta un cliente antes de cargar sus archivos."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--nombre", required=True)

    def handle(self, *, cliente, nombre, **opciones):
        try:
            validate_slug(cliente)
        except ValidationError:
            raise CommandError("Usá un código de cliente con letras, números, guiones o guiones bajos.") from None
        nombre = nombre.strip()
        if len(cliente) > 50 or not nombre or len(nombre) > 200:
            raise CommandError("Revisá el código y el nombre visible del cliente.")
        _, nuevo = Cliente.objects.get_or_create(codigo=cliente, defaults={"nombre": nombre})
        self.stdout.write("Cliente creado." if nuevo else "El cliente ya existe.")
