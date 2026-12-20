import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from datos.adaptadores.csv_ecommerce import ARCHIVOS, importar_archivo
from datos.models import Cliente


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
            corrida = importar_archivo(destino, origen / nombre, confirmar=nombre in opciones["confirmar_bajas"])
            self.stdout.write(
                f"{nombre} [{corrida.estado}] {corrida.leidas} leídas, {corrida.nuevas} nuevas, "
                f"{corrida.actualizadas} actualizadas, {corrida.repetidas} repetidas, "
                f"{corrida.bajas} bajas, {corrida.rechazadas} rechazadas. {corrida.mensaje}".rstrip()
            )
