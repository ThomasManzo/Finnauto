from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from datos.adaptadores.cargas_excel import importar_cargas
from datos.models import Cliente


class Command(BaseCommand):
    help = "Copia mostrador, Flex y publicidad de un Excel descargado."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--archivo", required=True)

    def handle(self, *, cliente, archivo, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError("El cliente no existe o está inactivo.")
        for corrida in importar_cargas(destino, Path(archivo).expanduser()):
            self.stdout.write(
                f"{corrida.fuente} [{corrida.estado}] {corrida.leidas} leídas, {corrida.nuevas} nuevas, "
                f"{corrida.actualizadas} actualizadas, {corrida.repetidas} repetidas, "
                f"{corrida.rechazadas} rechazadas. {corrida.mensaje}".rstrip()
            )
