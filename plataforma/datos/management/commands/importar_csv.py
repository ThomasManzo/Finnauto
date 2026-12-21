import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from datos.adaptadores.csv_ecommerce import ARCHIVOS, importar_archivo
from datos.models import Cliente, Bajada
from datos.conectores import ARCHIVOS as ARCHIVOS_BAJADA


class Command(BaseCommand):
    help = "Copia los archivos de e-commerce a la base del cliente."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--confirmar-bajas", action="append", default=[], metavar="NOMBRE")
        parser.add_argument("--carpeta", default=os.environ.get("FINAUTO_CARPETA_CSV"))

    def handle(self, *, cliente, carpeta, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError("El cliente no existe o está inactivo. Revisá el código o usá crear_cliente.")
        if not carpeta or not Path(carpeta).expanduser().is_dir():
            raise CommandError("Indicá una carpeta de CSV con --carpeta o FINAUTO_CARPETA_CSV.")
        origen = Path(carpeta).expanduser()
        for nombre in ARCHIVOS:
            with transaction.atomic():
                # Activar una fuente y copiar un CSV no pueden cruzarse a mitad de camino.
                Cliente.objects.select_for_update().get(pk=destino.pk)
                activas = set(Bajada.objects.filter(cliente=destino, activa=True).values_list('fuente', flat=True))
                protegidos = {n for f in activas for n in ARCHIVOS_BAJADA[f]}
                if nombre == 'control.json' and activas:
                    self.stdout.write('Control de fuentes activas omitido: ' + ', '.join(sorted(activas)))
                if nombre in protegidos:
                    self.stdout.write(f'{nombre}: omitido, fuente activa en la plataforma. Para bajas usá bajada --confirmar-bajas CORRIDA.')
                    continue
                corrida = importar_archivo(destino, origen / nombre, confirmar=nombre in opciones["confirmar_bajas"])
            self.stdout.write(
                f"{nombre} [{corrida.estado}] {corrida.leidas} leídas, {corrida.nuevas} nuevas, "
                f"{corrida.actualizadas} actualizadas, {corrida.repetidas} repetidas, "
                f"{corrida.bajas} bajas, {corrida.rechazadas} rechazadas. {corrida.mensaje}".rstrip()
            )
