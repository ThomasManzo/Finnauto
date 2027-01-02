"""«Qué comprar primero»: lo que Stock dice que falta pedir, contra la plata que hay para pagarlo.

Se puede usar lo que sobra el día más justo de Cash flow: si se gasta hoy, ningún día de los próximos 30 queda en rojo.
La plata se reparte en orden, empezando por lo que se termina antes. El costo es el de la mercadería ya en depósito, con flete e impuestos.
"""
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP

from .caja_futura import mas_justo, proyectar, reunir
from .deuda import dolares
from .tablas import importe, mostrar

CERO, ENTERO, CENTAVO = Decimal(0), Decimal(1), Decimal('0.01')


def redondo(valor, moneda):
    return mostrar(valor.quantize(ENTERO, ROUND_HALF_UP), 'n', moneda).removesuffix(',00')


def cual_primero(p):
    """Lo que se termina antes, contando lo que viene. A igual tiempo, lo que más se vende."""
    return p['dias_total'] if p['dias_total'] is not None else CERO, -p['por_dia'], p['sku']


def que_comprar(cliente, hoy, productos):
    """None si no hay nada que pedir o si no se puede armar la caja."""
    pedir = sorted((p for p in productos if p['pedir']), key=cual_primero)
    r = reunir(cliente, hoy) if pedir else None
    if r is None or not r['tasa'] or all(p['costo'] is None for p in pedir):
        return None
    dias, _ = proyectar(r['grupo']['total'], r['eventos'], r['tasa'], hoy)
    justo = mas_justo(dias)
    if r['grupo']['total'] < justo['termina']:
        justo = dict(justo, fecha=hoy, termina=r['grupo']['total'])  # Lo que se cobra después no paga lo que se compra hoy.
    en_dolares = dolares(cliente, hoy, r['grupos']) or CERO
    # Los dólares que hay también pagan mercadería; si la caja en pesos queda en rojo, primero tapan ese hueco.
    sobra = justo['termina'] + max(en_dolares, CERO) * r['tasa']
    libre = max(sobra, CERO)
    queda, total, filas = libre, CERO, []
    for p in pedir:
        fila = dict(nombre=p['nombre'] or p['sku'], sku=p['sku'], unidades=mostrar(p['pedir'], 'n'), dias=None if p['dias'] is None else int(p['dias']), viene=mostrar(p['camino'], 'n') if p['camino'] else '', costo=None, alcanza=None)
        if p['costo'] is not None:
            cuesta = p['pedir'] * p['costo']
            entran = min(int((queda / (p['costo'] * r['tasa'])).to_integral_value(ROUND_FLOOR)), p['pedir']) if p['costo'] else p['pedir']
            fila.update(costo=redondo(cuesta, 'USD'), estimado=p['costo_estimado'], alcanza='si' if entran == p['pedir'] else 'parte' if entran else 'no', entran=mostrar(entran, 'n'))
            total += cuesta
            # Si uno no entra entero, lo que sobra se pone en él: lo siguiente espera.
            queda = queda - cuesta * r['tasa'] if entran == p['pedir'] else CERO
        filas.append(fila)
    pesos = (total * r['tasa']).quantize(CENTAVO, ROUND_HALF_UP)
    return dict(filas=filas, total=redondo(total, 'USD'), total_pesos=importe(pesos, 'ARS'), libre=importe(libre, 'ARS'), falta=importe(pesos - sobra, 'ARS') if pesos > sobra else None, sobra=importe(sobra - pesos, 'ARS'),
                dia=justo['fecha'], es_hoy=justo['fecha'] == hoy, sin_costo=sum(p['costo'] is None for p in pedir), importe=mostrar(pesos, 'n'), hoy=hoy, dolar=mostrar(r['tasa'], 'n', 'ARS'))
