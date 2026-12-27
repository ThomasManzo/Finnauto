import getpass
import sys
import warnings
from datetime import datetime, timezone as zona

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from datos import permisos
from datos.bajadas import Fallo
from datos.models import Cliente


@sensitive_variables()
def oculto(pregunta):
    if not sys.stdin.isatty():
        return sys.stdin.readline()
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        try:
            return getpass.getpass(pregunta)
        except getpass.GetPassWarning:
            raise CommandError('Esta terminal no puede ocultar lo que se escribe: no se guardó nada.') from None


class Command(BaseCommand):
    help = 'Permisos de Mercado Libre, Mercado Pago y Tiendanube. Nunca muestra claves.'

    def add_arguments(self, parser):
        acciones = parser.add_subparsers(dest='accion', required=True)
        a = acciones.add_parser('aplicacion', help='Cargar el número y la clave de la aplicación de la plataforma.')
        a.add_argument('--fuente', required=True, choices=permisos.RENOVABLES)
        a = acciones.add_parser('link', help='El link para que el cliente autorice.')
        a.add_argument('--fuente', required=True, choices=permisos.RENOVABLES)
        a = acciones.add_parser('canjear', help='Cargar el código que devolvió el link. Vence a los 10 minutos.')
        a.add_argument('--fuente', required=True, choices=permisos.RENOVABLES)
        a.add_argument('--cliente', required=True)
        a.add_argument('--cambiar-cuenta', action='store_true')
        a = acciones.add_parser('copiar-tiendanube', help='Copiar el permiso que ya está en el llavero de esta Mac.')
        a.add_argument('--cliente', required=True)
        a.add_argument('--llavero', required=True, help='Nombre del cliente en el llavero.')
        a.add_argument('--cambiar-cuenta', action='store_true')
        a = acciones.add_parser('estado')
        a.add_argument('--cliente', required=True)

    def mostrar(self, fuente, r):
        if not r['hay']:
            self.stdout.write(f'{permisos.NOMBRES[fuente]}: falta autorizar.')
            return
        vence = 'no vence'
        if r['vence'] is not None:
            vence = 'vence ' + timezone.localtime(datetime.fromtimestamp(r['vence'], zona.utc)).strftime('%d/%m/%Y %H:%M')
            vence += ' y se renueva solo' if r['se_renueva'] else ' y NO se renueva: falta tildar Refresh Token en la aplicación'
        self.stdout.write(f"{permisos.NOMBRES[fuente]}: autorizada la cuenta {r['cuenta']}; {vence}.")

    @sensitive_variables()
    def handle(self, accion, fuente=None, cliente=None, **opciones):
        if cliente:
            codigo, cliente = cliente, Cliente.objects.filter(codigo=cliente, activo=True).first()
            if not cliente:
                raise CommandError('El cliente no existe o está inactivo.')
        try:
            if accion == 'aplicacion':
                self.stdout.write('Tiene que ser la aplicación nueva de la plataforma. Si se carga la que usa hoy la Mac, '
                                  'las dos se anulan los permisos entre sí.')
                permisos.guardar_aplicacion(fuente, oculto('Número de aplicación (no se ve al escribir): '), oculto('Clave secreta (no se ve): '))
                self.stdout.write('Aplicación guardada.')
            elif accion == 'link':
                self.stdout.write(permisos.link(fuente))
            elif accion == 'canjear':
                self.mostrar(fuente, permisos.autorizar(cliente, fuente, oculto('Código (no se ve): '), opciones['cambiar_cuenta']))
            elif accion == 'copiar-tiendanube':
                self.mostrar('tiendanube', permisos.copiar_tiendanube(cliente, opciones['llavero'], opciones['cambiar_cuenta']))
            else:
                for f in permisos.FUENTES:
                    self.mostrar(f, permisos.resumen(permisos.leer(cliente, f)))
        except Fallo as error:
            raise CommandError(str(error)) from None
