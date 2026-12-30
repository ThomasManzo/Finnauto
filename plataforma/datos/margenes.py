"""«Márgenes»: cuánto deja cada producto y qué pasa si sube el costo.

Margen = lo que queda de la venta después de lo que descuenta el canal, menos la mercadería. Todo sin IVA, con las tasas que cargó el cliente.
Es la misma definición del tablero de e-commerce, antes de Flex, publicidad e impuestos. No cambia ningún precio: solo muestra la cuenta.
"""
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

from django.utils import timezone

from . import models as m
from .resumen_mes import COMISION_TN, bruto_valido, estimar_tiendanube, motivo_exclusion, repartir
from .stock import FACTOR, calcular, catalogo, parametro
from .tablas import importe, mostrar
from .ventas import partes_de_la_venta

CERO, UNO = Decimal(0), Decimal(1)
PERIODOS = 30, 90
TOPE = 300  # Un costo que se multiplica por más de cuatro es un error de tipeo.


def tasas(cliente):
    """(IVA de las ventas, IVA de lo que descuenta el canal). None si el cliente no las cargó: no se supone ninguna."""
    cargadas = {d['parametro']: Decimal(d['tasa']) for d in m.Carga.objects.filter(cliente=cliente, solapa='Impuestos_parametros').values_list('datos', flat=True) if d.get('tasa') not in (None, '')}
    return tuple(cargadas.get(k) for k in ('iva_ventas', 'iva_cargos_ml'))


def dolar(cliente, hoy):
    return m.Cotizacion.objects.filter(cliente=cliente, tipo=m.Cotizacion.Tipo.OFICIAL, moneda_base='USD', moneda='ARS', fecha__lte=hoy).order_by('-fecha', '-pk').values_list('venta', flat=True).first()


def vendido(cliente, desde, hasta):
    """{producto: unidades, venta, comisiones que van con el precio y descuentos fijos}, con lo que quedó en pie. Los descuentos van en positivo."""
    oficial, comision = catalogo(cliente)[1], parametro(cliente, COMISION_TN)
    suma, sin_neto = defaultdict(lambda: dict(unidades=CERO, venta=CERO, comision=CERO, fijo=CERO)), 0
    ventas = m.Venta.objects.filter(cliente=cliente, moneda='ARS', fecha__date__gte=desde, fecha__date__lte=hasta).prefetch_related('items')
    for v in ventas:
        partes = [] if motivo_exclusion(v) else partes_de_la_venta(v)
        if not partes or partes[0][0] is None:
            continue  # El mostrador se carga por importe, sin decir qué producto fue.
        if v.canal == v.Canal.TN:
            neto = v.neto_cobrado if v.neto_cobrado is not None else None if comision is None else estimar_tiendanube(v, comision)
            proporcional = bruto_valido(v) - neto if neto is not None else None
        else:
            neto, proporcional = v.total, -v.cargos
        if neto is None:
            sin_neto += 1
            continue
        plata = [p for _, p, _ in partes]
        pesos = plata if sum(plata) else [Decimal(u) for _, _, u in partes]
        for (item, venta, unidades), suya, queda in zip(partes, repartir(proporcional, pesos), repartir(neto, pesos)):
            s = suma[oficial(item.sku)]
            s['unidades'] += unidades
            s['venta'] += venta
            s['comision'] += suya
            s['fijo'] += venta - queda - suya
    return suma, sin_neto


def cuenta(s, costo, iva_venta, iva_canal, sube=CERO):
    """La cuenta de un producto, por unidad y en pesos. `sube`: cuánto más cuesta (0,10 es un 10 %)."""
    u = s['unidades']
    precio, comision, fijo = s['venta'] / u, s['comision'] / u, s['fijo'] / u
    queda = precio / (UNO + iva_venta) - (comision + fijo) / (UNO + iva_canal)
    r = dict(precio=precio, queda=queda, costo=costo, margen=None, parte=None)
    if costo is None or precio <= 0:
        return r
    margen = queda - costo
    r.update(margen=margen, parte=margen / (precio / (UNO + iva_venta)))
    if sube:
        nuevo = costo * (UNO + sube)
        # Al subir el precio, la comisión sube con él y el envío no. Se busca el precio que deja el mismo porcentaje.
        por_peso = UNO / (UNO + iva_venta) - comision / precio / (UNO + iva_canal)
        divide = por_peso - margen / precio
        r.update(con_suba=queda - nuevo, parte_con_suba=(queda - nuevo) / (precio / (UNO + iva_venta)),
                 mantener=(nuevo + fijo / (UNO + iva_canal)) / divide if divide > 0 else None)
    return r


