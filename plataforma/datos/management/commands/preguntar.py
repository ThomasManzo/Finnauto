import json

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from datos.acceso import para_usuario
from datos.respuestas import Frena, herramienta, responder


class Command(BaseCommand):
    help = 'Prueba el motor de respuestas a mano. Ejemplo: preguntar --cliente ejemplo --usuario ana \'{"medida": "vendido", "por": "vendedor"}\''

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--usuario', required=True, help='Contesta lo que esa persona puede ver.')
        parser.add_argument('--guia', action='store_true', help='Muestra cómo se arma un pedido, tal como lo va a leer la IA.')
        parser.add_argument('pedido', nargs='?', default='')

    def handle(self, *args, **o):
        persona = get_user_model().objects.filter(username=o['usuario']).first()
        if persona is None:
            raise CommandError('Ese usuario no existe.')
        acceso = para_usuario(persona)
        if o['guia']:
            try:
                self.stdout.write(json.dumps(herramienta(acceso, o['cliente']), ensure_ascii=False, indent=1))
            except Frena as f:
                raise CommandError(f.frase) from None
            return
        try:
            pedido = json.loads(o['pedido'])
        except ValueError:
            raise CommandError('El pedido no está bien escrito.') from None
        r = responder(acceso, o['cliente'], pedido)
        self.stdout.write(f"[{r['estado']}] {r['frase']}")
        for aviso in r['avisos']:
            self.stdout.write(f'  · {aviso}')
