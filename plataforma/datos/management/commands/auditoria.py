from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from datos.auditoria import registrar
from datos.models import Cliente, RegistroAcceso


def limpio(texto):
    # Un nombre con saltos de línea podría simular renglones falsos del registro.
    return ''.join(c if c.isprintable() else repr(c)[1:-1] for c in str(texto))


class Command(BaseCommand):
    help = 'Consultar el registro de accesos, del más nuevo al más viejo.'

    def add_arguments(self, parser):
        for campo in ('cliente', 'usuario', 'accion', 'desde', 'hasta'):
            parser.add_argument('--' + campo)
        parser.add_argument('--limite', type=int, default=50)

    def handle(self, *args, **opciones):
        if opciones['limite'] < 1:
            raise CommandError('El límite debe ser mayor que cero.')
        registros = RegistroAcceso.objects.select_related('cliente').order_by('-momento', '-pk')
        cid = None
        if opciones['cliente']:
            cid = Cliente.objects.filter(codigo=opciones['cliente']).values_list('pk', flat=True).first()
            if cid is None:
                raise CommandError('No existe ese cliente.')
            registros = registros.filter(Q(cliente_id=cid) | Q(detalle__cliente_id=cid) |
                                         Q(detalle__cliente_solicitado=cid))
        for opcion, campo in [('usuario', 'nombre_usuario'), ('accion', 'accion')]:
            if opciones[opcion]:
                registros = registros.filter(**{campo: opciones[opcion]})
        for opcion in ('desde', 'hasta'):
            if opciones[opcion]:
                try:
                    dia = date.fromisoformat(opciones[opcion])
                    if opcion == 'hasta':
                        dia += timedelta(days=1)
                    limite = datetime.combine(dia, time.min, ZoneInfo('America/Argentina/Buenos_Aires'))
                except ValueError:
                    raise CommandError('Las fechas van como AAAA-MM-DD.') from None
                registros = registros.filter(**{'momento__gte' if opcion == 'desde' else 'momento__lt': limite})
        filas = list(registros[:opciones['limite'] + 1])
        for fila in filas[:opciones['limite']]:
            self.stdout.write(f'{timezone.localtime(fila.momento):%Y-%m-%d %H:%M:%S} | {limpio(fila.nombre_usuario)} | '
                              f'{fila.origen} | {fila.accion.replace("_", " ")} | '
                              f'{fila.cliente.codigo if fila.cliente else "sin cliente asociado"} | '
                              f'{fila.modelo} | {fila.filas} filas | IP: {fila.ip or "sin IP"} | {limpio(fila.detalle)}')
        if len(filas) > opciones['limite']:
            self.stdout.write('Hay más registros; aumentá --limite o ajustá los filtros.')
        registrar('consulta', cliente_id=cid, modelo='registroacceso', filas=min(len(filas), opciones['limite']))
