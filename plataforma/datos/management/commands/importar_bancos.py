from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from datos.adaptadores.bancos_excel import buscar_fotos, importar_foto
from datos.adaptadores.saldos_banco import recordar
from datos.cruce import preparar
from datos.models import Cliente


class Command(BaseCommand):
    help = "Copia los saldos y movimientos de bancos y cajas, las cuotas de préstamos y los impuestos que ya ordenó el sistema actual."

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
            raise CommandError("La carpeta no existe.")
        fotos = buscar_fotos(origen)
        if not fotos:
            raise CommandError("No hay archivos de bancos en esa carpeta. Se espera «para_pegar_bancos_2026-01-31.xlsx».")
        for fuente, (foto, ruta) in fotos.items():
            corrida = importar_foto(destino, fuente, foto, ruta, confirmar=fuente in opciones["confirmar_bajas"])
            self.stdout.write(
                f"{fuente}, foto del {foto:%d/%m/%Y} [{corrida.estado}] {corrida.leidas} leídas, {corrida.nuevas} nuevas, "
                f"{corrida.actualizadas} actualizadas, {corrida.repetidas} repetidas, "
                f"{corrida.bajas} bajas, {corrida.rechazadas} rechazadas. {corrida.mensaje}".rstrip()
            )
        recordar(destino, origen)
        preparar(destino)
