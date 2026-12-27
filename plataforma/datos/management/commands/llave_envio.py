import re

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from datos.auditoria import registrar
from datos.models import Cliente, LlaveEnvio
from datos.recepcion import PAQUETES


class Command(BaseCommand):
    help = 'Habilita una computadora para mandar archivos. La llave se crea en ella; acá se carga solo su huella, que no es secreta.'

    def add_arguments(self, parser):
        acciones = parser.add_subparsers(dest='accion', required=True)
        a = acciones.add_parser('habilitar')
        a.add_argument('--cliente', required=True)
        a.add_argument('--nombre', required=True, help='Qué computadora es. Por ejemplo: notebook de administración.')
        a.add_argument('--huella', required=True, help='La que muestra enviar.py --crear-llave en esa computadora.')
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
            if not llaves.filter(nombre=nombre, activa=True).update(activa=False):
                raise CommandError('No hay una llave habilitada con ese nombre.')
            registrar('llave_apagada', cliente_id=destino.pk, modelo='llaveenvio', filas=1, detalle={'nombre': nombre})
            self.stdout.write('Apagada: esa computadora ya no puede mandar nada.')
            return
        if not re.fullmatch('[0-9a-f]{64}', huella):
            raise CommandError('Eso no es una huella: son 64 letras y números.')
        try:
            with transaction.atomic():
                # Si la computadora se cambió, su nombre pasa a la llave nueva y la vieja deja de servir.
                LlaveEnvio.objects.update_or_create(cliente=destino, nombre=nombre,
                                                    defaults=dict(huella=huella, tipos=sorted(set(tipos)), activa=True, contactos={}, con_problemas=[], creada=timezone.now()))
                registrar('llave_habilitada', cliente_id=destino.pk, modelo='llaveenvio', filas=1, detalle={'nombre': nombre, 'tipos': tipos})
        except IntegrityError:
            raise CommandError('Esa huella ya está en uso: cada computadora tiene que tener la suya.') from None
        self.stdout.write('Habilitada.')
