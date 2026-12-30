"""Conectar ARCA (ambiente de prueba): armar el pedido, cargar el certificado y probar."""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from datos import arca


class Command(BaseCommand):
    help = 'pedir: arma la clave y el pedido para subir a ARCA. certificado: guarda lo que devuelve ARCA. probar: mira que conteste.'

    def add_arguments(self, parser):
        partes = parser.add_subparsers(dest='accion', required=True)
        pedir = partes.add_parser('pedir')
        pedir.add_argument('--cuit', required=True, help='El de la persona que entra a ARCA')
        pedir.add_argument('--salida', required=True, help='Dónde dejar el pedido (.csr)')
        pedir.add_argument('--de-nuevo', action='store_true', help='Reemplaza la clave anterior')
        partes.add_parser('certificado').add_argument('archivo')
        probar = partes.add_parser('probar')
        probar.add_argument('--cuit', required=True, help='El de la empresa que factura')
        probar.add_argument('--punto', type=int, required=True)

    def handle(self, *args, accion, **o):
        try:
            if accion == 'pedir':
                Path(o['salida']).expanduser().write_bytes(arca.pedir_certificado(''.join(c for c in o['cuit'] if c.isdigit()), de_nuevo=o['de_nuevo']))
                self.stdout.write('Listo. Ese archivo se sube a ARCA; la clave quedó guardada acá, cifrada.')
            elif accion == 'certificado':
                hasta = arca.cargar_certificado(Path(o['archivo']).expanduser().read_bytes())
                self.stdout.write(f'Certificado guardado. Vale hasta el {hasta:%d/%m/%Y}.')
            else:
                self.stdout.write(f"ARCA contesta. Última factura C de ese punto de venta: {arca.ultimo(''.join(c for c in o['cuit'] if c.isdigit()), o['punto'], 11)}.")
        except (arca.ErrorArca, OSError) as e:
            raise CommandError(str(e)) from None
