"""«Ventas»: lo vendido por vendedor, cliente, producto, provincia, canal o mes, cruzando dos cosas y filtrando por las demás.

El pedido tiene un formato fijo (`leer_pedido`) y las cuentas las hace `cruzar`. Es a propósito: el día que la IA conteste preguntas, va a
armar ese mismo pedido, sin hacer cuentas ni escribir consultas.

Hay dos formas de vender. Online: «vendido» es lo mismo que en «El mes». Con Tango: lo facturado sin IVA, menos bonificaciones y notas de crédito.
En las dos, el total se controla contra otra cuenta y, si no coincide, no se muestra nada.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

from django.db.models import DecimalField, Max, Min, Prefetch, Q, Sum, TextField, Value
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce, Upper
from django.http import QueryDict
from django.utils import timezone

from . import models as m
from .cargas import partir_tango
from .inicio import ventas_del_mes
from .resumen import CANALES, MESES, limites_mes, nombre_mes, ventas_atrasadas
from .resumen_mes import bruto_valido, motivo_exclusion, motivos_productos, redondear, repartir
from .stock import nombres_de_productos
from .tablas import importe, mostrar

CRUCES = {'vendedor': 'Vendedor', 'cliente': 'Cliente', 'producto': 'Producto', 'provincia': 'Provincia', 'canal': 'Canal', 'empresa': 'Empresa', 'mes': 'Mes'}
ONLINE = ('producto', 'provincia', 'canal', 'mes')
TANGO = ('vendedor', 'cliente', 'producto', 'provincia', 'empresa', 'mes')
SIN = {'vendedor': 'Sin vendedor', 'cliente': 'Sin cliente', 'producto': 'Sin código', 'provincia': 'Sin provincia', 'empresa': 'Sin empresa'}
# Al tocar un renglón queda fijo y se ve cómo se reparte por el primero de estos que tenga datos.
SIGUE = {'vendedor': ('cliente',), 'cliente': ('producto', 'mes'), 'producto': ('vendedor', 'provincia'), 'provincia': ('producto', 'vendedor'),
         'canal': ('producto',), 'empresa': ('vendedor',), 'mes': ('vendedor', 'producto')}
LISTA = 'Tango_ventas'
DIAS_FOTO = 2
RESTAN = ('NC', 'REV')     # Notas de crédito y reversiones: Tango anula una factura con un comprobante REV por el mismo importe.
# Un cheque que rebotó se le vuelve a cargar al cliente, a veces con una factura. No es una venta. El gasto que se le cobra por eso sí se factura.
RECHAZO = r'^ *cheques? +rechazados?'
MEDIDAS = {'plata': 'Pesos', 'unidades': 'Unidades'}
COLUMNAS = 6            # Más columnas no se leen: el resto va en «Los demás». Los meses se muestran todos, hasta 12.
MESES_MAXIMO = 12
SIN_DETALLE = 'sin-detalle'   # El mostrador se carga por importe, sin decir qué se vendió.
VACIO = 'sin-dato'
CERO = Decimal(0)


def leer_pedido(datos, meses, cruces=ONLINE):
    """Lo que llega por la dirección, revisado. Lo que no se entiende se reemplaza por lo normal: nunca se adivina a medias."""
    mes = lambda nombre, normal: datos.get(nombre) if datos.get(nombre) in meses else normal
    hasta = mes('hasta', meses[-1])
    desde = mes('desde', hasta)
    if desde > hasta:
        desde, hasta = hasta, desde
    por = datos.get('por') if datos.get('por') in cruces else cruces[0]
    cruce = datos.get('y') if datos.get('y') in cruces and datos.get('y') != por else ''
    return dict(desde=desde, hasta=hasta, por=por, y=cruce, medida=datos.get('medida') if datos.get('medida') in MEDIDAS else 'plata',
                **{f: str(datos.get(f) or '')[:200] for f in cruces if f != 'mes'})


def partes_de_la_venta(venta):
    """[(producto o None, importe, unidades o None)] de lo que quedó en pie. Suma exactamente lo que esta venta aporta a «El mes»."""
    total, items = bruto_valido(venta), list(venta.items.all())
    if not items:
        return [(None, total, None)]
    en_pie = [i for i, motivo in zip(items, motivos_productos(venta)) if not motivo]
    pesos = [i.precio_unitario * i.unidades for i in en_pie]
    if not sum(pesos):
        pesos = [Decimal(i.unidades) for i in en_pie]  # Sin precios no hay con qué repartir: por unidades.
    return [(i, parte, i.unidades) for i, parte in zip(en_pie, repartir(total, pesos))]


def renglones(cliente, desde, hasta, oficial):
    """Un renglón por producto vendido, en pesos, entre dos días inclusive."""
    zona = timezone.get_default_timezone()
    ventas = m.Venta.objects.filter(cliente=cliente, moneda=m.Moneda.ARS,
        fecha__gte=timezone.make_aware(datetime.combine(desde, time.min), zona),
        fecha__lt=timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min), zona)).prefetch_related(Prefetch('items', m.VentaItem.objects.order_by('posicion', 'pk')))
    for venta in ventas:
        if motivo_exclusion(venta):
            continue
        comun = dict(venta=venta.pk, provincia=venta.provincia.strip() or VACIO, canal=venta.canal,
                     mes=f'{timezone.localtime(venta.fecha, zona):%Y-%m}')
        for item, plata, unidades in partes_de_la_venta(venta):
            yield dict(comun, plata=plata, unidades=unidades, titulo=item.titulo if item else '',
                       producto=SIN_DETALLE if item is None else oficial(item.sku) or VACIO)


NOMBRADOS = (('vendedor', 'codigo_vendedor', 'vendedor'), ('cliente', 'codigo_cliente', 'cliente'), ('producto', 'codigo_articulo', 'articulo'))


def fichas(cliente):
    """({vendedor, cliente, producto: {(empresa, código): clave}}, {…: {clave: nombre}}, {…: {clave: el código como se muestra}}).

    Cada empresa tiene sus propios códigos: el 01 puede ser una persona en una y otra persona en la otra. Con el mismo código y el mismo
    nombre es el mismo; con otro nombre van por separado. Se mira toda la historia, así la clave no cambia según el mes que se pida."""
    claves, nombres, codigos = {}, {}, {}
    for que, codigo, nombre in NOMBRADOS:
        ultimos, por_codigo = {}, defaultdict(lambda: defaultdict(list))
        for empresa, c, n, _ in sorted(m.Carga.objects.filter(cliente=cliente, solapa=LISTA).order_by().values_list('datos__empresa', f'datos__{codigo}', f'datos__{nombre}')
                                       .annotate(f=Max('fecha')), key=lambda x: (x[3], x[2] or '')):
            if c or n:
                ultimos[empresa, c or n] = ' '.join((n or '').split()) or ultimos.get((empresa, c or n), '')  # Queda el más nuevo.
        for (empresa, c), n in sorted(ultimos.items()):
            por_codigo[c][n.casefold()].append((empresa, n))
        claves[que], nombres[que], codigos[que] = {}, {}, {}
        for c, distintos in por_codigo.items():
            for suyos in distintos.values():
                clave = c if len(distintos) == 1 else f'{c}~{suyos[0][0]}'
                while clave != c and clave in por_codigo or clave in nombres[que]:
                    clave += '~'  # Otro puede tener justo ese código.
                codigos[que][clave] = c if len(distintos) == 1 else f'{c}, {suyos[0][0]}'
                claves[que].update({(empresa, c): clave for empresa, _ in suyos})
                nombres[que][clave] = suyos[0][1] or f'{c} ({suyos[0][0]})' if len(distintos) > 1 else suyos[0][1] or c
    return claves, nombres, codigos


def es_rechazo(datos):
    return bool(re.search(RECHAZO, datos.get('articulo') or '', re.I))


def renglones_tango(cliente, desde, hasta, de=None):
    """[renglones, {clave: nombre}, aparte]. En «aparte» va lo que no es una venta: notas de débito, cheques rechazados y lo que no se reconoce, con su importe."""
    (claves, nombres, _), filas, aparte, comprobantes = de or fichas(cliente), [], defaultdict(lambda: CERO), defaultdict(list)
    for d in m.Carga.objects.filter(cliente=cliente, solapa=LISTA, fecha__gte=desde, fecha__lte=hasta).order_by('fecha', 'pk').values_list('datos', flat=True):
        comprobantes[d['empresa'], d['tipo'].upper(), d['comprobante']].append((d, Decimal(d['total']) - Decimal(d['bonificado'])))
    for quien, partes in comprobantes.items():
        tipo = quien[1]
        if not tipo.startswith('ND') and (rebotados := [p for p in partes if es_rechazo(p[0])]):
            suma = sum(plata for _, plata in rebotados)
            aparte['rechazo' if suma >= 0 and tipo.startswith('FAC') or suma <= 0 and tipo.startswith(RESTAN) else 'raro'] += suma  # Con el signo al revés no se adivina.
            partes = [p for p in partes if not es_rechazo(p[0])]
            if not partes:
                continue
        total = sum(plata for _, plata in partes)
        # El signo se mira en el comprobante entero: una factura puede traer un renglón en negativo, que es un descuento.
        # Una nota de crédito en positivo, o una factura en negativo, está mal cargada: se muestra aparte y no se adivina.
        if not (tipo.startswith('FAC') and total >= 0 or tipo.startswith(RESTAN) and total <= 0):
            aparte['debito' if tipo.startswith('ND') else 'raro'] += total
            continue
        for d, plata in partes:
            f = dict(venta=quien if tipo.startswith('FAC') else None, plata=plata, unidades=None if d.get('cantidad') is None else Decimal(d['cantidad']),
                     empresa=d['empresa'], provincia=d.get('provincia') or VACIO, mes=d['fecha'][:7])
            for que, codigo, nombre in NOMBRADOS:
                f[que] = claves[que].get((d['empresa'], d.get(codigo) or d.get(nombre)), VACIO)
            filas.append(f)
    return filas, nombres, aparte


def total_de_la_base(cliente, desde, hasta):
    """La misma cuenta, hecha por la base y sin pasar por los renglones: suma cada comprobante y deja los que tienen el signo que corresponde."""
    numero = lambda campo: Cast(KeyTextTransform(campo, 'datos'), DecimalField(max_digits=24, decimal_places=6))
    q = m.Carga.objects.filter(cliente=cliente, solapa=LISTA, fecha__gte=desde, fecha__lte=hasta).order_by().annotate(
        tipo=Upper(KeyTextTransform('tipo', 'datos')), articulo=Coalesce(KeyTextTransform('articulo', 'datos'), Value(''), output_field=TextField())).exclude(articulo__iregex=RECHAZO)
    q = q.values('datos__empresa', 'tipo', 'datos__comprobante').annotate(neto=Sum(numero('total') - numero('bonificado')))
    return q.filter(Q(tipo__startswith='FAC', neto__gte=0) | Q(tipo__startswith='NC', neto__lte=0) | Q(tipo__startswith='REV', neto__lte=0)).aggregate(t=Sum('neto'))['t'] or CERO


def tiene_tango_ventas(cliente):
    return m.Carga.objects.filter(cliente=cliente, solapa=LISTA).exists()


def tiene_ventas(cliente):
    return m.Venta.objects.filter(cliente=cliente).exists() or tiene_tango_ventas(cliente)


def fotos_de_ventas(cliente):
    """Hasta qué día llega cada empresa, y las que tienen listas de Tango pero no sus ventas."""
    ventas, otras = {}, set()
    for fuente, parametros in m.Corrida.objects.filter(cliente=cliente, estado='ok', es_control=False, fuente__startswith='Tango_').order_by('pk').values_list('fuente', 'parametros'):
        lista, empresa = partir_tango(fuente)
        if lista == LISTA:
            ventas[empresa] = date.fromisoformat(parametros['foto'])
        elif lista:
            otras.add(empresa)
    return ventas, sorted(otras - set(ventas))


def sumar(filas):
    unidades = [f['unidades'] for f in filas if f['unidades'] is not None]
    # Las unidades que no se saben no son cero.
    con_unidades = sum((f['plata'] for f in filas if f['unidades'] is not None), CERO)
    return dict(plata=sum((f['plata'] for f in filas), CERO), con_unidades=con_unidades, unidades=sum(unidades) if unidades else None,
                ventas=len({f['venta'] for f in filas} - {None}), promedio=redondear(con_unidades / sum(unidades)) if sum(unidades) > 0 else None)


def cruzar(filas, por, cruce=''):
    """{grupo: {'total': suma, 'cruce': {columna: suma}}}"""
    grupos = defaultdict(list)
    for f in filas:
        grupos[f[por]].append(f)
    resultado = {}
    for clave, suyas in grupos.items():
        columnas = defaultdict(list)
        for f in suyas if cruce else ():
            columnas[f[cruce]].append(f)
        resultado[clave] = dict(total=sumar(suyas), cruce={c: sumar(v) for c, v in columnas.items()})
    return resultado


def meses_con_ventas(cliente, tango=False):
    """Una fecha anterior al 2000 es un error de carga: ninguna pantalla abre un mes así."""
    zona = timezone.get_default_timezone()
    if tango:
        limites = m.Carga.objects.filter(cliente=cliente, solapa=LISTA, fecha__lte=timezone.localdate(), fecha__year__gte=2000).aggregate(a=Min('fecha'), b=Max('fecha'))
        return meses_entre(limites['a'], limites['b'])
    limites = m.Venta.objects.filter(cliente=cliente, moneda=m.Moneda.ARS, fecha__date__lte=timezone.localdate(), fecha__year__gte=2000).aggregate(a=Min('fecha'), b=Max('fecha'))
    if limites['a'] is None:
        return [], None
    return meses_entre(*(timezone.localtime(limites[k], zona).date() for k in ('a', 'b')))


def meses_entre(primero, ultimo):
    if primero is None:
        return [], None
    meses, dia = [], primero.replace(day=1)
    while dia <= ultimo:
        meses.append(f'{dia:%Y-%m}')
        dia = (dia + timedelta(days=32)).replace(day=1)
    return meses, primero


def reunir(cliente, desde, hasta, tango):
    """Los renglones del período, sus nombres y si el total coincide con la otra cuenta. La pantalla y las respuestas parten de acá."""
    aparte, codigos = {}, {}
    if tango:
        de = fichas(cliente)
        codigos = de[2]
        filas, nombres, aparte = renglones_tango(cliente, desde, hasta, de)
        control, otra = total_de_la_base(cliente, desde, hasta), 'la suma de los comprobantes'
    else:
        productos, oficial = nombres_de_productos(cliente)
        filas = list(renglones(cliente, desde, hasta, oficial))
        nombres = {'producto': {**{f['producto']: f['titulo'] for f in filas if f['titulo']}, **{k: v for k, v in productos.items() if v}}}
        control, otra = ventas_del_mes(cliente, desde, hasta).get(m.Moneda.ARS) or CERO, '«El mes»'
    # Si las dos cuentas no dan igual, al centavo, no se muestra nada.
    error = '' if sum((f['plata'] for f in filas), CERO) == control else f'El total no coincide con {otra}. No mostramos estos números hasta revisarlo.'
    return dict(filas=filas, nombres=nombres, codigos=codigos, aparte=aparte, error=error)


def nombrar(nombres, codigos):
    """Dos funciones: el código como se muestra y el nombre. Dos que se llaman igual se distinguen por el código."""
    repetidos = {q: {n for n, veces in Counter(nombres[q].values()).items() if veces > 1} for q in nombres}
    codigo = lambda que, clave: codigos.get(que, {}).get(clave, clave)

    def nombre(que, clave):
        if clave == VACIO:
            return SIN.get(que, 'Sin dato')
        if clave == SIN_DETALLE:
            return 'Sin detalle de producto'
        if que == 'mes':
            return f'{MESES[int(clave[5:]) - 1][:3]} {clave[2:4]}'
        if que == 'canal':
            return CANALES.get(clave, clave)
        suyo = nombres.get(que, {}).get(clave) or clave
        return f'{suyo} ({codigo(que, clave)})' if suyo in repetidos.get(que, ()) else suyo
    return codigo, nombre, repetidos


def pantalla_ventas(cliente, datos):
    # Quien vende online y además factura por Tango tiene las dos, por separado: sumarlas contaría dos veces la misma venta.
    online, facturado = meses_con_ventas(cliente), meses_con_ventas(cliente, tango=True)
    ambas = bool(online[0] and facturado[0])
    tango = bool(facturado[0]) and (not ambas or datos.get('de') == 'tango')
    cruces = TANGO if tango else ONLINE
    meses, primera = facturado if tango else online
    if not meses:
        return dict(error='Todavía no hay ventas cargadas.')
    hoy, pedido = timezone.localdate(), leer_pedido(datos, meses, cruces)
    desde, hasta = limites_mes(pedido['desde'])[0], min(limites_mes(pedido['hasta'])[1] - timedelta(days=1), hoy)
    fotos, faltan, hasta_empresa = {}, [], []
    leido = reunir(cliente, desde, hasta, tango)
    if leido['error']:
        return dict(error=leido['error'])
    todas, nombres, aparte = leido['filas'], leido['nombres'], leido['aparte']
    codigo, nombre, repetidos = nombrar(nombres, leido['codigos'])
    if tango:
        fotos, faltan = fotos_de_ventas(cliente)
        # Si una empresa llega más lejos que otra se dice de cada una: lo que se suma llega hasta la última.
        suyas = {e: f for e, f in fotos.items() if not pedido['empresa'] or e == pedido['empresa']} or fotos
        llega = {e: min(hasta, max(f, desde)) for e, f in suyas.items()}
        if len(set(llega.values())) > 1:
            hasta_empresa = sorted(llega.items())
        hasta = max(llega.values(), default=hasta)

    # Solo se ofrece lo que trae datos: sin provincias cargadas, «Provincia» sería una tabla de un renglón.
    cruces = [c for c in cruces if c == 'mes' or {f[c] for f in todas} - {VACIO, SIN_DETALLE}]
    if tango and len({f['empresa'] for f in todas}) < 2:
        cruces.remove('empresa') if 'empresa' in cruces else None
    # Lo que se filtró sigue filtrado aunque en ese período no haya nada: sacarlo mostraría las ventas de otros.
    filtros = [c for c in CRUCES if c != 'mes' and c in (TANGO if tango else ONLINE) and (c in cruces or pedido[c])]
    pedido = dict(leer_pedido(datos, meses, cruces), **{q: pedido[q] for q in filtros})
    if ambas:
        pedido['de'] = 'tango' if tango else ''

    opciones = {q: sorted({f[q] for f in todas} | ({pedido[q]} - {''}), key=lambda c: (c in (VACIO, SIN_DETALLE), nombre(q, c).casefold())) for q in filtros}
    filas = [f for f in todas if all(not pedido[q] or f[q] == pedido[q] for q in filtros)]

    def enlace(**cambios):
        q = QueryDict(mutable=True)
        q.update({k: v for k, v in {**pedido, **cambios}.items() if v})
        return '?' + q.urlencode()

    def enlace_a(de):
        # Los demás filtros no se llevan: un cliente o un canal de una lista no existe en la otra.
        q = QueryDict(mutable=True)
        q.update({k: v for k, v in dict(desde=pedido['desde'], hasta=pedido['hasta'], de=de).items() if v})
        return '?' + q.urlencode()

    hay_unidades = any(f['unidades'] is not None for f in todas)
    if not hay_unidades:
        pedido['medida'] = 'plata'
    por, cruce, medida = pedido['por'], pedido['y'], pedido['medida']
    grupos, total = cruzar(filas, por, cruce), sumar(filas)
    valor = lambda s: s[medida] if s else None
    redondo = lambda v: '—' if v is None else texto(v).removesuffix(',00') if medida == 'unidades' else mostrar(Decimal(v).quantize(Decimal(1), ROUND_HALF_UP), 'n', 'ARS').removesuffix(',00')
    # Tango guarda hasta seis decimales: se suma con todos y se redondea recién al mostrar.
    texto = lambda v, cual=medida: '—' if v is None else mostrar(redondear(v), 'n', 'ARS') if cual == 'plata' else mostrar(v, 'n')
    orden = sorted(grupos, reverse=por == 'mes') if por == 'mes' else sorted(grupos, key=lambda c: (-(grupos[c]['total'][medida if cruce else 'plata'] or 0), nombre(por, c)))

    columnas, demas = [], []
    if cruce:
        totales = {c: sumar([f for f in filas if f[cruce] == c]) for c in {f[cruce] for f in filas}}
        if cruce == 'mes':
            columnas = sorted(totales)
            columnas, demas = columnas[-MESES_MAXIMO:], columnas[:-MESES_MAXIMO]
        else:
            columnas = sorted(totales, key=lambda c: (-(valor(totales[c]) or 0), nombre(cruce, c)))
            columnas, demas = columnas[:COLUMNAS], columnas[COLUMNAS:]

    def celdas(de):
        juntos = [v for v in (valor(de.get(c)) for c in demas) if v is not None]
        return [redondo(valor(de.get(c))) for c in columnas] + ([redondo(sum(juntos) if juntos else None)] if demas else [])

    mayor = max((grupos[c]['total']['plata'] for c in orden), default=CERO)
    # Tocar un renglón lo deja fijo y muestra cómo se reparte.
    siguiente = next((c for c in SIGUE[por] if c in cruces and not pedido.get(c)), 'mes' if por != 'mes' else por)
    tabla = []
    for clave in orden:
        t = grupos[clave]['total']
        fijo = dict(desde=clave, hasta=clave) if por == 'mes' else {por: clave}
        tabla.append(dict(nombre=nombre(por, clave), codigo=codigo(por, clave) if por in ('producto', 'cliente') and clave not in (VACIO, SIN_DETALLE) and nombres.get(por, {}).get(clave) not in repetidos.get(por, ()) else '',
            enlace='' if clave == SIN_DETALLE else enlace(por=siguiente, y='', **fijo),
            plata=texto(t['plata'], 'plata'), parte=f"{(t['plata'] * 100 / total['plata']).quantize(Decimal(1), ROUND_HALF_UP) + 0} %" if total['plata'] else '',
            ancho=int(t['plata'] * 100 / mayor) if mayor > 0 and t['plata'] > 0 else 0,
            unidades=texto(t['unidades'], 'unidades'), ventas=mostrar(t['ventas'], 'n'), promedio=texto(t['promedio'], 'plata'), celdas=celdas(grupos[clave]['cruce']), total=redondo(valor(t))))

    plata_de = lambda prueba: texto(sum((f['plata'] for f in filas if prueba(f)), CERO), 'plata') if any(prueba(f) for f in filas) else ''
    otras = 0 if tango else m.Venta.objects.filter(cliente=cliente, fecha__date__gte=desde, fecha__date__lte=hasta).exclude(moneda=m.Moneda.ARS).count()
    return dict(pedido=pedido, tabla=tabla, total=importe(redondear(total['plata']), 'ARS'), hay_unidades=hay_unidades, unidades=texto(total['unidades'], 'unidades'), cuantas=mostrar(total['ventas'], 'n'), leidas=len(filas),
        promedio=texto(total['promedio'], 'plata'), hay=bool(filas), por=CRUCES[por], cruce=CRUCES.get(cruce, ''), medida=medida,
        columnas=[nombre(cruce, c) for c in columnas] + (['Meses anteriores' if cruce == 'mes' else 'Los demás'] if demas else []),
        pie=celdas({c: v for c, v in totales.items()}) if cruce else [], pie_total=redondo(valor(total)),
        ver_por=[(t, enlace(por=c, y='' if cruce == c else cruce), c == por) for c, t in CRUCES.items() if c in cruces],
        ver_y=[('Nada', enlace(y=''), not cruce)] + [(t, enlace(y=c), c == cruce) for c, t in CRUCES.items() if c != por and c in cruces],
        medidas=[(t, enlace(medida=c), c == medida) for c, t in MEDIDAS.items()] if hay_unidades else [],
        meses=[(c, nombre_mes(c)) for c in reversed(meses)],
        filtros=[(q, CRUCES[q], 'Todas' if q in ('provincia', 'empresa') else 'Todos', [(c, nombre(q, c)) for c in opciones[q]], pedido[q]) for q in filtros],
        fijos=[(CRUCES[q], nombre(q, pedido[q]), enlace(**{q: ''})) for q in filtros if pedido[q]],
        periodo=nombre_mes(pedido['hasta']) if desde == limites_mes(pedido['hasta'])[0] else f"{nombre_mes(pedido['desde'])} a {nombre_mes(pedido['hasta']).lower()}",
        en_curso=hasta if limites_mes(pedido['hasta'])[1] - timedelta(days=1) > hasta else None, primera=primera if primera.day > 1 and desde <= primera else None,
        sin_provincia=plata_de(lambda f: f['provincia'] == VACIO) if 'provincia' in cruces or not tango else '', sin_detalle=plata_de(lambda f: f['producto'] == SIN_DETALLE),
        sin_unidades=plata_de(lambda f: f['unidades'] is None) if tango and hay_unidades else '', hasta_empresa=hasta_empresa,
        origenes=[('Venta online', enlace_a(''), not tango), ('Facturado en Tango', enlace_a('tango'), tango)] if ambas else [],
        tango=tango, faltan=faltan, debitos=texto(aparte['debito'], 'plata') if aparte.get('debito') else '', raros=texto(aparte['raro'], 'plata') if aparte.get('raro') else '',
        rechazos=texto(aparte['rechazo'], 'plata') if aparte.get('rechazo') else '',
        viejas=[(e, f) for e, f in sorted(fotos.items()) if (hoy - f).days > DIAS_FOTO],
        sin_vendedor=plata_de(lambda f: f['vendedor'] == VACIO) if 'vendedor' in cruces else '',
        atrasadas=[] if tango else [(c, d) for c, d in ventas_atrasadas(cliente, hoy, 1, desde) if d < hasta], otras=otras, varios=por == 'producto' and not cruce)
