"""«Caja»: los próximos 30 días con lo que ya tiene fecha e importe. Las ventas que todavía no pasaron no se cuentan.

Parte del mismo saldo que Inicio, suma lo que Mercado Pago ya tiene con fecha de liberación y resta lo que falta pagar.
Con Tango suma las facturas y los cheques el día que vencen, con las mismas reglas que «Cuentas». Lo vencido a cobrar no se cuenta: no tiene fecha cierta.
Las cuotas de préstamos y los impuestos con fecha, y lo de todos los meses estimado (sueldos, comisiones y demás), salen de `compromisos.py`.
Ante la duda, resta de más: un gasto fijo que no se reconoce entre las deudas cargadas se cuenta igual.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone
from django.utils.html import format_html

from . import models as m
from .cargas import normalizar
from .compromisos import DIA_GASTOS, buscar_repetida, nombre_simple, para_la_caja, vigente
from .cuentas import COBRAR, DIAS_FOTO, NOMBRES, PAGAR, PROPIOS, TERCEROS, es_posterior, fotos, pendientes, tiene_tango
from .cobranza import SIN_HISTORIA, para_la_caja as como_pagan
from .gastos import GASTO, vigentes
from .gestion import COMPROBANTE, a_mano, cheques_usados, deudas_cargadas, falta_en_el_saldo
from .inicio import cajas, dia_corto, dia_y_mes, dolares, pagos, plata
from .tablas import importe, mostrar
from .y_si import CUANDO, NO, NUEVO, agregados, clave, escribir_cambios, mover, movidos, opciones

DIAS = 30
DEMORA = 7
DEMORA_CLIENTES = 15
SUBA = Decimal('1.10')
MONEDA = 'ARS'
CENTAVO = Decimal('0.01')
TIPOS = {'mp': 'Mercado Pago', COBRAR: 'Clientes', TERCEROS: 'Cheques de terceros', PAGAR: 'Proveedores', PROPIOS: 'Cheques propios', 'bancos': 'Préstamos', 'gastos_bancarios': 'Gastos bancarios',
         'gastos': 'Gastos fijos', 'honorarios': 'Honorarios y dividendos', 'pagados': 'Pagado, falta ver en el banco', 'cobrados': 'Cobrado, falta ver en el banco', NUEVO: 'De esta prueba'}


def sin_liberar(cliente, hoy, moneda):
    """De cada cuenta de Mercado Pago, los cobros que se liberan después de su último saldo: (cuenta, desde qué día, cobros). Lo usan Inicio y Caja.
    Sin saldo no se sabe qué ya entró: el día y los cobros van en None."""
    for cuenta in m.Cuenta.objects.filter(cliente=cliente, entidad='Mercado Pago', moneda=moneda).order_by('identificador'):
        saldo = m.SaldoDiario.objects.filter(cliente=cliente, cuenta=cuenta, moneda=moneda, fuente='mp_saldo.csv', fecha__lte=hoy,
                                             ).exclude(disponible=None).order_by('-fecha').first()
        if saldo is None:
            yield cuenta, None, None
            continue
        desde = saldo.fecha + timedelta(days=1)
        yield cuenta, desde, m.Movimiento.objects.filter(cliente=cliente, cuenta=cuenta, moneda=moneda, fuente='mp_movimientos.csv', fecha_acreditacion__lte=hoy,
                                                         liberado_en__gte=timezone.make_aware(datetime.combine(desde, time.min), timezone.get_default_timezone()))


def liberaciones(cliente, hoy):
    """Lo que Mercado Pago ya tiene con fecha."""
    zona, eventos = timezone.get_default_timezone(), []
    for _, _, cobros in sin_liberar(cliente, hoy, MONEDA):
        if cobros is None:
            continue  # La pantalla avisa que falta esta cuenta.
        por_dia = defaultdict(lambda: [0, Decimal(0)])
        for momento, monto in cobros.values_list('liberado_en', 'monto'):
            dia = por_dia[timezone.localtime(momento, zona).date()]
            dia[0] += monto > 0
            dia[1] += monto
        eventos += [dict(fecha=dia, tipo='mp', quien='Mercado Pago libera', concepto=f"{n} cobro{'' if n == 1 else 's'}",
                         importe=total, moneda=MONEDA, cuantos=n) for dia, (n, total) in por_dia.items()]
    return eventos


def gastos_fijos(cliente, hoy, hasta):
    """Los gastos de un mes se pagan al mes siguiente. Si ya figuran como deuda de ese mes, manda la deuda.

    Los del mes pasado, después del 10, no se restan: no se sabe si se pagaron. Se nombran aparte.
    """
    deudas = {(d['fecha'][:7], normalizar(d['acreedor']), normalizar(d.get('concepto'))) for d in deudas_cargadas(cliente, hoy)}

    def cargado(d, mes):
        quien, que = normalizar(d.get('proveedor')), normalizar(d['concepto'])
        # Con proveedor cargado, un concepto igual («Alquiler») de otra empresa es otra deuda.
        return any(cual == mes and (acreedor == quien if quien else que in (acreedor, concepto)) for cual, acreedor, concepto in deudas)

    # Lo que se cargó en «Gastos» con el mismo nombre ya se pagó: se descuenta del gasto fijo que vence ese mes, y si fue una parte, queda el resto.
    pagado = defaultdict(Decimal)
    for g in vigentes(cliente).filter(tipo=GASTO, dia__gte=hoy.replace(day=1)):
        pagado[f'{g.dia:%Y-%m}', nombre_simple(g.concepto), g.moneda] += g.importe

    def falta(d, mes):
        queda = Decimal(d['importe_mensual'])
        for nombre in dict.fromkeys(nombre_simple(x) for x in (d['concepto'], d.get('proveedor')) if x):
            parte = min(pagado[mes, nombre, d['moneda']], queda)
            pagado[mes, nombre, d['moneda']] -= parte
            queda -= parte
        return queda

    filas = [f.datos for f in m.Carga.objects.filter(cliente=cliente, solapa='Gastos_fijos').order_by('pk')]
    eventos, primero = [], (hoy.replace(day=1) - timedelta(days=1)).replace(day=1)
    while True:
        siguiente = (primero + timedelta(days=32)).replace(day=1)
        fecha = siguiente.replace(day=DIA_GASTOS)
        if fecha > hasta:
            return eventos
        for d in filas:
            if vigente(d, primero) and not cargado(d, f'{primero:%Y-%m}') and (queda := falta(d, f'{fecha:%Y-%m}')):
                eventos.append(dict(fecha=fecha, tipo='gastos', quien=d['concepto'], concepto='gasto fijo', importe=-queda,
                                    moneda=d['moneda'], sin_confirmar=fecha < hoy))
        primero = siguiente


def salidas(cliente, hoy):
    """Deudas y pagos de contenedores: la misma lista que «Falta pagar», más quién paga cada contenedor."""
    return [dict(fecha=p['fecha'], tipo=PROPIOS if p['cheque'] else 'deudas' if p['deuda'] else 'contenedores', quien=p['quien'], concepto=p['concepto'],
                 importe=-p['importe'], moneda=p['moneda'], socios=p['socios'], aca=p['origen'] == COMPROBANTE)
            for p in pagos(cliente, hoy)]


def entradas(cliente, hoy):
    """Lo cargado a mano para cobrar, con las mismas reglas que lo de Tango: lo vencido no se cuenta."""
    eventos = []
    for f in a_mano(cliente, hoy):
        dia = f['previsto'] or f['fecha']
        eventos.append(dict(fecha=None if dia < hoy else dia, tipo=TERCEROS if f['cheque'] else COBRAR, quien=f['quien'], concepto=f['concepto'], importe=f['importe'], moneda=f['moneda'], vencido=dia < hoy))
    return eventos


def sin_repetir(eventos, cliente, hoy, hasta):
    """Una deuda cargada a mano que también está en Tango o en las listas de vencimientos (mismo nombre, importe y fecha) se resta una sola vez."""
    otras, usados = defaultdict(list), cheques_usados(cliente)
    for f, queda in lo_que_queda(cliente, pendientes(cliente, hoy)):
        # Un cheque que ya pagó algo no es además otra deuda, aunque lo que falte sea del mismo importe.
        if f['solapa'] in (PAGAR, PROPIOS) and not f['motivo'] and (f['solapa'], f['clave']) not in usados:
            # A mano pueden haber cargado la factura entera o lo que falta después del cheque.
            for importe in {f['importe'], queda} - {0}:
                otras[nombre_simple(f['quien']), importe].append(f['previsto'] or f['fecha'])
    for e in eventos:
        if e['tipo'] in ('bancos', 'impuestos') and not e.get('impago') and e['concepto'] != 'estimado':
            otras[nombre_simple(e['quien']), -e['importe']].append(e['fecha'])
    for e in eventos:
        # De los comprobantes cargados acá ya se sabe cuáles están en otra lista: esos no llegan hasta este punto.
        if e['tipo'] == 'deudas' and e['moneda'] == MONEDA and not e.get('aca'):
            igual = buscar_repetida(otras, (e['quien'], e['concepto']), -e['importe'], e['fecha'], hasta)
            e.update(repetida=igual is True, parecida=igual == 'parecida')
    return eventos


def lo_que_queda(cliente, filas):
    """Si las listas de Tango de una empresa son de días distintos, una factura puede seguir pendiente en la vieja y su cheque estar ya en la nueva.
    Lo que suman los cheques nuevos de cada uno se descuenta de sus facturas, empezando por la que vence primero. Devuelve cada renglón con lo que le queda."""
    dias, pagado = fotos(cliente), defaultdict(Decimal)
    # La factura de un cheque que se marcó acá ya está descontada.
    marcados = cheques_usados(cliente) | cheques_usados(cliente, cobros=True)
    for f in filas:
        facturas = {PROPIOS: PAGAR, TERCEROS: COBRAR}.get(f['solapa'])
        vieja = dias.get((facturas, f['empresa'])) if facturas else None
        if not f['codigo'] or f['motivo'] or (f['solapa'], f['clave']) in marcados or vieja is None or dias.get((f['solapa'], f['empresa']), vieja) <= vieja:
            continue
        if es_posterior(f, vieja):
            pagado[facturas, f['empresa'], f['codigo']] += f['importe']
    quedan = []
    for f in sorted(filas, key=lambda f: f['fecha']):
        clave = f['solapa'], f['empresa'], f['codigo']
        if not f['motivo'] and pagado.get(clave):
            parte = min(pagado[clave], f['importe'])
            pagado[clave] -= parte
            quedan.append((f, f['importe'] - parte))
        else:
            quedan.append((f, f['importe']))
    return quedan


def sin_cheques_dobles(cliente, filas):
    return [dict(f, importe=queda) for f, queda in lo_que_queda(cliente, filas) if queda or not f['importe']]


def de_tango(cliente, hoy):
    """Un renglón por factura o cheque que todavía no venció, y uno solo con todo lo vencido de cada lado: pueden ser cientos."""
    eventos, vencido = [], defaultdict(lambda: defaultdict(list))
    for f in sin_cheques_dobles(cliente, pendientes(cliente, hoy)):
        if f['motivo']:
            continue
        dia = f['previsto'] or f['fecha']
        if dia < hoy:  # Los cheques con fecha pasada ya vienen con motivo: acá solo llegan facturas.
            vencido[f['solapa']][f['quien']].append(f['importe'])
            continue
        signo = 1 if f['solapa'] in (COBRAR, TERCEROS) else -1
        eventos.append(dict(fecha=dia, tipo=f['solapa'], quien=f['quien'], importe=signo * f['importe'], moneda=MONEDA,
                            concepto='factura' if f['solapa'] in (COBRAR, PAGAR) else 'cheque en cartera' if f['solapa'] == TERCEROS else 'cheque propio'))
    if vencido[PAGAR]:
        eventos.append(dict(juntar_vencido({q: [-x for x in suyos] for q, suyos in vencido[PAGAR].items()}), fecha=hoy, tipo=PAGAR, quien='Vencido con proveedores', moneda=MONEDA))
    if vencido[COBRAR]:
        eventos.append(dict(juntar_vencido(vencido[COBRAR]), fecha=None, tipo=COBRAR, quien='Vencido de clientes', moneda=MONEDA, vencido=True))
    return eventos


def juntar_vencido(partes):
    """`partes`: {quién: importes}. Quedan anotadas para poder probar con uno solo."""
    todos = [x for suyos in partes.values() for x in suyos]
    s = '' if len(todos) == 1 else 's'
    return dict(partes=partes, importe=sum(todos), concepto=f'{len(todos)} comprobante{s} vencido{s}')


def separar_vencido(eventos, de_quien):
    """Si se está probando con un proveedor, lo suyo vencido sale del renglón que junta a todos y se mueve con lo demás."""
    for e in eventos:
        suyas = {q for q in e.get('partes', ()) if not e.get('vencido') and clave(dict(e, quien=q)) in de_quien}
        for q in suyas:
            yield {**e, **juntar_vencido({q: e['partes'][q]}), 'quien': q}
        quedan = {q: x for q, x in e.get('partes', {}).items() if q not in suyas}
        if not suyas:
            yield e
        elif quedan:
            yield {**e, **juntar_vencido(quedan)}


def segun_quien(eventos, casos, como, hoy):
    """Cuánto creerle a cada cobro. Seguro: solo clientes que pagan en fecha. Probable: cada uno con su demora, lo vencido cuando prometió pagarlo, y sin los dudosos."""
    paga, tarda, promesa = como
    for e in eventos:
        if e['tipo'] != COBRAR:
            yield e
            continue
        quien = nombre_simple(e['quien'])
        if 'seguro' in casos:
            yield e if paga.get(quien) == 'seguro' and not e.get('vencido') else dict(e, no_seguro=True)
            continue
        if e.get('vencido'):
            partes, quedan = e.get('partes') or {e['quien']: [e['importe']]}, {}
            for cual, importes in partes.items():
                dia = promesa.get(nombre_simple(cual))
                if paga.get(nombre_simple(cual)) == 'dudoso':
                    yield dict(juntar_vencido({cual: importes}), fecha=None, tipo=COBRAR, quien=cual, moneda=e['moneda'], no_seguro=True)
                elif dia:
                    yield dict(juntar_vencido({cual: importes}), fecha=dia, tipo=COBRAR, quien=cual, moneda=e['moneda'])
                else:
                    quedan[cual] = importes
            if quedan:
                yield {**e, **(juntar_vencido(quedan) if e.get('partes') else {})}
            continue
        if paga.get(quien) == 'dudoso':
            yield dict(e, no_seguro=True)
            continue
        demora = max(tarda.get(quien, SIN_HISTORIA if paga.get(quien) == 'tarde' else 0), 0)
        yield dict(e, fecha=e['fecha'] + timedelta(days=demora)) if e['fecha'] and demora else e


def listas_tango(cliente, hoy):
    """Qué lista de Tango no llegó y cuál está vieja: lo que falte ahí, falta en la cuenta."""
    llegaron = fotos(cliente)
    empresas = sorted({e for _, e in llegaron})
    de = lambda s, e: NOMBRES[s] + (f' de {e}' if len(empresas) > 1 else '')
    return dict(faltan=[de(s, e) for e in empresas for s in NOMBRES if (s, e) not in llegaron],
                desfasadas=[e for e in empresas if len({d for (_, suya), d in llegaron.items() if suya == e}) > 1],
                viejas=[dict(que=de(s, e), fecha=d) for (s, e), d in sorted(llegaron.items()) if (hoy - d).days > DIAS_FOTO])


def proyectar(inicial, eventos, tasa, hoy, casos=(), cambios=(), como=None):
    """Aplica los «¿Y si…?» y arma el saldo de cada día. Devuelve también lo que queda afuera y por qué."""
    hasta = hoy + timedelta(days=DIAS)
    if como and {'seguro', 'probable'} & set(casos):
        eventos = segun_quien(eventos, casos, como, hoy)
    eventos, de_quien = [*eventos, *agregados(cambios, hoy, hasta, MONEDA)], movidos(cambios)
    if tasa is not None and 'dolar' in casos:
        tasa *= SUBA
    dias = [dict(fecha=hoy + timedelta(days=n), eventos=[]) for n in range(DIAS + 1)]
    afuera = defaultdict(list)
    for e in separar_vencido(eventos, de_quien) if de_quien else eventos:
        fecha, valor = e['fecha'], e['importe']
        # Se mueve solo lo que ya cuenta: lo que está aparte (vencido, de los socios) tiene sus propias pruebas, aunque sea del mismo proveedor.
        aparte = e.get('impago') or e.get('vencido') or e.get('socios')
        cambio = de_quien.get(clave(e)) if de_quien and fecha and not aparte else None
        if e['moneda'] != MONEDA:
            valor = (valor * tasa).quantize(CENTAVO, ROUND_HALF_UP) if e['moneda'] == 'USD' and tasa else None
        if fecha and e['tipo'] == 'mp' and 'mp' in casos:
            fecha += timedelta(days=DEMORA)
        if fecha and e['tipo'] == COBRAR and 'clientes' in casos and not cambio:
            fecha += timedelta(days=DEMORA_CLIENTES)
        if e['tipo'] == 'bancos' and not e.get('impago') and 'bancos' in casos and fecha <= hasta:
            afuera['bancos'].append(dict(e, pesos=valor, atrasado=False, prevista=fecha))
            continue
        if e.get('vencido') and 'vencido' in casos:
            fecha = hasta  # Al final del plazo: antes sería suponer de más.
        if 'impago' in casos and 'con_impago' in e:
            valor = e['con_impago']
            if not valor:
                continue
        e = dict(e, pesos=valor, atrasado=bool(fecha and fecha < hoy and e['tipo'] != 'mp'), prevista=fecha)
        motivo = ('repetida' if e.get('repetida') else 'no_seguro' if e.get('no_seguro') else 'sin_confirmar' if e.get('sin_confirmar') else 'vencido' if e.get('vencido') and fecha is None else 'impago' if e.get('impago') and 'impago' not in casos else 'socios' if e.get('socios') and 'socios' not in casos else 'sin_fecha' if fecha is None else
                  'despues' if fecha > hasta else 'sin_cotizacion' if valor is None else '')
        if cambio and not motivo:
            if cambio == NO:
                motivo = 'no_va'
            else:
                fecha = mover(e, cambio, hoy)
                e.update(atrasado=False, prevista=fecha)
                motivo = 'despues' if fecha > hasta else ''
        if motivo:
            afuera[motivo].append(e)
        else:
            dias[max((fecha - hoy).days, 0)]['eventos'].append(e)
    saldo = inicial
    for d in dias:
        d['empieza'] = saldo
        # Una devolución de Mercado Pago baja lo que va a liberar: así «Entra» más lo posterior da «Por liberar».
        entra = lambda e: e['pesos'] > 0 or e['tipo'] == 'mp'
        d['entra'] = sum((e['pesos'] for e in d['eventos'] if entra(e)), Decimal(0))
        d['sale'] = sum((e['pesos'] for e in d['eventos'] if not entra(e)), Decimal(0))
        saldo += d['entra'] + d['sale']
        d['termina'] = saldo
    return dias, afuera


def por_semana(dias):
    """De lunes a domingo; la primera y la última pueden venir cortadas."""
    semanas = []
    for d in dias:
        if not semanas or d['fecha'].weekday() == 0:
            semanas.append([])
        semanas[-1].append(d)
    return [dict(desde=s[0]['fecha'], hasta=s[-1]['fecha'], nombre=rango(s[0]['fecha'], s[-1]['fecha'], dias[0]['fecha']), empieza=s[0]['empieza'], termina=s[-1]['termina'],
                 entra=sum((d['entra'] for d in s), Decimal(0)), sale=sum((d['sale'] for d in s), Decimal(0)), eventos=[e for d in s for e in d['eventos']]) for s in semanas]


def rango(desde, hasta, hoy):
    if desde == hasta:
        return 'Hoy' if desde == hoy else dia_corto(desde)
    return f'{desde.day} al {dia_corto(hasta)}' if desde.month == hasta.month else f'{dia_corto(desde)} al {dia_corto(hasta)}'


def entero(valor):
    """En la tabla por semana, sin centavos: el importe exacto de cada cosa está en «Día por día»."""
    redondo = valor.quantize(Decimal(1), ROUND_HALF_UP)
    return mostrar(redondo, 'n').removesuffix(',00') if redondo else '—'


def renglones(semanas):
    """La tabla: ingresos y egresos por semana, y de qué es cada uno. Lo que ya venció va aparte de lo que vence esa semana."""
    grupos = []
    for clave, nombre, signo in (('entra', 'Ingresos', 1), ('sale', 'Egresos', -1)):
        por_tipo = defaultdict(lambda: [Decimal(0)] * len(semanas))
        for n, s in enumerate(semanas):
            for e in s['eventos']:
                if (e['pesos'] > 0 or e['tipo'] == 'mp') == (signo > 0):
                    por_tipo[e['tipo'], bool(e.get('estimado')), bool(e['atrasado'] and e['tipo'] == PAGAR)][n] += e['pesos'] * signo
        hijos = [dict(nombre=TIPOS.get(tipo, tipo.capitalize()) + ' vencidos' * vencido, estimado=estimado, valores=[entero(v) for v in valores], total=entero(sum(valores)), suma=sum(valores))
                 for (tipo, estimado, vencido), valores in por_tipo.items()]
        grupos.append(dict(clave=clave, nombre=nombre, valores=[entero(s[clave] * signo) for s in semanas], total=entero(sum(s[clave] for s in semanas) * signo), hijos=sorted(hijos, key=lambda h: -h['suma'])))
    return grupos


def mas_justo(dias):
    return min(dias, key=lambda d: (d['termina'], d['fecha']))


def escribir(eventos, juntar=True):
    # Lo de Mercado Pago, lo de Tango y las cuotas van en un renglón por tipo: son decenas o cientos.
    for tipo, quien, concepto in (('mp', None, 'cobros ya hechos'), (COBRAR, 'Clientes', 'facturas'), (TERCEROS, 'Cheques en cartera', 'de terceros'),
                                  (PAGAR, 'Proveedores', 'facturas'), (PROPIOS, 'Cheques propios', 'por debitar'),
                                  ('bancos', 'Préstamos', 'cuotas'), ('impuestos', 'Impuestos', 'vencimientos')) if juntar else ():
        for moneda in dict.fromkeys(e['moneda'] for e in eventos):
            juntos = [e for e in eventos if (e['tipo'], e['moneda']) == (tipo, moneda)]
            if not juntos or any(e.get('vencido') or e.get('impago') for e in juntos):
                continue
            eventos = [e for e in eventos if (e['tipo'], e['moneda']) != (tipo, moneda)] + [dict(juntos[0], importe=sum(e['importe'] for e in juntos), fecha=None, quien=quien or juntos[0]['quien'], concepto=concepto)]
    return [dict(quien=e['quien'], concepto=e['concepto'], texto=mostrar(e['importe'] if e['tipo'] == 'mp' else abs(e['importe']), 'n', e['moneda']), fecha=None if e.get('impago') else e['fecha']) for e in eventos]


def datos_a_mirar(tango, otros, faltan, cuentas, dobles=(), parecidas=()):
    """Lo que falta o quedó viejo, en una sola lista."""
    dia = lambda fecha: f'{fecha:%d/%m/%Y}'
    avisos = [f"No llegó de Tango: {', '.join(tango['faltan'])}. No está en esta cuenta."] if tango and tango['faltan'] else []
    avisos += [f"Las listas de Tango de {', '.join(tango['desfasadas'])} son de días distintos: lo pagado con cheques nuevos se cuenta una sola vez, pero puede faltar algún cheque de estos días."] if tango and tango['desfasadas'] else []
    avisos += [f"No llegó la lista de {f}: {'solo está lo estimado' if f == 'impuestos' and 'Impuestos de todos los meses' not in otros['sin_estimar'] else 'no está en esta cuenta'}." for f in (otros['faltan'] if otros else ())]
    avisos += [f"Falta el saldo de {', '.join(faltan)}: no está sumado."] if faltan else []
    avisos += [f"{', '.join(dobles)} entra por dos caminos. Si es la misma cuenta, está sumada dos veces."] if dobles else []
    avisos += [f"{e['quien']}: hay una deuda cargada a mano igual a otra de las listas, pero con otra fecha. Se restan las dos." for e in parecidas]
    avisos += [f"El saldo de {c['nombre']} es del {dia(c['fecha'])}: lo que sigue puede estar corrido." for c in cuentas if c['vieja']]
    avisos += [f"La lista de {v['que']} es del {dia(v['fecha'])}: puede haber cobros y pagos posteriores." for v in (tango['viejas'] if tango else ())]
    return avisos + [f"La lista de {x['que']} es del {dia(x['fecha'])}: puede haber pagos y vencimientos posteriores." for x in (otros['listas'] if otros else ()) if x['vieja']]


def que_no_esta(tango, otros):
    """Lo que seguro va a salir y esta cuenta no tiene: va pegado al resultado, no al pie."""
    if otros:
        nombres = [n.lower() for n in otros['sin_estimar']] + [f for f in otros['faltan'] if f != 'impuestos']
    else:
        nombres = ['sueldos', 'impuestos', 'cuotas de préstamos'] if tango else ['mercadería nueva', 'publicidad', 'logística', 'impuestos sin cargar']
    return ', '.join(nombres)


def reunir(cliente, hoy):
    """Todo lo que se sabe de los próximos días, antes de proyectar. None si no hay un saldo de donde partir."""
    grupos = cajas(cliente, hoy)
    grupo = next((g for g in grupos if g['moneda'] == MONEDA and g['total'] is not None), None)
    if grupo is None:
        return None
    oficial = next((d['fila'] for d in dolares(cliente, hoy) if d['tipo'] == 'oficial' and d['fila'].venta), None)
    hasta = hoy + timedelta(days=DIAS)
    eventos = liberaciones(cliente, hoy) + salidas(cliente, hoy) + entradas(cliente, hoy) + falta_en_el_saldo(cliente, hoy) + gastos_fijos(cliente, hoy, hasta)
    tango = listas_tango(cliente, hoy) if tiene_tango(cliente) else None
    if tango:
        eventos += de_tango(cliente, hoy)
    from .impuestos_fechas import para_la_caja as impuestos_con_fecha  # «Impuestos» usa casi todo lo demás.
    impuestos = impuestos_con_fecha(cliente, hoy, hasta)
    eventos += impuestos
    otros = para_la_caja(cliente, hoy, hasta, impuestos)
    if otros:
        eventos += otros['eventos']
    eventos = sin_repetir(eventos, cliente, hoy, hasta)
    return dict(grupos=grupos, grupo=grupo, oficial=oficial, tasa=oficial.venta if oficial else None, hasta=hasta, eventos=eventos, tango=tango, otros=otros)


def previsto(cliente, hoy):
    """Los días de «Cash flow» tal como están, para el gráfico y los avisos de Inicio. None si no se puede armar la cuenta."""
    r = reunir(cliente, hoy)
    return proyectar(r['grupo']['total'], r['eventos'], r['tasa'], hoy)[0] if r else None


def pantalla_caja(cliente, pedidos=(), armados=()):
    """`pedidos` son las pruebas fijas y `armados`, los cambios que armó quien mira (ver `y_si.py`)."""
    hoy = timezone.localdate()
    r = reunir(cliente, hoy)
    if r is None:
        return dict(error='Falta el saldo en pesos de las cuentas. Sin eso no se puede armar la caja.')
    grupos, grupo, oficial, tasa, hasta, eventos, tango, otros = (r[k] for k in ('grupos', 'grupo', 'oficial', 'tasa', 'hasta', 'eventos', 'tango', 'otros'))

    # Un caso solo se ofrece si cambia algo.
    suman = lambda filas: plata(mostrar(abs(sum(e['importe'] for e in filas)), 'n', MONEDA))
    de_socios, como = [e for e in eventos if e.get('socios')], como_pagan(cliente, hoy)
    hay_cobros = any(e['tipo'] == COBRAR for e in eventos)
    ofrecer = [('seguro', 'Solo los cobros seguros', 'Mercado Pago, cheques y los clientes anotados como «Paga en fecha».', hay_cobros),
               ('probable', 'Los cobros más probables', 'Cada cliente paga con su demora de siempre, lo vencido entra el día que prometieron y los dudosos no pagan.', hay_cobros and any(como)),
               ('mp', f'Mercado Pago libera {DEMORA} días más tarde', '', any(e['tipo'] == 'mp' for e in eventos)),
               ('dolar', 'El dólar oficial sube 10%', format_html('Pasaría a {}.', mostrar((tasa * SUBA).quantize(CENTAVO), 'n', MONEDA)) if tasa else '',
                bool(tasa and any(e['moneda'] == 'USD' and ('socios' in pedidos or not e.get('socios')) for e in eventos))),
               ('socios', 'La empresa paga lo de los socios', 'Son los contenedores cargados con pago de los socios.', bool(de_socios)),
               ('clientes', f'Los clientes pagan {DEMORA_CLIENTES} días más tarde', 'Solo las facturas que todavía no vencieron.', any(e['tipo'] == COBRAR and e['fecha'] for e in eventos)),
               ('vencido', 'Se cobra todo lo vencido', format_html('Son {}, al final de los {} días.', plata(mostrar(sum(e['importe'] if e['moneda'] == MONEDA else (e['importe'] * (tasa or 0)).quantize(CENTAVO, ROUND_HALF_UP) for e in eventos if e.get('vencido')), 'n', MONEDA)), DIAS), any(e.get('vencido') for e in eventos)),
               ('bancos', 'No se pagan las cuotas de los bancos', format_html('Son {} en estos {} días. Se siguen debiendo.', suman(e for e in eventos if e['tipo'] == 'bancos' and not e.get('impago') and e['fecha'] <= hasta), DIAS),
                any(e['tipo'] == 'bancos' and not e.get('impago') and e['fecha'] <= hasta for e in eventos)),
               ('impago', 'Se paga hoy lo vencido con bancos e impuestos', format_html('Son {}.', suman(e for e in eventos if e.get('impago'))), any(e.get('impago') for e in eventos))]
    casos = [dict(codigo=c, nombre=n, detalle=d, elegido=c in pedidos) for c, n, d, sirve in ofrecer if sirve]
    elegidos = {c['codigo'] for c in casos if c['elegido']}

    base, _ = proyectar(grupo['total'], eventos, tasa, hoy)
    cobros, a_pagar = opciones(base, TIPOS)
    escritos = escribir_cambios(armados, cobros, a_pagar)
    cambios = [c['cambio'] for c in escritos]
    prueba = bool(elegidos or cambios)
    dias, afuera = proyectar(grupo['total'], eventos, tasa, hoy, elegidos, cambios, como) if prueba else (base, _)
    justo, final = mas_justo(dias), dias[-1]
    semanas = por_semana(dias)
    antes = por_semana(base) if prueba else [None] * len(semanas)
    grafico = [dict(nombre=s['nombre'], empieza=float(s['empieza']), termina=float(s['termina']), entra=float(s['entra']), sale=float(s['sale']), antes=float(a['termina']) if a else None) for s, a in zip(semanas, antes)]
    detalle = [dict(fecha=d['fecha'], termina=mostrar(d['termina'], 'n', MONEDA), negativo=d['termina'] < 0, filas=[dict(
        quien=e['quien'], concepto=e['concepto'], texto=mostrar(e['pesos'], 'n', MONEDA), entra=e['pesos'] > 0,
        original=mostrar(abs(e['importe']), 'n', e['moneda']) if e['moneda'] != MONEDA else '',
        estimado=e.get('estimado'), atrasado=e['prevista'] if e['atrasado'] else None) for e in sorted(d['eventos'], key=lambda e: (e['pesos'] < 0, e['quien']))])
        for d in dias if d['eventos']]
    motivos = (('no_seguro', 'Cobros que no se cuentan en esta prueba'), ('repetida', 'Está cargado a mano y también en Tango o en otra lista: se cuenta una sola vez'), ('sin_confirmar', f'Era para el {DIA_GASTOS} y no se sabe si se pagó: si falta, hay que restarlo'), ('vencido', 'Ya venció y no se sabe cuándo entra'), ('impago', 'Figura vencido y sin pagar'), ('bancos', 'Cuotas que no se pagan en esta prueba'), ('no_va', 'No se cobra o no se paga en esta prueba'), ('socios', 'Lo pagan los socios'), ('sin_fecha', 'No tiene fecha cargada'), ('despues', f'Es después del {dia_y_mes(hasta)}'),
               ('sin_cotizacion', 'Falta la cotización para pasarlo a pesos'))
    aparte = [dict(titulo=t, filas=escribir(afuera[k], juntar=k != 'no_va')) for k, t in motivos if afuera[k]]
    if otros and otros['parecen']:
        aparte.insert(0, dict(titulo='Posible pago detectado. Revisar antes de marcarlo pagado', filas=[dict(quien=f['quien'], fecha=None, texto=mostrar(f['debito']['importe'], 'n', MONEDA),
            concepto=f"{f['concepto']}, del {f['fecha']:%d/%m}: hay un débito parecido el {f['debito']['fecha']:%d/%m}" + ', que también puede ser de otro vencimiento' * bool(f['debito'].get('dudoso'))) for f in otros['parecen']]))
    # Antes y después, con lo que importa: el día más justo y cómo termina.
    comparacion = [dict(nombre=nombre, dia='hoy' if peor['fecha'] == hoy else dia_corto(peor['fecha']), justo=importe(peor['termina'], MONEDA), queda=importe(serie[-1]['termina'], MONEDA))
                   for nombre, serie in (('Como está', base), ('Con los cambios', dias)) for peor in [mas_justo(serie)]] if prueba else []
    for e in otros['explicacion'] if otros else ():
        if not e.get('falta'):
            e.update({k: importe(e[k], MONEDA)['corto'] for k in ('valor', 'minimo', 'maximo')})
    return dict(hoy=hoy, hasta=hasta, hasta_corto=dia_corto(hasta), tango=tango, otros=otros, tipos={e['tipo'] for e in eventos}, saldo=importe(grupo['total'], MONEDA), ojo=datos_a_mirar(tango, otros, grupo['faltan'], grupo['cuentas'], grupo['dobles'], [e for e in eventos if e.get('parecida')]),
        entra=importe(sum(d['entra'] for d in dias), MONEDA), sale=importe(sum(d['sale'] for d in dias), MONEDA), queda=importe(final['termina'], MONEDA),
        justo=dict(importe(justo['termina'], MONEDA), fecha=justo['fecha'], cuando='hoy' if justo['fecha'] == hoy else dia_corto(justo['fecha'])),
        grafico=grafico, comparacion=comparacion, semanas=[dict(s, empieza_texto=entero(s['empieza']), termina_texto=entero(s['termina'])) for s in semanas], renglones=renglones(semanas),
        detalle=detalle, casos=casos, elegidos=elegidos, no_estan=que_no_esta(tango, otros), hay_casos=prueba, cambios=escritos, cobros=cobros, a_pagar=a_pagar, cuando=CUANDO, no_va=NO, afuera=aparte,
        oficial=oficial and dict(valor=mostrar(oficial.venta, 'n', MONEDA), fecha=oficial.fecha), con_dolares=any(e['moneda'] == 'USD' for e in eventos),
        otras=[g['moneda'] for g in grupos if g['moneda'] != MONEDA and g['total'] is not None])
