from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from datos.auditoria import registrar
from datos.bajadas import Fallo, candado, confirmar_bajas
from datos.conectores import ARCHIVOS
from datos.models import Bajada, Cliente, Corrida


class Command(BaseCommand):
    help = 'Activa, pausa o consulta una bajada por cliente.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--fuente', required=True, choices=ARCHIVOS)
        acciones = parser.add_mutually_exclusive_group()
        for accion in ('activar', 'pausar', 'reintentar'):
            acciones.add_argument('--' + accion, action='store_true')
        acciones.add_argument('--confirmar-bajas', type=int, metavar='CORRIDA')

    def handle(self, cliente, fuente, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if not destino:
            raise CommandError('El cliente no existe o está inactivo.')
        accion = next((a for a in ('activar', 'pausar', 'reintentar', 'confirmar_bajas') if opciones[a]), None)
        if not accion:
            b = Bajada.objects.filter(cliente=destino, fuente=fuente).first()
            self.stdout.write(f'{fuente}: ' + (f'{"activa" if b.activa else "pausada"}; último intento: {b.ultimo_intento}; último éxito: {b.ultimo_exito}; fallos seguidos: {b.fallos_seguidos}; próximo intento: {b.proximo_intento}; {b.motivo}' if b else 'inactiva, sin intentos.'))
            return
        with candado(destino, fuente) as tomado:
            if not tomado:
                raise CommandError('Hay una corrida trabajando; intentá de nuevo cuando termine.')
            try:
                with transaction.atomic():
                    Cliente.objects.select_for_update().get(pk=destino.pk)
                    b, _ = Bajada.objects.get_or_create(cliente=destino, fuente=fuente)
                    if accion == 'confirmar_bajas':
                        ok = confirmar_bajas(b, opciones[accion])
                    else:
                        ok = True
                        if accion == 'activar':
                            if not b.activa:
                                ahora = timezone.now()
                                Corrida.objects.update_or_create(cliente=destino, fuente=fuente, es_control=True,
                                    defaults=dict(inicio=ahora, fin=ahora, estado='ok', original=None,
                                                  mensaje='', detalle_control={'origen': 'plataforma', 'esperando': True}))
                            b.activa = True
                        elif accion == 'pausar':
                            b.activa = False
                            ahora = timezone.now()
                            Corrida.objects.update_or_create(cliente=destino, fuente=fuente, es_control=True,
                                defaults=dict(inicio=ahora, fin=ahora, estado='ok', original=None,
                                              detalle_control={'origen': 'plataforma', 'pausada': True}))
                        b.proximo_intento = None
                        b.save()
                    registrar('bajada_' + accion, cliente_id=destino.pk, modelo='Bajada',
                              detalle={'fuente': fuente, 'corrida': opciones['confirmar_bajas'], 'ok': ok})
            except Fallo as error:
                raise CommandError(str(error)) from None
        if not ok:
            raise CommandError('No se pudo confirmar; revisá las corridas del intento.')
        self.stdout.write(f'{fuente}: cambio registrado.')
