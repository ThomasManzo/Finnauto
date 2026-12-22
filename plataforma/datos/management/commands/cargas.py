import csv
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from datos.cargas import ESQUEMAS, campos
from datos.models import Carga, Cliente


class Command(BaseCommand):
    help = 'Muestra o exporta las cargas vigentes de un cliente.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--solapa', required=True, choices=ESQUEMAS)
        parser.add_argument('--csv', dest='archivo')

    def handle(self, cliente, solapa, archivo, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError('El cliente no existe o está inactivo.')
        filas = Carga.objects.filter(cliente=destino, solapa=solapa).order_by('pk')
        if not archivo:
            for fila in filas:
                self.stdout.write(json.dumps(fila.datos, ensure_ascii=False))
            return
        columnas = campos(solapa)
        def seguro(valor, tipo):
            # Los textos no deben convertirse en fórmulas al abrir el CSV.
            if tipo != 'n' and isinstance(valor, str) and valor.startswith(('=', '+', '-', '@')):
                return "'" + valor
            return valor
        with Path(archivo).open('w', encoding='utf-8-sig', newline='') as salida:
            escritor = csv.writer(salida)
            escritor.writerow([c for c, _, _ in columnas])
            for fila in filas:
                escritor.writerow([seguro(fila.datos.get(c), t) for c, t, _ in columnas])
