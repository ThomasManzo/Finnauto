import os
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, Error

from datos.bajadas import Fallo
from datos.traer import traer


class Command(BaseCommand):
    help = 'Importa lo que cambió en las carpetas de los clientes (FINAUTO_ARCHIVOS). Solo lee esas carpetas.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente')
        parser.add_argument('--ahora', action='store_true', help='No espera el rato mínimo entre una importación y otra.')
        parser.add_argument('--cada', type=int, metavar='MINUTOS', help='Sigue trabajando hasta que se cierre el programa que lo abrió.')

    def handle(self, cliente=None, ahora=False, cada=None, **opciones):
        if not cada:
            try:
                if not traer(self.stdout.write, cliente, ahora):
                    raise CommandError('Algo no se pudo traer.')
            except Fallo as fallo:
                raise CommandError(str(fallo)) from None
            return
        padre = os.getppid()
        while os.getppid() == padre:
            try:
                traer(self.stdout.write, cliente)
            except (Fallo, Error) as error:  # Se corta la base o falta el archivo: se vuelve a probar en la próxima.
                self.stderr.write(str(error) if isinstance(error, Fallo) else 'No se pudo usar la base.')
            close_old_connections()
            for _ in range(cada * 12):
                time.sleep(5)
                if os.getppid() != padre:  # Se cerró la ventana de la plataforma.
                    return
