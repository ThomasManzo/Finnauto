from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from datos.adaptadores.csv_ecommerce import FilaInvalida
from datos.adaptadores.planilla_excel import LISTAS, buscar_copia, importar_lista, sin_copia
from datos.models import Cliente


class Command(BaseCommand):
    help = "Copia los cierres de caja y los descubiertos acordados desde la copia en Excel de la planilla del cliente."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--carpeta", required=True)
        parser.add_argument("--confirmar-bajas", action="append", default=[], metavar="NOMBRE")

    def handle(self, *, cliente, carpeta, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError("El cliente no existe o está inactivo.")
        origen = Path(carpeta).expanduser()
        if not origen.is_dir():
            sin_copia(destino, "La carpeta de la planilla no existe.")
            raise CommandError("La carpeta no existe.")
        try:
            copia = buscar_copia(destino, origen)
        except FilaInvalida as error:
            sin_copia(destino, str(error))
            raise CommandError(str(error)) from None
        if copia is None:
            sin_copia(destino, "No hay una copia de la planilla en la carpeta.")
            raise CommandError("No hay una copia de la planilla en esa carpeta. Se espera «<nombre del cliente> - Cash Flow 2026-01-31 0900.xlsx».")
        for lista in LISTAS:
            corrida = importar_lista(destino, lista, *copia, confirmar=lista in opciones["confirmar_bajas"])
            self.stdout.write(
                f"{lista}, copia del {copia[0]:%d/%m/%Y} {copia[1][:2]}:{copia[1][2:]} [{corrida.estado}] {corrida.leidas} leídas, {corrida.nuevas} nuevas, "
                f"{corrida.actualizadas} actualizadas, {corrida.repetidas} repetidas, "
                f"{corrida.bajas} bajas, {corrida.rechazadas} rechazadas. {corrida.mensaje}".rstrip()
            )