def leer_suba(texto):
    limpio = (texto or '').strip().replace(',', '.')
    if not re.fullmatch(r'\d{1,3}(\.\d{1,2})?', limpio) or not 0 < Decimal(limpio) <= TOPE:
        return CERO
    return Decimal(limpio) / 100


def pantalla_margenes(cliente, dias='', sube=''):
    hoy = timezone.localdate()
    dias = int(dias) if dias in map(str, PERIODOS) else PERIODOS[0]
    (iva_venta, iva_canal), cambio, suba = tasas(cliente), dolar(cliente, hoy), leer_suba(sube)
    if None in (iva_venta, iva_canal):
        return dict(error='Falta cargar el IVA de las ventas y de los cargos.')
    if cambio is None:
        return dict(error='Falta el dólar para pasar los costos a pesos.')
    productos, _, ultimo = calcular(cliente, hoy, None, parametro(cliente, FACTOR))
    if ultimo is None:
        return dict(error='Todavía no hay ventas.')
    ficha, nombres = {p['sku']: p for p in productos}, catalogo(cliente)[0]
    suma, sin_neto = vendido(cliente, ultimo - timedelta(days=dias - 1), ultimo)
    entero = lambda v: None if v is None else mostrar(v.quantize(UNO, ROUND_HALF_UP), 'n', 'ARS').removesuffix(',00')
    porciento = lambda v: None if v is None else f"{(v * 100).quantize(Decimal('0.1'), ROUND_HALF_UP)} %".replace('.', ',')
    redondo = lambda v: v.quantize(Decimal('0.01'), ROUND_HALF_UP)
    filas, total, venta, menos = [], CERO, CERO, CERO
    for sku, s in suma.items():
        if not s['unidades']:
            continue
        p = ficha.get(sku, {})
        costo = p['costo'] * cambio if p.get('costo') is not None else None
        c = cuenta(s, costo, iva_venta, iva_canal, suba)
        if c['margen'] is not None:
            total += c['margen'] * s['unidades']
            venta += s['venta'] / (UNO + iva_venta)
            menos += costo * suba * s['unidades']
        filas.append(dict(sku=sku, nombre=nombres.get(sku) or 'No está en Productos', unidades=mostrar(s['unidades'], 'n').removesuffix(',00'), orden=(c['margen'] is None, -(c['margen'] or CERO) * s['unidades'], sku), estimado=bool(p.get('costo_estimado')),
                          precio=entero(c['precio']), queda=entero(c['queda']), costo=entero(costo), margen=entero(c['margen']), parte=porciento(c['parte']), pierde=c['margen'] is not None and c['margen'] < 0,
                          con_suba=entero(c.get('con_suba')), parte_con_suba=porciento(c.get('parte_con_suba')), pierde_con_suba=(c.get('con_suba') or CERO) < 0,
                          mantener=None if c.get('mantener') is None else mostrar(c['mantener'].quantize(UNO, ROUND_CEILING), 'n', 'ARS').removesuffix(',00')))
    filas.sort(key=lambda f: f['orden'])
    return dict(filas=filas, dias=dias, periodos=PERIODOS, hasta=ultimo, sube=sube.strip().replace('.', ',') if suba else '', total=importe(redondo(total), 'ARS'), parte=porciento(total / venta) if venta else None, menos=suba and importe(redondo(menos), 'ARS'),
                pierden=sum(f['pierde'] for f in filas), pierden_con_suba=sum(f['pierde_con_suba'] for f in filas), sin_costo=sum(f['margen'] is None for f in filas), sin_neto=sin_neto, dolar=mostrar(cambio, 'n', 'ARS'))
