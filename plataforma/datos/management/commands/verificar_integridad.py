from django.core.management.base import BaseCommand, CommandError
from datos.models import Cliente
from datos.verificacion import verificar


class Command(BaseCommand):
    help = 'Comprueba originales, historial y reconstrucción, sin corregir datos.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--completo', action='store_true')

    def handle(self, cliente, completo, **opciones):
        destino = Cliente.objects.filter(codigo=cliente).first()
        if destino is None:
            raise CommandError('El cliente no existe.')
        self.stdout.write('Comienza la verificación; las importaciones del cliente esperan hasta terminar.')
        try:
            bien, lineas = verificar(destino, completo, anunciar=self.stdout.write)
        except Exception:
            # Un parser o la base pueden incluir datos privados en sus excepciones.
            raise CommandError('Hay diferencias: no se pudo terminar la reconstrucción. No se modificaron datos.') from None
        for linea in lineas[1:]:
            self.stdout.write(linea)
        if not bien:
            raise CommandError('Hay diferencias')
