from django.core.management.base import BaseCommand, CommandError
from datos.bajadas import correr
from datos.conectores import ARCHIVOS
from datos.models import Bajada, Cliente


VUELTAS = 40


class Command(BaseCommand):
    help = 'Corre las fuentes activas a las que les toca.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--fuente', choices=ARCHIVOS)
        parser.add_argument('--ahora', action='store_true')
        parser.add_argument('--hasta-terminar', action='store_true', help='Donde no hay tanda: una bajada larga que se corta por tiempo sigue enseguida.')

    def handle(self, cliente, fuente=None, ahora=False, hasta_terminar=False, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if not destino:
            raise CommandError('El cliente no existe o está inactivo.')
        bajadas = Bajada.objects.filter(cliente=destino, activa=True).order_by('fuente')
        if fuente:
            bajadas = bajadas.filter(fuente=fuente)
        fallo = False
        for bajada in bajadas:
            ok, mensaje = correr(bajada, forzar=ahora)
            # Se cortó por tiempo, pero avanzó: sigue enseguida. El tope es por las dudas.
            for _ in range(VUELTAS if hasta_terminar else 0):
                if ok is not None or bajada.motivo != mensaje:
                    break
                ok, mensaje = correr(bajada)
            self.stdout.write(f'{bajada.fuente}: {mensaje}')
            fallo |= ok is False
        if fallo:
            raise CommandError('Alguna fuente falló; queda pendiente el reintento.')
