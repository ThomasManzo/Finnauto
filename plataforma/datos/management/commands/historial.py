from datetime import date, datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from datos.models import Cambio, Cliente
from datos.verificacion import MODELOS


class Command(BaseCommand):
    help = 'Muestra los cambios y el estado actual, siempre dentro de un cliente.'

    def add_arguments(self, parser):
        parser.add_argument('--cliente', required=True)
        parser.add_argument('--tipo', choices=sorted(MODELOS))
        parser.add_argument('--registro', type=int)
        parser.add_argument('--buscar')
        parser.add_argument('--fuente')
        parser.add_argument('--desde')
        parser.add_argument('--hasta')
        parser.add_argument('--limite', type=int, default=50)

    def handle(self, cliente, tipo, registro, buscar, fuente, desde, hasta, limite, **opciones):
        if limite < 1 or (registro is not None and not tipo):
            raise CommandError('--registro exige --tipo; --limite debe ser positivo.')
        if not Cliente.objects.filter(codigo=cliente).exists():
            raise CommandError('El cliente no existe.')
        cambios = Cambio.objects.filter(cliente__codigo=cliente).select_related('corrida__original')
        if tipo:
            cambios = cambios.filter(tipo=tipo)
        if registro is not None:
            cambios = cambios.filter(registro=registro)
        if fuente:
            cambios = cambios.filter(corrida__fuente=fuente)
        try:
            if desde:
                cambios = cambios.filter(momento__gte=timezone.make_aware(datetime.combine(date.fromisoformat(desde), time.min)))
            if hasta:
                cambios = cambios.filter(momento__lt=timezone.make_aware(datetime.combine(date.fromisoformat(hasta) + timedelta(days=1), time.min)))
            if desde and hasta and date.fromisoformat(desde) > date.fromisoformat(hasta):
                raise ValueError
        except (ValueError, OverflowError):
            raise CommandError('Usá fechas AAAA-MM-DD, desde no posterior a hasta.') from None
        if registro is not None or buscar is not None:
            from django.db.models import Q
            filtro = Q(pk__in=[])
            for nombre, modelo in MODELOS.items():
                if tipo and tipo != nombre:
                    continue
                actuales = modelo.todos.filter(cliente__codigo=cliente)
                if registro is not None:
                    actuales = actuales.filter(pk=registro)
                if buscar is not None:
                    campo = 'clave' if nombre == 'carga' else 'publicacion' if nombre == 'publicidaddiaria' else 'id_externo'
                    if not any(f.name == campo for f in modelo._meta.fields):
                        continue
                    actuales = actuales.filter(**{campo: buscar})
                    if nombre == 'venta':
                        actuales = actuales.exclude(canal='mostrador')
                if fuente:
                    if nombre == 'carga':
                        actuales = actuales.filter(solapa=fuente)
                    elif nombre == 'cotizacion':
                        actuales = actuales.filter(origen=fuente)
                    elif nombre == 'flexmensual':
                        if fuente != 'Logistica_flex':
                            continue
                    elif nombre == 'publicidadmensual':
                        if fuente != 'Publicidad':
                            continue
                    elif fuente.startswith('Mostrador_historico '):
                        if nombre != 'venta':
                            continue
                        from datos.adaptadores.cargas_excel import claves_rango
                        from datos.models import Corrida
                        corrida = Corrida.objects.filter(cliente__codigo=cliente, fuente=fuente).order_by('-inicio', '-pk').first()
                        actuales = actuales.filter(id_externo__in=claves_rango(corrida.parametros['rango'])) if corrida else actuales.none()
                    else:
                        actuales = actuales.filter(fuente=fuente)
                ids = []
                for dato in actuales.order_by('pk'):
                    ids.append(dato.pk)
                    self.stdout.write(f'{nombre} #{dato.pk}: {"de baja" if dato.baja_en else "vigente"}; '
                                      f'alta: {dato.corrida_alta_id or "sin corrida"}; último cambio: {dato.corrida_cambio_id or "sin corrida"}.')
                filtro |= Q(tipo=nombre, registro__in=ids)
            cambios = cambios.filter(filtro)
            if buscar is not None:
                self.stdout.write('En mostrador no se conserva el comprobante del origen para buscarlo.')
        acciones = {'cambio': 'cambio', 'baja': 'baja', 'reactivacion': 'volvió'}
        total = cambios.count()
        for cambio in cambios.order_by('-momento', '-pk')[:limite]:
            original = cambio.corrida.original
            origen = f'{original.pk} ({original.fuente})' if original else 'sin original'
            self.stdout.write(f'{timezone.localtime(cambio.momento).isoformat()} | {cambio.tipo} #{cambio.registro} | '
                              f'{acciones.get(cambio.accion, cambio.accion)} | original {origen}')
            for campo in sorted(cambio.antes.keys() | cambio.despues.keys()):
                antes, despues = cambio.antes.get(campo), cambio.despues.get(campo)
                if campo == 'productos':
                    for lado, productos in (('antes', antes), ('después', despues)):
                        for producto in productos or []:
                            self.stdout.write(f'  producto {lado}: {producto["unidades"]} × {producto["titulo"]} '
                                              f'({producto["sku"] or "sin SKU"}) a {producto["precio_unitario"]} {producto["moneda"]}'
                                              + (f' [{producto["estado"]}]' if producto.get('estado') else ''))
                else:
                    self.stdout.write(f'  {campo}: {antes} → {despues}')
        if not total:
            self.stdout.write('No hay cambios para mostrar.')
        if total > limite:
            self.stdout.write(f'Hay más cambios ({total}); aumentá --limite para verlos.')
