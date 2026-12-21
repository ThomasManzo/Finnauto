from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from datos.bajadas import comparar
from datos.conectores import ARCHIVOS
from datos.models import Cliente


class Command(BaseCommand):
    help = 'Compara los cuatro CSV con la base, sin guardar nada ni mostrar importes.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--carpeta', required=True)

    def handle(self, cliente, carpeta, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if not destino:
            raise CommandError('El cliente no existe o está inactivo.')
        fallo = False
        for nombres in ARCHIVOS.values():
            for nombre in nombres:
                try:
                    resultado = comparar(destino, nombre, (Path(carpeta).expanduser() / nombre).read_bytes())
                except (OSError, ValueError, KeyError, UnicodeError):
                    self.stdout.write(f'{nombre}: no se pudo comparar el archivo completo.')
                    fallo = True
                    continue
                for fila in resultado['fechas']:
                    self.stdout.write(f'{nombre} {fila["fecha"]}: {fila["coinciden"]} coinciden, '
                        f'{fila["faltan"]} faltan en base, {fila["sobran"]} sobran en base, {fila["difieren"]} difieren.')
                    fallo |= bool(fila['faltan'] or fila['sobran'] or fila['difieren'])
                self.stdout.write(f'{nombre}: fechas sólo en base: {", ".join(resultado["solo_base"]) or "ninguna"}; '
                                  f'sólo en archivo: {", ".join(resultado["solo_archivo"]) or "ninguna"}.')
        if fallo:
            raise CommandError('Hay diferencias o archivos que no se pudieron comparar.')
