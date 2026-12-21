import getpass
import sys
import warnings

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.views.decorators.debug import sensitive_variables

from datos.models import Cliente, Secreto
from datos.secretos import ErrorSecreto, borrar_secreto, claves, guardar_secreto, rotar_secretos


class ParserSecreto(CommandParser):
    def error(self, message):
        # Un argumento escrito por error podría contener el valor: no lo repetimos.
        raise CommandError('Argumentos inválidos. Consultá secreto --help; el valor se ingresa por teclado o stdin.')


class Command(BaseCommand):
    help = 'Guardar, listar, rotar o borrar secretos. Nunca muestra valores.'

    def create_parser(self, *args, **kwargs):
        parser = super().create_parser(*args, **kwargs)
        parser.error = ParserSecreto.error.__get__(parser)
        return parser

    def add_arguments(self, parser):
        comandos = parser.add_subparsers(dest='accion', required=True, parser_class=ParserSecreto)
        for accion in ('guardar', 'borrar'):
            sub = comandos.add_parser(accion)
            destino = sub.add_mutually_exclusive_group(required=True)
            destino.add_argument('--cliente')
            destino.add_argument('--general', action='store_true')
            sub.add_argument('--nombre', required=True)
            if accion == 'borrar':
                sub.add_argument('--confirmar', action='store_true')
        comandos.add_parser('listar')
        comandos.add_parser('rotar')

    @sensitive_variables()
    def handle(self, *args, **opciones):
        try:
            claves()
            accion = opciones['accion']
            cliente = None
            if opciones.get('cliente') is not None and not opciones['cliente'].strip():
                # Un código vacío no puede caer en el secreto general: ese se pide con --general.
                raise CommandError('Indicá el código del cliente, o --general para el secreto general.')
            if opciones.get('cliente'):
                try:
                    cliente = Cliente.objects.get(codigo=opciones['cliente'])
                except Cliente.DoesNotExist:
                    raise CommandError('No existe ese cliente.') from None
            nombre = opciones.get('nombre')
            if accion == 'guardar':
                if sys.stdin.isatty():
                    # Si la terminal no puede ocultar lo que se escribe, cancelamos antes de leer.
                    with warnings.catch_warnings():
                        warnings.simplefilter('error', getpass.GetPassWarning)
                        try:
                            valor = getpass.getpass('Valor del secreto: ')
                        except getpass.GetPassWarning:
                            raise CommandError('Esta terminal no puede ocultar el valor: no se guardó nada.') from None
                else:
                    valor = sys.stdin.read().rstrip('\r\n')
                guardar_secreto(cliente, nombre, valor)
                self.stdout.write('Secreto guardado.')
            elif accion == 'listar':
                for secreto in Secreto.objects.select_related('cliente').order_by('cliente_id', 'nombre'):
                    self.stdout.write(f'{secreto.nombre} | {secreto.cliente.codigo if secreto.cliente else "general"} | '
                                      f'{secreto.version_clave} | {secreto.creado} | {secreto.actualizado}')
            elif accion == 'rotar':
                self.stdout.write(f'Secretos rotados: {rotar_secretos()}.')
            elif not opciones['confirmar']:
                self.stdout.write(f'Se borraría {nombre} de {cliente.codigo if cliente else "general"}. Usá --confirmar.')
            else:
                self.stdout.write(f'Secretos borrados: {borrar_secreto(cliente, nombre)}.')
        except ErrorSecreto as error:
            raise CommandError(str(error)) from None
