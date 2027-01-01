from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from datos import cargado
from datos.models import Cliente


class Command(BaseCommand):
    help = 'Lleva a otra plataforma lo que se cargó a mano en esta: lo saca a un archivo o lo suma desde uno.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        cual = parser.add_mutually_exclusive_group(required=True)
        cual.add_argument('--sacar', metavar='ARCHIVO', help='Lo escribe. Tiene datos del cliente: borralo después de usarlo.')
        cual.add_argument('--archivo', help='Lo suma. Lo que ya está no cambia.')

    def handle(self, *, cliente, sacar, archivo, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError('El cliente no existe o está inactivo.')
        if sacar:
            texto, quedan = cargado.juntar(destino)
            ruta = Path(sacar).expanduser()
            ruta.touch(mode=0o600, exist_ok=False)
            ruta.write_text(texto, encoding='utf-8')
            self.stdout.write('Listo.' + (f" OJO, no viaja: {', '.join(quedan)}." if quedan else ''))
            return
        try:
            nuevos = cargado.sumar(destino, Path(archivo).expanduser().read_bytes())
        except ValidationError as error:
            raise CommandError(' '.join(error.messages)) from None
        self.stdout.write('cargado [ok] ' + ', '.join(f'{k}: {v} nuevos' for k, v in nuevos.items()))
