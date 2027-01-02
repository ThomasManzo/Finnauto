"""«Liquidaciones»: de cada venta de Mercado Libre, cuánto tendría que entrar y cuánto liberó Mercado Pago.

Se unen por el número de pago, que está en los dos lados. Una diferencia es una pregunta para Mercado Libre, no una acusación: en Flex, lo que se paga por el envío
va por otro camino y casi siempre da distinto, así que se muestra junto y no venta por venta.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from . import models as m
from .resumen import limites_mes
from .resumen_mes import motivo_exclusion

CERO = Decimal(0)
IGUAL = Decimal(1)
PARTE, MINIMO = Decimal('0.05'), Decimal(1000)
CERCA = timedelta(days=10)  # Las ventas de una misma compra son del mismo momento, aunque caigan en dos meses.
TARDA = 35  # Con más días que estos, ya tendría que estar liberada.
FLEX = 'flex'
# Lo que Mercado Pago aparta hasta que se resuelve: entró y volvió a salir, pero no está perdido.
RETIENE = {'reserve_for_dispute': 'reclamo', 'reserve_for_bpp_shipping_return': 'devolucion'}


def meses(cliente):
    fechas = m.Venta.objects.filter(cliente=cliente, canal=m.Venta.Canal.ML, moneda='ARS').dates('fecha', 'month', order='DESC')
    return [f'{x:%Y-%m}' for x in fechas]


def retenciones(cliente):
    """Lo que Mercado Pago tiene apartado hoy, de cualquier mes, por número de pago. Lo que apartó y ya devolvió da cero y no aparece."""
    abiertas = {}
    for pago, que, instante, credito, debito in m.Liberacion.objects.filter(cliente=cliente, moneda='ARS', descripcion__in=RETIENE).order_by('instante', 'pk').values_list('id_externo', 'descripcion', 'instante', 'credito', 'debito'):
        f = abiertas.setdefault(pago, dict(pago=pago, desde=None, motivos=defaultdict(Decimal)))
        f['motivos'][RETIENE[que]] += debito - credito
        if sum(f['motivos'].values()) <= 0:
            f['desde'] = None
        elif not f['desde']:  # Cuenta desde que quedó plata apartada, aunque después devuelvan una parte.
            f['desde'] = timezone.localdate(instante)
    return [dict(pago=f['pago'], desde=f['desde'], importe=sum(f['motivos'].values()), motivo=max(f['motivos'], key=f['motivos'].get)) for f in abiertas.values() if f['desde']]


def retenido_hoy(cliente):
    """Las mismas, con la venta de cada una. La más grande primero."""
    filas = retenciones(cliente)
    pagos, de_quien = {f['pago'] for f in filas}, defaultdict(list)
    if pagos:
        for v in m.Venta.objects.filter(cliente=cliente, canal=m.Venta.Canal.ML).order_by('fecha', 'pk').only('pk', 'id_externo', 'fecha', 'ids_pago_mp'):
            for i in pagos.intersection(map(str, v.ids_pago_mp)):
                de_quien[i].append(v)
    for f in filas:
        suyas = de_quien[f['pago']]
        titulo = next((i.titulo for v in suyas for i in v.items.all() if i.titulo), '')
        f.update(titulo=titulo + f' y {len(suyas) - 1} más' * (len(suyas) > 1), venta=suyas[0].id_externo if suyas else '', fecha=suyas[0].fecha if suyas else None)
    return sorted(filas, key=lambda f: -f['importe'])


def por_pago(ventas):
    """Una compra de varias cosas son varias ventas con un solo pago: se miran juntas, porque lo que entra es uno."""
    grupo_de, grupos = {}, []
    for v in ventas:
        suyos = [v]
        for g in {id(g): g for i in v.ids_pago_mp if (g := grupo_de.get(str(i)))}.values():
            suyos = g + suyos
            grupos = [x for x in grupos if x is not g]
        grupos.append(suyos)
        for x in suyos:
            grupo_de.update({str(i): suyos for i in x.ids_pago_mp})
    return grupos


def del_mes(cliente, mes, hoy):
    desde, hasta = limites_mes(mes)
    todas = [v for v in m.Venta.objects.filter(cliente=cliente, canal=m.Venta.Canal.ML, moneda='ARS', fecha__date__gte=desde - CERCA, fecha__date__lt=hasta + CERCA).order_by('fecha', 'pk').prefetch_related('items') if not motivo_exclusion(v)]
    ventas = [v for v in todas if desde <= timezone.localdate(v.fecha) < hasta]
    suyas = {v.pk for v in ventas}
    grupos = [g for g in por_pago(todas) if any(v.pk in suyas for v in g)]
    ids, entro = {str(i) for g in grupos for v in g for i in v.ids_pago_mp}, defaultdict(Decimal)
    retenido = defaultdict(Decimal)
    for externo, que, credito, debito in m.Liberacion.objects.filter(cliente=cliente, moneda='ARS', id_externo__in=ids).values_list('id_externo', 'descripcion', 'credito', 'debito'):
        entro[externo] += credito - debito
        if que in RETIENE:
            retenido[externo] += debito - credito
    suma = defaultdict(Decimal)
    r, cuantas, mirar = dict(ventas=len(ventas)), defaultdict(int), []
    for v in ventas:
        suma['vendido'] += v.bruto
        suma['cargos'] += v.cargos
        suma['esperado'] += v.total
    for g in grupos:
        juntas, pagos = [x for x in g if x.pk in suyas], {str(i) for x in g for i in x.ids_pago_mp}
        v, total, de_todas = juntas[0], sum((x.total for x in juntas), CERO), sum((x.total for x in g), CERO)
        liberado, falta = sum((entro[i] for i in pagos if i in entro), CERO), not pagos or any(i not in entro for i in pagos)
        apartado = sum((max(retenido[i], CERO) for i in pagos if i in retenido), CERO)
        if len(juntas) < len(g) and de_todas:  # El mismo pago cubre ventas de otro mes: a cada mes, su parte.
            liberado, apartado = ((x * total / de_todas).quantize(Decimal('0.01')) for x in (liberado, apartado))
        suma['entro'] += liberado
        diferencia, es_flex, n = liberado - total, any(x.forma_entrega.casefold().strip() == FLEX for x in juntas), len(juntas)
        titulo = next((i.titulo for x in juntas for i in x.items.all() if i.titulo), '')
        fila = dict(venta=v.id_externo, fecha=v.fecha, titulo=titulo + f' y {n - 1} más' * (n > 1), esperado=total, entro=liberado, diferencia=diferencia)
        if apartado:  # Va aparte, en «Retenido hoy»; lo que quede de diferencia sigue el camino de siempre.
            suma['retenido'] += apartado
            cuantas['retenido'] += n
            diferencia += apartado
            fila['diferencia'] = diferencia
        if falta:
            suma['pendiente'] += -diferencia
            cuantas['pendiente'] += n
            if (hoy - timezone.localdate(v.fecha)).days > TARDA and -diferencia >= MINIMO:
                mirar.append(dict(fila, motivo='demora'))
        elif abs(diferencia) <= IGUAL:
            cuantas['igual'] += n * (not apartado)
        else:
            clase = 'flex' if es_flex else 'otras'
            suma[clase] += diferencia
            cuantas[clase] += n
            if not es_flex and -diferencia >= max(MINIMO, sum((x.bruto for x in juntas), CERO) * PARTE):
                mirar.append(dict(fila, motivo='menos'))
    suma['otros'] = suma['esperado'] - suma['vendido'] - suma['cargos']
    return dict(r, suma=suma, cuantas=cuantas, mirar=sorted(mirar, key=lambda f: f['diferencia']))
