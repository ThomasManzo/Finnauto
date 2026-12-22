from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from datos.adaptadores.cargas_excel import importar_cargas
from datos.models import Cliente


class Command(BaseCommand):
    help = "Copia las cargas manuales de un Excel descargado."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--confirmar-bajas", action="append", default=[], metavar="NOMBRE")
        parser.add_argument("--archivo", required=True)
        parser.add_argument(
            "--rango-mostrador", dest="rangos_mostrador", action="append", default=[],
            metavar="HOJA!CELDAS", help="Agrega un bloque histórico de 24 columnas de Ventas. Se puede repetir.",
        )

    def handle(self, *, cliente, archivo, rangos_mostrador, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError("El cliente no existe o está inactivo.")
        informes = []
        for corrida in importar_cargas(destino, Path(archivo).expanduser(), rangos_mostrador, confirmar=opciones["confirmar_bajas"], informes=informes):
            self.stdout.write(
                f"{corrida.fuente} [{corrida.estado}] {corrida.leidas} leídas, {corrida.nuevas} nuevas, "
                f"{corrida.actualizadas} actualizadas, {corrida.repetidas} repetidas, "
                f"{corrida.bajas} bajas, {corrida.rechazadas} rechazadas. {corrida.mensaje}".rstrip()
            )

        for informe in informes:
            self.stdout.write(informe)
