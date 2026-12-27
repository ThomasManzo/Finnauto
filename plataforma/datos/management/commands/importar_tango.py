from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from datos.adaptadores.proveedores_json import NOMBRE, buscar_listas, importar_lista
from datos.adaptadores.tango_excel import buscar_fotos, importar_foto
from datos.cargas import PROVEEDORES
from datos.cruce import preparar
from datos.cuentas import fecha_lista
from datos.models import Cliente


class Command(BaseCommand):
    help = "Copia la última foto de cada lista de pendientes de Tango y, si está, la lista de proveedores que revisó la administración."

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
            raise CommandError("No hay listas de Tango en esa carpeta. Se espera «A cobranzas 2026-01-31.xlsx».")
        corridas = [(f"{fuente}, foto del {foto:%d/%m/%Y}", importar_foto(destino, fuente, foto, ruta, confirmar=fuente in opciones["confirmar_bajas"]))
                    for fuente, (foto, ruta) in fotos.items()]
        if rutas := buscar_listas(origen):
            corridas.append((PROVEEDORES, importar_lista(destino, rutas, confirmar=PROVEEDORES in opciones["confirmar_bajas"])))
        elif hasta := fecha_lista(destino):
            self.stdout.write(f"{PROVEEDORES}: no está «{NOMBRE}» en la carpeta. Sigue valiendo la última guardada, del {hasta:%d/%m/%Y}.")
        for nombre, corrida in corridas:
            self.stdout.write(
                f"{nombre} [{corrida.estado}] {corrida.leidas} leídas, {corrida.nuevas} nuevas, "
                f"{corrida.actualizadas} actualizadas, {corrida.repetidas} repetidas, "
                f"{corrida.bajas} bajas, {corrida.rechazadas} rechazadas. {corrida.mensaje}".rstrip()
            )
        preparar(destino)
