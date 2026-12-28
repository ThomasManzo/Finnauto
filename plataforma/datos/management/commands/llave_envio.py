from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from datos import computadoras
from datos.bajadas import Fallo
from datos.models import Cliente, LlaveEnvio
from datos.recepcion import PAQUETES


class Command(BaseCommand):
    help = 'Habilita una computadora para mandar archivos. La llave se crea en ella; acá se carga solo su huella, que no es secreta.'

    def add_arguments(self, parser):
        acciones = parser.add_subparsers(dest='accion', required=True)
        a = acciones.add_parser('habilitar')
        a.add_argument('--cliente', required=True)
        a.add_argument('--nombre', required=True, help='Qué computadora es. Por ejemplo: notebook de administración.')
        a.add_argument('--huella', required=True, help='El código que muestra enviar.py --crear-llave en esa computadora.')
        a.add_argument('--tipos', required=True, nargs='+', choices=PAQUETES)
        a = acciones.add_parser('apagar')
        a.add_argument('--cliente', required=True)
        a.add_argument('--nombre', required=True)
        a = acciones.add_parser('ver')
        a.add_argument('--cliente', required=True)

    def handle(self, accion, cliente, nombre='', huella='', tipos=(), **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError('El cliente no existe o está inactivo.')
        llaves = LlaveEnvio.objects.filter(cliente=destino)
        if accion == 'ver':
            for l in llaves.order_by('nombre'):
                cuando = lambda t: f'último contacto {timezone.localtime(parse_datetime(l.contactos[t])):%d/%m/%Y %H:%M}' if t in l.contactos else 'todavía no se comunicó'
                self.stdout.write(f"{l.nombre}: {'habilitada' if l.activa else 'APAGADA'}\n" + '\n'.join(
                    f"   {t}: {cuando(t)}{'; lo último no entró bien' if t in l.con_problemas else ''}." for t in l.tipos))
            return
        if accion == 'apagar':
            self.hacer(computadoras.apagar, destino, nombre)
            self.stdout.write('Apagada: esa computadora ya no puede mandar nada.')
            return
        self.hacer(computadoras.habilitar, destino, nombre, huella, tipos, cambiar=True)
        self.stdout.write('Habilitada.')

    def hacer(self, que, *args, **opciones):
        try:
            que(*args, **opciones)
        except Fallo as fallo:
            raise CommandError(str(fallo)) from None
