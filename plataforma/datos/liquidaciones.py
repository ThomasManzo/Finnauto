"""«Liquidaciones»: de cada venta de Mercado Libre, cuánto tendría que entrar y cuánto liberó Mercado Pago.

Se unen por el número de pago, que está en los dos lados. Una diferencia es una pregunta para Mercado Libre, no una acusación: en Flex, lo que se paga por el envío
va por otro camino y casi siempre da distinto, así que se muestra junto y no venta por venta.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from . import models as m
from .resumen import limites_mes
from .resumen_mes import motivo_exclusion

CERO = Decimal(0)
IGUAL = Decimal(1)
PARTE, MINIMO = Decimal('0.05'), Decimal(1000)
TARDA = 35  # Con más días que estos, ya tendría que estar liberada.
FLEX = 'flex'


def meses(cliente):
    fechas = m.Venta.objects.filter(cliente=cliente, canal=m.Venta.Canal.ML, moneda='ARS').dates('fecha', 'month', order='DESC')
    return [f'{x:%Y-%m}' for x in fechas]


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
    ventas = [v for v in m.Venta.objects.filter(cliente=cliente, canal=m.Venta.Canal.ML, moneda='ARS', fecha__date__gte=desde, fecha__date__lt=hasta).order_by('fecha', 'pk').prefetch_related('items') if not motivo_exclusion(v)]
    ids, entro = {str(i) for v in ventas for i in v.ids_pago_mp}, defaultdict(Decimal)
    for externo, credito, debito in m.Liberacion.objects.filter(cliente=cliente, id_externo__in=ids).values_list('id_externo', 'credito', 'debito'):
        entro[externo] += credito - debito
    suma = defaultdict(Decimal)
    r, cuantas, mirar = dict(ventas=len(ventas)), defaultdict(int), []
    for v in ventas:
        suma['vendido'] += v.bruto
        suma['cargos'] += v.cargos
        suma['esperado'] += v.total
    for juntas in por_pago(ventas):
        v, pagos = juntas[0], {str(i) for x in juntas for i in x.ids_pago_mp}
        total = sum((x.total for x in juntas), CERO)
        liberado, falta = sum((entro[i] for i in pagos if i in entro), CERO), not pagos or any(i not in entro for i in pagos)
        suma['entro'] += liberado
        diferencia, es_flex, n = liberado - total, any(x.forma_entrega.casefold().strip() == FLEX for x in juntas), len(juntas)
        titulo = next((i.titulo for x in juntas for i in x.items.all() if i.titulo), '')
        fila = dict(venta=v.id_externo, fecha=v.fecha, titulo=titulo + f' y {n - 1} más' * (n > 1), esperado=total, entro=liberado, diferencia=diferencia)
        if falta:
            suma['pendiente'] += -diferencia
            cuantas['pendiente'] += n
            if (hoy - v.fecha.date()).days > TARDA and -diferencia >= MINIMO:
                mirar.append(dict(fila, motivo='demora'))
        elif abs(diferencia) <= IGUAL:
            cuantas['igual'] += n
        else:
            clase = 'flex' if es_flex else 'otras'
            suma[clase] += diferencia
            cuantas[clase] += n
            if not es_flex and -diferencia >= max(MINIMO, sum((x.bruto for x in juntas), CERO) * PARTE):
                mirar.append(dict(fila, motivo='menos'))
    suma['otros'] = suma['esperado'] - suma['vendido'] - suma['cargos']
    return dict(r, suma=suma, cuantas=cuantas, mirar=sorted(mirar, key=lambda f: f['diferencia']))
