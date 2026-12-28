from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from datos.auditoria import registrar
from datos.bajadas import OCUPADA, Fallo, cambiar, candado, confirmar_bajas, turno
from datos.conectores import ARCHIVOS
from datos.models import Bajada, Cliente


class Command(BaseCommand):
    help = 'Activa, pausa o consulta una bajada por cliente.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--fuente', required=True, choices=ARCHIVOS)
        acciones = parser.add_mutually_exclusive_group()
        for accion in ('activar', 'pausar', 'reintentar'):
            acciones.add_argument('--' + accion, action='store_true')
        acciones.add_argument('--confirmar-bajas', type=int, metavar='CORRIDA')

    def confirmar(self, destino, fuente, corrida):
        with candado(destino, fuente) as tomado:
            if not tomado:
                raise Fallo(OCUPADA)
            with transaction.atomic():
                Cliente.objects.select_for_update().get(pk=destino.pk)
                b, _ = Bajada.objects.get_or_create(cliente=destino, fuente=fuente)
                ok = confirmar_bajas(b, corrida)
                b.proximo_intento = None
                b.save()
                registrar('bajada_confirmar_bajas', cliente_id=destino.pk, modelo='bajada', detalle={'fuente': fuente, 'corrida': corrida, 'ok': ok})
        if not ok:
            raise Fallo('No se pudo confirmar; revisá las corridas del intento.')

    def handle(self, cliente, fuente, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if not destino:
            raise CommandError('El cliente no existe o está inactivo.')
        accion = next((a for a in ('activar', 'pausar', 'reintentar') if opciones[a]), None)
        try:
            if accion:
                with turno(destino):
                    cambiar(destino, [fuente], accion)
            elif opciones['confirmar_bajas'] is not None:
                self.confirmar(destino, fuente, opciones['confirmar_bajas'])
            else:
                b = Bajada.objects.filter(cliente=destino, fuente=fuente).first()
                self.stdout.write(f'{fuente}: ' + (f'{"activa" if b.activa else "pausada"}; último intento: {b.ultimo_intento}; último éxito: {b.ultimo_exito}; fallos seguidos: {b.fallos_seguidos}; próximo intento: {b.proximo_intento}; {b.motivo}' if b else 'inactiva, sin intentos.'))
                return
        except Fallo as error:
            raise CommandError(str(error)) from None
        self.stdout.write(f'{fuente}: cambio registrado.')
