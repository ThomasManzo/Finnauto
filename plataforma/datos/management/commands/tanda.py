from django.core.management.base import BaseCommand, CommandError

from datos.tanda import correr_tanda


class Command(BaseCommand):
    help = 'Corre lo que toca de todos los clientes, manda los avisos y da señal de vida. Para llamar cada pocos minutos.'

    def handle(self, **opciones):
        if not correr_tanda(self.stdout.write):
            raise CommandError('La tanda tuvo problemas; se vuelve a intentar en la próxima.')
