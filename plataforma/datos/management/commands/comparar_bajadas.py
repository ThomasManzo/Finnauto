import csv
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from datos.bajadas import comparar
from datos.conectores import ARCHIVOS
from datos.models import Cliente


class Command(BaseCommand):
    help = 'Compara los CSV de una carpeta con la base, sin guardar nada ni mostrar importes.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--carpeta', required=True)
        parser.add_argument('--fuente', choices=ARCHIVOS, help='Si falta, compara las que tengan archivos en la carpeta.')

    def handle(self, cliente, carpeta, fuente=None, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if not destino:
            raise CommandError('El cliente no existe o está inactivo.')
        fallo = False
        origen = Path(carpeta).expanduser()
        elegidas = [f for f, nombres in ARCHIVOS.items()
                    if (f == fuente if fuente else any((origen / n).exists() for n in nombres))]
        if not elegidas:
            raise CommandError('En esa carpeta no hay ningún archivo para comparar.')
        for nombres in (ARCHIVOS[f] for f in elegidas):
            for nombre in nombres:
                try:
                    resultado = comparar(destino, nombre, (origen / nombre).read_bytes())
                except (OSError, ValueError, KeyError, UnicodeError, csv.Error):
                    self.stdout.write(f'{nombre}: no se pudo comparar el archivo completo.')
                    fallo = True
                    continue
                fechas = resultado['fechas']
                totales = {campo: sum(f[campo] for f in fechas) for campo in ('coinciden', 'faltan', 'sobran', 'difieren')}
                self.stdout.write(f'{nombre}: {len(fechas)} fechas comparadas; ' + ', '.join(f'{n} {campo}' for campo, n in totales.items()) + '.')
                diferencias = [f for f in fechas if f['faltan'] or f['sobran'] or f['difieren']]
                fallo |= bool(diferencias)
                for fila in diferencias[:20]:
                    self.stdout.write(f'{nombre} {fila["fecha"]}: {fila["coinciden"]} coinciden, '
                        f'{fila["faltan"]} faltan en base, {fila["sobran"]} sobran en base, {fila["difieren"]} difieren.')
                    fallo |= bool(fila['faltan'] or fila['sobran'] or fila['difieren'])
                if len(diferencias) > 20:
                    self.stdout.write(f'{nombre}: y {len(diferencias) - 20} más.')
                # Las fechas exclusivas no dan error, pero tampoco llenan la consola.
                self.stdout.write(f'{nombre}: {len(resultado["solo_base"])} fechas sólo en base; '
                                  f'{len(resultado["solo_archivo"])} sólo en archivo (fuera de la comparación).')
        if fallo:
            raise CommandError('Hay diferencias o archivos que no se pudieron comparar.')
