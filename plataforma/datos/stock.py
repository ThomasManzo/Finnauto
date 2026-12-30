"""«Stock»: cuánto queda de cada producto, para cuántos días alcanza y qué viene en camino.

Es una cuenta, no un conteo: último conteo + lo que llegó después − lo vendido después − las mermas después.
Usa los mismos criterios que ya se validaron en el tablero de e-commerce. Está escrito para que lo que falte se vea: nada se completa con un supuesto.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import re

from django.db.models import Max, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from . import models as m
from .cargas import normalizar
from .inicio import YA_LLEGO, dia_y_mes
from .resumen import ventas_atrasadas
from .tablas import importe, mostrar

DIAS_VENTA = 30        # El ritmo de venta se mide con los últimos 30 días…
DIAS_SIN_VENTA = 60    # …y si no vendió nada, con 60. Sin ventas en 60 días, está parado.
DIAS_PARADO = 365      # También está parado lo que alcanza para más de un año.
PLAZO, FACTOR = 'plazo_reposicion', 'factor_costo'
PLAZO_MAXIMO = 730
# Vale el estado de la venta y el del producto: en un paquete se puede cancelar uno solo.
# En Tiendanube, una venta con el pago reintegrado (refunded) o anulado (voided) también vuelve. Un reintegro parcial no dice qué producto volvió: sigue contando.
NO_VENDIDO = Q(*[(f'{campo}__icontains', e) for campo in ('venta__estado', 'estado') for e in ('cancel', 'anulad', 'devuelt', 'voided')],
               *[('venta__estado__iexact', e) for e in ('refunded', 'reintegrada', 'reembolsada')], _connector=Q.OR)
ESTADOS = (('pedir', 'Pedir'), ('agotado', 'Sin stock'), ('sin_conteo', 'Sin conteo'), ('bien', 'Alcanza'), ('parado', 'Parado'), ('llega', 'Por llegar'), ('nada', 'Sin stock ni ventas'))
CERO = Decimal(0)


def codigo(texto):
    """AB-12, ab 12 y AB12 son el mismo producto."""
    return re.sub(r'[\s\-_.]', '', str(texto or '').upper())


def parametro(cliente, nombre):
    return m.ParametroCliente.objects.filter(cliente=cliente, nombre=nombre).values_list('valor', flat=True).first()


def cargas(cliente, solapa):
    from .compras import renglones  # Usa funciones de acá.
    filas = list(m.Carga.objects.filter(cliente=cliente, solapa=solapa).order_by('pk').values_list('datos', flat=True))
    return filas + renglones(cliente, solapa) if solapa in ('Contenedores', 'Contenedor_productos') else filas


def catalogo(cliente):
    """Los productos cargados: {código: nombre}, cómo llevar cualquier código al oficial, y cuáles están inactivos."""
    nombres, alias, inactivos = {}, {}, set()
    for d in cargas(cliente, 'Productos'):
        propio = codigo(d['sku'])
        nombres[propio] = d['producto']
        if d.get('activo') is False:
            inactivos.add(propio)
        alias.update({codigo(a): propio for a in (d.get('alias') or '').split(',') if codigo(a)})
    # Un código oficial le gana a un alias mal cargado.
    alias.update({c: c for c in nombres})
    oficial = lambda texto: alias.get(codigo(texto), codigo(texto))
    return nombres, oficial, inactivos


def nombres_de_productos(cliente):
    return catalogo(cliente)[:2]


def calcular(cliente, hoy, plazo, factor):
    """Un renglón por producto activo, contado o en camino. Devuelve también las ventas con un código que no está en Productos."""
    nombres, oficial, inactivos = catalogo(cliente)

    # El último conteo de cada producto; si se contó en varias ubicaciones ese día, se suman.
    conteos = defaultdict(lambda: defaultdict(Decimal))
    for d in cargas(cliente, 'Stock_conteo'):
        if date.fromisoformat(d['fecha']) <= hoy:
            conteos[oficial(d['sku'])][date.fromisoformat(d['fecha'])] += Decimal(d['unidades'])
    contado = {sku: max(por_fecha) for sku, por_fecha in conteos.items()}

    contenedores = {normalizar(d['contenedor']): d for d in cargas(cliente, 'Contenedores')}
    llegaron, viene, costo, fob = defaultdict(Decimal), defaultdict(list), defaultdict(list), defaultdict(list)
    for d in cargas(cliente, 'Contenedor_productos'):
        sku, unidades, c = oficial(d['sku']), Decimal(d['unidades']), contenedores.get(normalizar(d['contenedor']))
        if c is None:
            continue  # No está en Contenedores: no se sabe si viene, si ya llegó o si se canceló. La pantalla lo nombra.
        estado, real = normalizar(c.get('estado')).casefold(), c.get('llegada_real')
        if real and sku in contado and contado[sku] < date.fromisoformat(real) <= hoy:
            llegaron[sku] += unidades
        if not real and estado not in YA_LLEGO and estado != 'planeado':
            estimada = c.get('llegada_estimada')
            viene[sku].append(dict(unidades=unidades, fecha=date.fromisoformat(estimada) if estimada else None, contenedor=d['contenedor'], estado=c.get('estado') or ''))
        nacionalizado, unitario = Decimal(d.get('costo_nacionalizado_unitario_usd') or 0), Decimal(d.get('fob_unitario_usd') or 0)
        if nacionalizado > 0 and (real or estado == 'nacionalizado'):
            costo[sku].append((unidades, nacionalizado))
        if unitario > 0 and estado != 'planeado':
            fob[sku].append((unidades, unitario))

    vendidas, ultimo_dia = ventas_por_dia(cliente, hoy, oficial, min(contado.values(), default=hoy))
    mermas = defaultdict(Decimal)
    for d in cargas(cliente, 'Mermas'):
        sku = oficial(d['sku'])
        if sku in contado and contado[sku] < date.fromisoformat(d['fecha']) <= hoy:
            mermas[sku] += Decimal(d['unidades'])

    productos = []
    for sku in sorted((set(nombres) - inactivos) | set(contado) | set(viene)):
        dias = vendidas.get(sku, {})
        en = lambda n: sum((u for dia, u in dias.items() if dia > ultimo_dia - timedelta(days=n)), 0) if ultimo_dia else 0
        v30, v60 = en(DIAS_VENTA), en(DIAS_SIN_VENTA)
        p = dict(sku=sku, nombre=nombres.get(sku, ''), v60=v60, ritmo=(v30, DIAS_VENTA) if v30 else (v60, DIAS_SIN_VENTA), por_dia=Decimal(v30) / DIAS_VENTA if v30 else Decimal(v60) / DIAS_SIN_VENTA,
                 conteo=contado.get(sku), contadas=None, llegaron=llegaron[sku], vendidas=0, mermas=mermas[sku], cuenta=None,
                 viene=sorted(viene.get(sku, []), key=lambda v: (v['fecha'] is None, v['fecha'] or hoy)))
        if sku in contado:
            p['contadas'] = conteos[sku][contado[sku]]
            p['vendidas'] = sum(u for dia, u in dias.items() if dia > contado[sku])
            p['cuenta'] = p['contadas'] + p['llegaron'] - p['vendidas'] - p['mermas']
        p['hay'] = None if p['cuenta'] is None else max(p['cuenta'], CERO)
        p['camino'] = sum((v['unidades'] for v in p['viene']), CERO)
        p['costo'], p['costo_estimado'] = promedio(costo[sku]), False
        if p['costo'] is None and factor and fob[sku]:
            p['costo'], p['costo_estimado'] = promedio(fob[sku]) * factor, True
        clasificar(p, plazo)
        p['corte'] = corte(p, hoy)
        productos.append(p)
    desconocidos = {sku: sum(u for dia, u in dias.items() if ultimo_dia and dia > ultimo_dia - timedelta(days=DIAS_SIN_VENTA))
                    for sku, dias in vendidas.items() if sku not in nombres and sku not in contado}
    return productos, {s: u for s, u in desconocidos.items() if u}, ultimo_dia


def sin_contenedor(cliente):
    """Contenedores nombrados en Contenedor_productos que no están en Contenedores."""
    hay = {normalizar(d['contenedor']) for d in cargas(cliente, 'Contenedores')}
    return sorted({d['contenedor'].strip() for d in cargas(cliente, 'Contenedor_productos') if normalizar(d['contenedor']) not in hay})


def llegadas_dudosas(cliente, hoy):
    """Contenedores con productos que figuran recibidos sin decir cuándo, o con una fecha que todavía no pasó: sus unidades no se suman en ningún lado."""
    con_productos = {normalizar(d['contenedor']) for d in cargas(cliente, 'Contenedor_productos')}
    dudosos = []
    for d in cargas(cliente, 'Contenedores'):
        estado, real = normalizar(d.get('estado')).casefold(), d.get('llegada_real')
        if normalizar(d['contenedor']) in con_productos and (date.fromisoformat(real) > hoy if real else estado in YA_LLEGO - {'cancelado', 'anulado'}):
            dudosos.append(d['contenedor'])
    return dudosos


def ventas_por_dia(cliente, hoy, oficial, desde):
    """Unidades vendidas por producto y día, en todos los canales. El último día es el de la última venta bajada, de cualquier estado."""
    ultima = m.Venta.objects.filter(cliente=cliente, fecha__date__lte=hoy).aggregate(f=Max('fecha'))['f']
    if ultima is None:
        return {}, None
    ultimo_dia = timezone.localtime(ultima, timezone.get_default_timezone()).date()
    # Hacen falta las ventas desde el conteo más viejo y, para medir el ritmo, las de los últimos 60 días.
    inicio = min(desde + timedelta(days=1), ultimo_dia - timedelta(days=DIAS_SIN_VENTA - 1))
    vendidas = defaultdict(lambda: defaultdict(int))
    filas = m.VentaItem.objects.filter(cliente=cliente, venta__fecha__date__gte=inicio, venta__fecha__date__lte=hoy).exclude(NO_VENDIDO)
    for sku, dia, unidades in filas.annotate(dia=TruncDate('venta__fecha')).values_list('sku', 'dia').annotate(Sum('unidades')).order_by():
        vendidas[oficial(sku)][dia] += unidades
    return vendidas, ultimo_dia


def promedio(partes):
    """Promedio por unidades: un contenedor de 500 pesa más que uno de 20."""
    unidades = sum((u for u, _ in partes), CERO)
    return sum((u * c for u, c in partes), CERO) / unidades if unidades else None


def clasificar(p, plazo):
    ritmo, cuenta, total = p['por_dia'], p['cuenta'], (p['cuenta'] or CERO) + p['camino']
    # Con las unidades enteras: dividir antes redondea, y pediría una de más.
    vendio, en_dias = p['ritmo']
    falta = vendio * plazo - total * en_dias if plazo else 0
    p['dias'] = None if cuenta is None or not ritmo else p['hay'] / ritmo
    p['dias_total'] = max(total, CERO) / ritmo if ritmo else None
    p['pedir'] = 0
    if not (cuenta and cuenta > 0) and not p['v60'] and p['camino']:
        p['estado'] = 'llega'          # Nunca llegó, o se terminó hace rato y vuelve a entrar.
    elif cuenta is None:
        p['estado'] = 'sin_conteo'
    elif cuenta > 0 and not p['v60']:
        p['estado'] = 'parado'
    elif ritmo and falta > 0:
        p['estado'] = 'pedir'
        p['pedir'] = int((falta / Decimal(en_dias)).to_integral_value(ROUND_CEILING))
    elif ritmo and cuenta <= 0:
        p['estado'] = 'agotado'        # Lo que viene puede cubrir el plazo, pero hoy no hay.
    elif ritmo and cuenta / ritmo > DIAS_PARADO:
        p['estado'] = 'parado'
    else:
        p['estado'] = 'bien' if cuenta > 0 else 'nada'


def corte(p, hoy):
    """El primer hueco entre que se termina y que llega lo próximo. Con un contenedor sin fecha o atrasado no se puede afirmar nada."""
    if p['cuenta'] is None or not p['por_dia'] or not p['viene'] or any(v['fecha'] is None or v['fecha'] < hoy for v in p['viene']):
        return None
    queda, dia = p['cuenta'], hoy
    for v in p['viene']:
        necesita = p['por_dia'] * (v['fecha'] - dia).days
        if queda < necesita:
            desde = dia + timedelta(days=int(max(queda, CERO) / p['por_dia']))
            if desde < v['fecha']:
                return dict(desde=desde, llega=v['fecha'], dias=(v['fecha'] - desde).days)
        queda, dia = queda - necesita + v['unidades'], v['fecha']
    return None


def nota(p, plazo):
    """Una frase por producto, con lo más importante primero."""
    n, partes = lambda v: mostrar(v, 'n'), []
    if p['estado'] == 'sin_conteo':
        partes.append('Falta contarlo.')
    if p['corte']:
        c = p['corte']
        partes.append(f"Sin stock {c['dias']} día{'s' if c['dias'] != 1 else ''}: del {c['desde']:%d/%m/%Y} hasta que llegue, el {c['llega']:%d/%m/%Y}.")
    if p['estado'] == 'pedir':
        partes.append(f"Faltan {n(p['pedir'])} unidades para cubrir {plazo} días.")
    if p['estado'] == 'parado':
        partes.append(f'Sin ventas en {DIAS_SIN_VENTA} días.' if not p['v60'] else 'Alcanza para más de un año.')
    if p['cuenta'] is not None and p['cuenta'] < 0:
        partes.append(f"Se vendieron {n(-p['cuenta'])} más de las que había: revisá el conteo, o son ventas anticipadas.")
    return partes


def presentar(p, plazo, hoy):
    n = lambda v: mostrar(v, 'n')
    dias = None if p['dias'] is None else int(p['dias'])
    valor = p['hay'] * p['costo'] if p['hay'] is not None and p['costo'] is not None else None
    parte = lambda v: f"{min(100, v * 100 / plazo):.1f}" if plazo and v is not None else None
    ancho = parte(p['dias'] or 0) if p['por_dia'] else None
    return dict(p, etiqueta=dict(ESTADOS)[p['estado']], hay_texto='Sin dato' if p['hay'] is None else n(p['hay']),
        ritmo=n(p['por_dia'].quantize(Decimal('0.01'), ROUND_HALF_UP)) if p['por_dia'] else '0',
        dura='Sin ventas' if not p['por_dia'] else 'Sin dato' if dias is None else 'Menos de 1 día' if not dias and p['hay'] else f"{n(dias)} día{'' if dias == 1 else 's'}",
        hasta=hoy + timedelta(days=dias) if dias and dias <= PLAZO_MAXIMO else None, ancho=ancho,
        ancho_viene=f"{max(0, float(parte(p['dias_total'])) - float(ancho)):.1f}" if ancho is not None else None,
        llegadas=[dict(unidades=n(v['unidades']), fecha=v['fecha'], contenedor=v['contenedor'], estado=v['estado'], paso=bool(v['fecha'] and v['fecha'] < hoy)) for v in p['viene']],
        valor=None if valor is None else mostrar(valor.quantize(Decimal(1), ROUND_HALF_UP), 'n', 'USD').removesuffix(',00'), notas=nota(p, plazo),
        cuenta_texto=[(t, n(p[k])) for t, k in (('Contadas', 'contadas'), ('Llegaron', 'llegaron'), ('Vendidas', 'vendidas'), ('Mermas', 'mermas'))] if p['conteo'] else [])


def plata_en(productos):
    """Suma a costo, en dólares, y cuántos productos con stock quedaron afuera por no tener costo."""
    con = [p for p in productos if p['hay']]
    total = sum((p['hay'] * p['costo'] for p in con if p['costo'] is not None), CERO).quantize(Decimal(1), ROUND_HALF_UP)
    exacto = mostrar(total, 'n', 'USD').removesuffix(',00')
    return dict(importe(total, 'USD'), exacto=exacto, **({'corto': exacto} if total < 1_000_000 else {})), sum(p['costo'] is None for p in con)


def hay_productos(cliente):
    return m.Carga.objects.filter(cliente=cliente, solapa__in=('Productos', 'Stock_conteo', 'Contenedor_productos')).exists() or m.Compra.objects.filter(cliente=cliente, borrado_en=None).exists()


def pantalla_stock(cliente, ver='', probar='', con_caja=False):
    hoy = timezone.localdate()
    guardado = parametro(cliente, PLAZO)
    guardado = int(guardado) if guardado else None
    plazo = int(probar) if re.fullmatch(r'[0-9]{1,3}', probar or '') and 0 < int(probar) <= PLAZO_MAXIMO else guardado
    productos, desconocidos, ultimo_dia = calcular(cliente, hoy, plazo, parametro(cliente, FACTOR))
    if not productos:
        return dict(error='Todavía no hay productos ni conteos de stock cargados.')
    from .comprar import que_comprar  # Usa la caja, que usa funciones de acá.
    comprar = que_comprar(cliente, hoy, productos) if con_caja else None
    orden = [e for e, _ in ESTADOS]
    productos.sort(key=lambda p: (orden.index(p['estado']), p['dias_total'] if p['dias_total'] is not None else Decimal('inf'), p['nombre'], p['sku']))
    grupos = {'': productos, 'cortes': [p for p in productos if p['corte']], **{e: [p for p in productos if p['estado'] == e] for e in orden}}
    ver = ver if grupos.get(ver) else ''
    valor, sin_costo = plata_en(productos)
    valor_parado, _ = plata_en(grupos['parado'])
    conteos = [p['conteo'] for p in productos if p['conteo']]
    # El mostrador se carga por importe, sin el detalle de productos: esas unidades no se pueden restar.
    mostrador = bool(conteos) and m.Venta.objects.filter(cliente=cliente, canal=m.Venta.Canal.MOSTRADOR, items=None, fecha__date__gt=min(conteos)).exists()
    filtros = [('', 'Todos'), ('pedir', 'Pedir'), ('cortes', 'Se cortan'), ('agotado', 'Sin stock'), ('sin_conteo', 'Sin conteo'), ('parado', 'Parados'), ('llega', 'Por llegar')]
    return dict(hoy=hoy, plazo=plazo, probando=plazo != guardado, plazo_guardado=guardado, ultimo_dia=ultimo_dia, ver=ver, comprar=comprar,
        filas=[presentar(p, plazo, hoy) for p in grupos[ver]], filtros=[(c, t, len(grupos[c])) for c, t in filtros if grupos[c]],
        cuantos={k: len(v) for k, v in grupos.items() if k}, valor=valor, valor_parado=valor_parado, sin_costo=sin_costo,
        estimados=sum(p['costo_estimado'] and bool(p['hay']) for p in productos), unidades=mostrar(sum((p['hay'] or CERO for p in productos), CERO), 'n'),
        camino=mostrar(sum((p['camino'] for p in productos), CERO), 'n'), conteo_viejo=min(conteos, default=None), conteo_nuevo=max(conteos, default=None),
        negativos=sum(p['cuenta'] is not None and p['cuenta'] < 0 for p in productos), desconocidos=[(s or 'Sin código', mostrar(u, 'n')) for s, u in sorted(desconocidos.items())],
        dudosos=llegadas_dudosas(cliente, hoy), sin_contenedor=sin_contenedor(cliente), sin_ficha=[p['sku'] for p in productos if not p['nombre']], atrasadas=ventas_atrasadas(cliente, hoy, 1, hoy - timedelta(days=DIAS_SIN_VENTA)),
        mostrador=mostrador, dias_venta=DIAS_VENTA, dias_sin_venta=DIAS_SIN_VENTA)
