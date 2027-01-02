"""Lo que hay que pagar además de los proveedores: cuotas de préstamos, impuestos, sueldos, comisiones, honorarios y gastos bancarios.

Las cuotas y los impuestos con fecha salen de las listas que ya ordena el sistema actual. Los sueldos y los demás gastos de todos los meses no están en
ninguna lista: se estiman con lo que salió en los últimos meses, según la categoría que ya trae cada movimiento.
"""
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re
from statistics import median

from django.db.models import Q

from . import models as m
from .bancos import datos, nombre_banco, normalizar, ultima_foto
from .cuentas import DIAS_CHEQUE, PAGAR, pendientes
from .gestion import Marcas, deudas_cargadas

CUOTAS, IMPUESTOS = 'Cuotas_prestamos', 'Impuestos_a_pagar'
NOMBRES = {CUOTAS: 'cuotas de préstamos', IMPUESTOS: 'impuestos'}
DIA_GASTOS = 10       # Los gastos fijos de un mes se pagan, a más tardar, el 10 del mes siguiente.
DIAS_LISTA = 35       # Se arman a mano, más o menos una vez por mes.
MESES = 3, 6          # Con menos de tres meses completos no se estima; más de seis ya es otra época.
TOLERANCIA = 5        # Días que se espera un pago atrasado antes de dar el mes por terminado.
ADELANTO = 10         # Lo pagado o facturado estos días antes de empezar el mes es de ese mes, si se suele pagar en la primera mitad.
CENTAVO = Decimal('0.01')
ANTES, DESPUES = 5, 60  # Días alrededor del vencimiento en los que se busca si ya salió del banco.
RECARGO = Decimal('1.05')  # Hasta cuánto más caro puede salir una cuota pagada tarde.
CLARO = Decimal(2) / 3  # Qué parte de lo que se le pagó a un proveedor tiene que ser de lo mismo para saber de qué es.
CERCA = 3             # Días de diferencia entre lo cargado a mano y otra lista para tomarlo como lo mismo. Con más, un pago semanal del mismo importe se confundiría.
CIFRAS_NUMERO, CIFRAS_CHEQUE = 5, 7  # Un número más corto se repite. Y el banco a veces le pone otras cifras adelante.
DEVUELTO = 5          # Un débito devuelto en estos días no se pagó.
BANCARIO = r'\bBANC|SOBREGIRO|DESCUBIERTO'
FISCAL = r'IMPUESTO|\bIVA\b|\bIIBB\b|INGRESOS BRUTOS|GANANCIAS|\b(ARCA|AFIP|ARBA|AGIP|ATM|DGR)\b|\bTASA\b|AUTONOMO|MONOTRIBUTO|SICORE|SUSS'
AGUINALDO = r'AGUINALDO|\bSAC\b'
# Con qué categorías del banco puede haber salido un vencimiento. Un pago a proveedores del mismo importe es otra cosa.
COMPATIBLES = {'bancos': r'^(PRESTAMO.*|GASTOS BANCARIOS|OTROS|)$', 'impuestos': r'^(IMPUESTO.*|OTROS|)$'}
# tipo: nombre, categoría de los movimientos, cómo puede estar cargado a mano y días de adelanto.
ESTIMADOS = {'sueldos': ('Sueldos', 'SUELDOS Y JORNALES', rf'^(?!.*({AGUINALDO})).*(SUELDO|JORNAL)', ADELANTO),
             'impuestos': ('Impuestos de todos los meses', 'IMPUESTOS', FISCAL, 0),
             # «Comisión bancaria» no es una comisión de ventas.
             'comisiones': ('Comisiones', 'COMISIONES', rf'^(?!.*({BANCARIO})).*COMISION', ADELANTO),
             'gastos_bancarios': ('Gastos bancarios', 'GASTOS BANCARIOS', rf'^(?=.*(GASTO|COMISION|INTERES))(?=.*({BANCARIO}))', 0),
             'honorarios': ('Honorarios y dividendos', 'HONORARIOS Y DIVIDENDOS', r'HONORARIO|DIVIDENDO', ADELANTO)}
SIEMPRE = ('sueldos', 'impuestos')  # Los tiene cualquier empresa: si no se pueden estimar, se dice. Los demás, solo si alguna vez hubo.


def hay_listas(cliente):
    """Quién usa esta parte: el que trae alguna de las dos listas o movimientos ya clasificados en algo que acá se estima."""
    clasificados = Q(datos__categoria__istartswith='préstamo') | Q(datos__categoria__istartswith='prestamo')
    for _, categoria, _, _ in ESTIMADOS.values():
        clasificados |= Q(datos__categoria__iexact=categoria)
    cargas = m.Carga.todos.filter(cliente=cliente)
    return cargas.filter(solapa__in=NOMBRES).exists() or cargas.filter(clasificados, solapa__in=('Banco_movimientos', 'Caja_movimientos')).exists()


def fechas_listas(cliente):
    """De qué día es la última lista buena de cada una."""
    ultimas = {}
    for fuente, parametros in m.Corrida.objects.filter(cliente=cliente, fuente__in=NOMBRES, es_control=False, estado='ok').order_by('pk').values_list('fuente', 'parametros'):
        ultimas[fuente] = date.fromisoformat(parametros['foto'])
    return ultimas


def vencimientos(cliente, hoy, estimar=False):
    """Un renglón por cuota o vencimiento de las listas, también los pagados."""
    filas, marcas = [], Marcas(cliente, hoy, estimar)
    con_clave = lambda solapa: m.Carga.objects.filter(cliente=cliente, solapa=solapa).order_by('fecha', 'pk').values_list('clave', 'datos')
    for clave, d in con_clave(CUOTAS):
        numero = f", cuota {d['cuota']}" if d.get('cuota') else ''
        estimada = 'ESTIMAD' in normalizar(d.get('notas'))
        filas.append(dict(tipo='bancos', origen=CUOTAS, clave=clave, empresa=d.get('empresa') or '', quien=nombre_banco(d['banco']), concepto=d['linea'] + numero + ', importe estimado' * estimada, estimado=estimada, fecha=date.fromisoformat(d['vencimiento']),
                          importe=Decimal(d.get('capital') or 0) + Decimal(d.get('interes') or 0), estado=d['estado'], banco=normalizar(d['banco'])))
    for clave, d in con_clave(IMPUESTOS):
        filas.append(dict(tipo='impuestos', origen=IMPUESTOS, clave=clave, empresa=d.get('empresa') or '', quien=d['impuesto'], concepto=d.get('periodo') or 'impuesto', fecha=date.fromisoformat(d['vencimiento']),
                          importe=Decimal(d['importe']), estado=d['estado'], estimado=False))
    for f in filas:
        f['pagado'], f['figura'], f['previsto'] = normalizar(f['estado']).startswith('PAGAD'), f['importe'], marcas.dia(f['origen'], f['clave'])
        if not f['pagado'] and f['importe']:
            # Al que se marcó entero le queda su importe: sirve para reconocer su débito y que no parezca de otro.
            queda = marcas.queda(f['origen'], f['clave'], f['importe'])
            f.update(pagado=not queda, importe=queda or f['importe'])
    return filas


def salidas_sueltas(cliente, desde, hoy):
    """Los débitos de bancos y cajas, sin los que volvieron a entrar a los pocos días."""
    salidas, vuelven = [], defaultdict(list)
    for solapa in ('Banco_movimientos', 'Caja_movimientos'):
        for d in datos(cliente, solapa):
            dia, importe, categoria = date.fromisoformat(d['fecha']), Decimal(d['importe']), normalizar(d.get('categoria'))
            if not desde <= dia <= hoy or categoria == 'TRANSFERENCIA INTERNA':
                continue
            if importe > 0:
                vuelven[normalizar(d['cuenta']), importe].append(dia)
            elif importe:
                salidas.append(dict(fecha=dia, importe=-importe, categoria=categoria, banco=normalizar(d['cuenta']), prestamo=categoria.startswith('PRESTAMO'), texto=f"{d.get('referencia') or ''} {d.get('concepto') or ''}"))
    quedan = []
    for s in salidas:
        vuelta = next((v for v in vuelven[s['banco'], s['importe']] if 0 <= (v - s['fecha']).days <= DEVUELTO), None)
        if vuelta:
            vuelven[s['banco'], s['importe']].remove(vuelta)
        else:
            quedan.append(s)
    return quedan


def buscar_cheques(cliente, filas, hoy):
    """Anota en cada cheque propio la salida del banco que lo pagó. Con el mismo número y el mismo importe es ese cheque.
    Sin el número, solo si un único cheque y una única salida tienen ese importe en esos días."""
    if not filas:
        return
    ayer = lambda dia: dia - timedelta(days=ANTES)
    desde = min(f['emision'] or ayer(f['fecha']) for f in filas)
    libres = [s for s in salidas_sueltas(cliente, desde, hoy) if s['categoria'] in ('CHEQUES', 'OTROS', '')]
    numeros = {id(s): {n.lstrip('0') for n in re.findall(r'\d+', s['texto'])} for s in libres}
    es_ese = lambda numero, otro: numero == otro or len(numero) >= CIFRAS_CHEQUE and otro.endswith(numero)

    def usar(f, s, **otros):
        f['debito'] = dict(fecha=s['fecha'], importe=s['importe'], **otros)
        libres.remove(s)

    def suyas(f):
        numero = (f['numero'] or '').lstrip('0')
        return [s for s in libres if len(numero) >= CIFRAS_NUMERO and s['importe'] == f['figura'] and s['fecha'] >= (f['emision'] or ayer(f['fecha'])) and any(es_ese(numero, n) for n in numeros[id(s)])]

    quedan, con_numero = [], [(f, {id(s) for s in suyas(f)}) for f in sorted(filas, key=lambda f: f['fecha'])]
    for f, cuales in con_numero:
        # Dos chequeras pueden tener el mismo número: si el banco debitó uno solo, no se sabe cuál.
        suya = next(iter(suyas(f)), None) if sum(bool(cuales & otras) for _, otras in con_numero) <= len(cuales) else None
        if suya:
            usar(f, suya, seguro=True)
        else:
            quedan.append(f)
    en_plazo = lambda f, s: s['importe'] == f['figura'] and ayer(f['fecha']) <= s['fecha'] <= f['fecha'] + timedelta(days=DIAS_CHEQUE) and s['categoria'] == 'CHEQUES'
    # Los que tienen número no se buscan por el importe: el banco lo escribe, y si no está es otro cheque.
    quedan = [f for f in quedan if not f['numero']]
    de_otros = set().union(*(cuales for _, cuales in con_numero))
    libres = [s for s in libres if id(s) not in de_otros]
    for f, hay in [(f, [s for s in libres if en_plazo(f, s)]) for f in quedan]:
        if len(hay) == 1 and sum(en_plazo(g, hay[0]) for g in quedan) == 1:
            usar(f, hay[0])


def buscar_debitos(cliente, filas, hoy):
    """Anota en cada vencimiento la salida que parece haberlo pagado. Es una pista: la lista manda hasta que alguien la corrija.

    Cada salida sirve para un solo vencimiento. Primero eligen los que ya figuran pagados, la más cercana a su fecha: si no, su débito taparía otro vencimiento.
    Si una misma salida podría ser de dos, no se adjudica a ninguno y los dos quedan marcados para revisar.
    """
    buscar = sorted((f for f in filas if f['importe'] > 0 and f['fecha'] <= hoy + timedelta(days=ANTES)), key=lambda f: f['fecha'])
    if not buscar:
        return
    libres = salidas_sueltas(cliente, buscar[0]['fecha'] - timedelta(days=ANTES), hoy)
    lejos = lambda f, s: (s['fecha'] - f['fecha']).days
    en_plazo = lambda f, s: -ANTES <= lejos(f, s) <= DESPUES and re.match(COMPATIBLES[f['tipo']], s['categoria']) and (f['tipo'] != 'bancos' or (s['banco'] + ' ').startswith(f['banco'] + ' '))

    def usar(f, elegidas):
        f['debito'] = dict(fecha=elegidas[0]['fecha'], importe=sum(s['importe'] for s in elegidas))
        for s in elegidas:
            libres.remove(s)

    def opciones(f):
        """Las formas en que pudo haberse pagado: el importe justo, o el del día con recargo si se pagó tarde."""
        if f['tipo'] == 'impuestos' and f['importe'] % 1000 == 0:
            return []  # Un importe redondo se repite: no prueba nada.
        justas = [[s] for s in libres if s['importe'] == f['importe'] and en_plazo(f, s)]
        if justas or f['tipo'] != 'bancos':
            return justas
        alcanza = lambda total, dias: f['importe'] <= total <= f['importe'] * (RECARGO if dias > 0 else 1)
        por_dia, otras = defaultdict(list), []
        for s in libres:
            if s['prestamo'] and en_plazo(f, s):
                por_dia[s['fecha']].append(s)
        for dia in sorted(por_dia):
            solas = [[s] for s in por_dia[dia] if alcanza(s['importe'], lejos(f, s))]
            otras += solas or ([por_dia[dia]] if alcanza(sum(s['importe'] for s in por_dia[dia]), lejos(f, por_dia[dia][0])) else [])
        return otras

    for f in buscar:
        if f['pagado'] and (hay := opciones(f)):
            usar(f, min(hay, key=lambda o: abs(lejos(f, o[0]))))
    pudo = [(f, hay) for f in buscar if not f['pagado'] and (hay := opciones(f))]
    while pudo:
        # Los que comparten alguna salida se resuelven juntos: si hay para todos, una cada uno; si no, no se sabe de quién es.
        grupo, usadas = [pudo.pop(0)], set()
        crecio = True
        while crecio:
            usadas = {id(s) for _, hay in grupo for o in hay for s in o}
            suma = [p for p in pudo if any(id(s) in usadas for o in p[1] for s in o)]
            pudo, grupo, crecio = [p for p in pudo if p not in suma], grupo + suma, bool(suma)
        if len(grupo) == 1:
            usar(grupo[0][0], grupo[0][1][0])
        elif all(len(o) == 1 for _, hay in grupo for o in hay) and len(usadas) >= len(grupo):
            for f, _ in sorted(grupo, key=lambda p: p[0]['fecha']):
                if hay := opciones(f):
                    usar(f, hay[0])
        else:
            for f, hay in grupo:
                f['debito'] = dict(fecha=hay[0][0]['fecha'], importe=sum(s['importe'] for s in hay[0]), dudoso=True)


def con_fecha(cliente, hoy, estimar=False):
    """Lo que vence de hoy en adelante, uno por uno, y lo vencido junto por banco o por impuesto. Aparte, lo que figura sin pagar y parece haber salido:
    se sigue contando como lo dice la lista, porque un débito parecido no prueba que se haya pagado."""
    eventos, vencido, parecen, filas = [], defaultdict(list), [], vencimientos(cliente, hoy, estimar)
    buscar_debitos(cliente, filas, hoy)
    for f in filas:
        if f['pagado']:
            continue
        if f.get('debito'):
            parecen.append(f)
        dia = f['previsto'] or f['fecha']
        if dia < hoy:
            vencido[f['tipo'], f['quien']].append(f)
        else:
            eventos.append(dict(fecha=dia, tipo=f['tipo'], quien=f['quien'], concepto=f['concepto'], importe=-f['importe'], moneda='ARS', estimado=f['estimado']))
    for (tipo, quien), juntos in sorted(vencido.items(), key=lambda v: -sum(f['importe'] for f in v[1])):
        que = 'cuota' if tipo == 'bancos' else 'vencimiento'
        eventos.append(dict(fecha=hoy, tipo=tipo, quien=quien, concepto=f"{len(juntos)} {que}{'' if len(juntos) == 1 else 's'}", importe=-sum(f['importe'] for f in juntos), moneda='ARS', impago=True,
                            vencimientos=[(f['fecha'], f['importe']) for f in juntos]))
    return eventos, sorted(parecen, key=lambda f: (f['debito']['fecha'], f['quien']))


def siguiente(mes):
    return (mes + timedelta(days=32)).replace(day=1)


def anterior(mes):
    return (mes - timedelta(days=1)).replace(day=1)


def sin_anulados(filas):
    """Las salidas que de verdad salieron: un pago anulado el mismo día vuelve con el mismo importe, en la misma cuenta, empresa y categoría."""
    que = lambda d: (d['fecha'], normalizar(d['cuenta']), d.get('empresa'), normalizar(d.get('categoria')), abs(Decimal(d['importe'])))
    anulados, quedan = Counter(que(d) for d in filas if not d['importe'].startswith('-')), []
    for d in filas:
        if d['importe'].startswith('-'):
            if anulados[que(d)]:
                anulados[que(d)] -= 1
            else:
                quedan.append(d)
    return quedan


def salidas_por_dia(cliente, hoy):
    """Cuánto salió cada día por categoría, y entre qué fechas hay movimientos de todas las fuentes."""
    por_dia, primeras, ultimas = defaultdict(lambda: defaultdict(Decimal)), [], []
    for solapa in ('Banco_movimientos', 'Caja_movimientos'):
        filas = [d for d in datos(cliente, solapa) if date.fromisoformat(d['fecha']) <= hoy]
        for d in sin_anulados(filas):
            por_dia[normalizar(d.get('categoria'))][date.fromisoformat(d['fecha'])] -= Decimal(d['importe'])
        if filas:
            primera, ultima = (date.fromisoformat(f(d['fecha'] for d in filas)) for f in (min, max))
            primeras.append(primera)
            # Una caja quieta igual está al día: Tango manda la lista entera. De un banco no se sabe, porque un extracto puede faltar.
            foto = ultima_foto(cliente, solapa) if solapa == 'Caja_movimientos' else None
            ultimas.append(max(ultima, min(foto or ultima, hoy)))
    return por_dia, max(primeras, default=None), min(ultimas, default=None)


def meses_completos(primera, ultima, hoy):
    """Los últimos meses con datos de punta a punta, del más nuevo al más viejo."""
    if primera is None:
        return []
    desde, meses = primera if primera.day == 1 else siguiente(primera), []
    mes = anterior(min(ultima + timedelta(days=1), hoy).replace(day=1))  # Con datos hasta el último día, ese mes está entero.
    while mes >= desde and len(meses) < MESES[1]:
        meses.append(mes)
        mes = anterior(mes)
    return meses


def dia_habitual(por_dia, meses):
    """El día en que suele haber salido la mitad de lo del mes."""
    dias = []
    for mes in meses:
        propios = sorted((d, v) for d, v in por_dia.items() if d.replace(day=1) == mes)
        total, suma = sum(v for _, v in propios), Decimal(0)
        for dia, valor in propios:
            suma += valor
            if suma * 2 >= total:
                dias.append(dia.day)
                break
    return int(median(dias))


def nombre_simple(texto):
    """Sin acentos, comas ni puntos: «Pérez, Juan» y «PEREZ JUAN» son lo mismo."""
    return ' '.join(re.sub(r'[^A-Z0-9]+', ' ', normalizar(texto)).split())


def buscar_repetida(otras, nombres, importe, fecha, hasta):
    """¿Esta deuda cargada a mano ya está en otra lista? Mismo nombre, mismo importe y casi el mismo día. Usa cada una de las otras una sola vez.
    `otras`: {(nombre, importe): [fechas]}. Devuelve True, False o «parecida»: coincide todo menos la fecha, así que puede ser otra cuota y se restan las dos."""
    parecida = False
    for nombre in nombres:
        fechas = otras.get((nombre_simple(nombre), importe), [])
        # Si la otra vence después del plazo no se está restando: sacar esta la haría desaparecer.
        sirven = [f for f in fechas if fecha is None or abs((f - fecha).days) <= CERCA and (f <= hasta or fecha > hasta)]
        if sirven:
            fechas.remove(min(sirven, key=lambda f: abs((f - fecha).days) if fecha else 0))
            return True
        parecida = parecida or bool(fechas)
    return 'parecida' if parecida else False


def facturas_de_estimados(cliente, hoy):
    """Las facturas pendientes de quienes cobran algo que acá se estima: ya se restan en «A pagar» y no hay que contarlas otra vez.

    De qué es cada proveedor lo dicen los pagos anteriores: el movimiento de caja trae el nombre completo, a veces junto a otro («Pérez, Juan · PEREZ»).
    Solo si está claro: al menos dos tercios de lo que se le pagó tiene que ser de lo mismo.
    Cada una cuenta por el día en que se emitió, no por el que vence: suelen pagarse antes de vencer. Así, pagarla no cambia de qué mes es.
    """
    facturas = [f for f in pendientes(cliente, hoy, estimar=True) if f['solapa'] == PAGAR and not f['motivo']]
    if not facturas:
        return []
    buscados, cobro = {nombre_simple(f['quien']) for f in facturas}, defaultdict(lambda: defaultdict(Decimal))
    for solapa in ('Banco_movimientos', 'Caja_movimientos'):
        for d in sin_anulados([d for d in datos(cliente, solapa) if date.fromisoformat(d['fecha']) <= hoy]):
            for nombre in {nombre_simple(p) for p in (d.get('concepto') or '').split('·')} & buscados:
                cobro[nombre][normalizar(d.get('categoria'))] -= Decimal(d['importe'])
    tipos = {categoria: tipo for tipo, (_, categoria, _, _) in ESTIMADOS.items()}
    de = {nombre: tipos.get(categoria) for nombre, por_categoria in cobro.items() for categoria, suma in por_categoria.items() if suma >= sum(por_categoria.values()) * CLARO}
    dia = lambda f: date.fromisoformat(f['emision']) if f['emision'] else max(f['fecha'], hoy)
    return [dict(tipo=tipo, quien=f['quien'], concepto='', fecha=dia(f), vence=f['fecha'], importe=-f['importe']) for f in facturas if (tipo := de.get(nombre_simple(f['quien'])))]


def cargado_a_mano(cliente, palabras, cargadas):
    """Los gastos fijos y las deudas con vencimiento que hablan de eso. Una deuda sin vencimiento no se resta en la caja: tampoco reemplaza lo estimado."""
    dice = lambda d, *campos: re.search(palabras, ' '.join(normalizar(d.get(c)) for c in campos))
    return ([d for d in datos(cliente, 'Gastos_fijos') if dice(d, 'concepto', 'proveedor', 'categoria')],
            [(date.fromisoformat(d['vencimiento']), d) for d in cargadas if d.get('vencimiento') and dice(d, 'acreedor', 'concepto')])


def vigente(gasto, mes):
    return date.fromisoformat(gasto['desde']) < siguiente(mes) and (not gasto.get('hasta') or date.fromisoformat(gasto['hasta']) >= mes)


def ya_es_deuda(gasto, mes, deudas):
    """Si el gasto fijo de ese mes ya está cargado como deuda. Con proveedor, un concepto igual («Alquiler») de otra empresa es otra deuda."""
    quien, que = normalizar(gasto.get('proveedor')), normalizar(gasto['concepto'])
    return any(d['fecha'][:7] == f'{mes:%Y-%m}' and d['moneda'] == gasto['moneda'] and (normalizar(d['acreedor']) == quien if quien else que in (normalizar(d['acreedor']), normalizar(d.get('concepto')))) for d in deudas)


def estimar(cliente, hoy, hasta, listados):
    """Lo de todos los meses que falta pagar, un renglón por mes. `listados`: lo que ya se resta aparte, con su fecha."""
    movimientos, primera, ultima = salidas_por_dia(cliente, hoy)
    meses, eventos, explicacion = meses_completos(primera, ultima, hoy), [], []
    por_ver = [anterior(hoy.replace(day=1))]
    while siguiente(por_ver[-1]) <= hasta:
        por_ver.append(siguiente(por_ver[-1]))
    cargadas = deudas_cargadas(cliente, hoy, estimar=True)
    aguinaldos = cargado_a_mano(cliente, AGUINALDO, cargadas)
    for tipo, (nombre, categoria, palabras, adelanto) in ESTIMADOS.items():
        gastos, deudas = cargado_a_mano(cliente, palabras, cargadas)
        # Un sueldo cargado a mano es todo el sueldo. Un impuesto, una comisión o un honorario puede ser uno de varios: se descuenta y el resto se sigue estimando.
        entero = lambda d: tipo == 'sueldos' or d['moneda'] != 'ARS'
        fijo = lambda mes: any(entero(g) and vigente(g, anterior(mes)) for g in gastos)
        if all(fijo(mes) for mes in por_ver[1:]):
            continue  # Ya sale como gasto fijo.
        por_dia = movimientos.get(categoria, {})
        if not any(por_dia.values()) and tipo not in SIEMPRE:
            continue
        totales = [sum((v for d, v in por_dia.items() if d.replace(day=1) == mes), Decimal(0)) for mes in meses]
        con_datos = [mes for mes, total in zip(meses, totales) if total]
        if len(con_datos) < MESES[0]:
            explicacion.append(dict(nombre=nombre, falta=True))
            continue
        valor = Decimal(median(totales)).quantize(CENTAVO, ROUND_HALF_UP)
        habitual = dia_habitual(por_dia, con_datos)
        if habitual + TOLERANCIA > 31 - ADELANTO:
            adelanto = 0  # Se paga a fin de mes: lo de esos días es de este mes, no un adelanto del otro.
        salio = lambda desde, antes_de: sum((v for d, v in por_dia.items() if desde <= d < antes_de), Decimal(0))
        # Lo que está cargado a mano y también en una lista ya se descuenta por la lista: contarlo dos veces dejaría la estimación corta.
        otras = defaultdict(list)
        for e in listados:
            if e['tipo'] == tipo and not e.get('impago'):
                otras[nombre_simple(e['quien']), -e['importe']].append(e.get('vence') or e['fecha'])
        en_lista = {id(d) for dia, d in deudas if d.get('pagada') is False and buscar_repetida(otras, (d.get('acreedor') or '', d.get('concepto') or ''), Decimal(d['importe']), dia, hasta) is True}
        cubierto, de_aguinaldo = [], Decimal(0)
        for mes in por_ver:
            # Lo pagado, lo facturado y lo cargado a mano se reparten con el mismo corte, así pasar de una cosa a la otra no cambia la cuenta.
            empieza, termina = mes - timedelta(days=adelanto), siguiente(mes) - timedelta(days=adelanto)
            fecha = mes.replace(day=min(habitual, monthrange(mes.year, mes.month)[1]))
            suyas = [d for dia, d in deudas if empieza <= dia < termina]
            a_mano = sum((Decimal(d['importe']) for d in suyas if d.get('pagada') is False and id(d) not in en_lista), Decimal(0)) + sum(
                (Decimal(g['importe_mensual']) for g in gastos if vigente(g, anterior(mes)) and not ya_es_deuda(g, anterior(mes), cargadas) and mes.replace(day=DIA_GASTOS) >= hoy), Decimal(0))
            if mes > por_ver[0]:
                cubierto.append(a_mano >= valor)
            if fecha + timedelta(days=TOLERANCIA) >= hoy and fecha <= hasta and not fijo(mes) and not any(entero(d) for d in suyas):
                resta = valor - salio(empieza, termina) + de_aguinaldo - a_mano - sum(-e['importe'] for e in listados if e['tipo'] == tipo and not e.get('impago') and empieza <= e['fecha'] < termina)
                if resta > 0:
                    # Si se simula pagar lo vencido, lo vencido de este mes ya es parte de lo estimado.
                    atrasado = sum((v for e in listados if e['tipo'] == tipo and e.get('impago') for d, v in e['vencimientos'] if empieza <= d < termina), Decimal(0))
                    eventos.append(dict(fecha=max(fecha, hoy), tipo=tipo, quien=nombre, concepto='estimado', importe=-resta, moneda='ARS', estimado=True, con_impago=-max(resta - atrasado, Decimal(0))))
            de_aguinaldo = Decimal(0)
            if tipo == 'sueldos' and mes.month in (6, 12):
                fecha, medio = mes.replace(day=30 if mes.month == 6 else 18), (valor / 2).quantize(CENTAVO, ROUND_HALF_UP)
                pagado = max(salio(min(fecha - timedelta(days=TOLERANCIA), termina), termina), salio(empieza, termina) - valor, Decimal(0))
                if mes.month == 6:
                    # Lo de fin de junio puede ser el aguinaldo o un adelanto de julio: primero completa el aguinaldo y el resto es de julio.
                    de_aguinaldo = min(salio(termina, siguiente(mes)), max(medio - pagado, Decimal(0)))
                    pagado += de_aguinaldo
                a_mano = any(mes <= dia < siguiente(mes) for dia, _ in aguinaldos[1]) or any(vigente(g, mes) or vigente(g, anterior(mes)) for g in aguinaldos[0])
                if hoy <= fecha <= hasta and not a_mano and medio > pagado:
                    eventos.append(dict(fecha=fecha, tipo=tipo, quien=nombre, concepto='aguinaldo, estimado', importe=pagado - medio, moneda='ARS', estimado=True))
        if all(cubierto):
            continue  # Lo cargado a mano ya alcanza para todos estos meses.
        explicacion.append(dict(nombre=nombre, valor=valor, minimo=min(totales), maximo=max(totales), meses=len(meses), dia=habitual, sueldos=tipo == 'sueldos'))
    return eventos, explicacion


def para_la_caja(cliente, hoy, hasta, aparte=()):
    """`aparte`: los impuestos con fecha propia (ver `impuestos_fechas.py`), que ya se restan solos."""
    if not hay_listas(cliente):
        return None
    llegaron, (eventos, parecen), facturas = fechas_listas(cliente), con_fecha(cliente, hoy), facturas_de_estimados(cliente, hoy)
    estimados, explicacion = estimar(cliente, hoy, hasta, con_fecha(cliente, hoy, estimar=True)[0] + facturas + list(aparte))
    return dict(eventos=eventos + estimados, parecen=parecen, explicacion=explicacion, faltan=[n for s, n in NOMBRES.items() if s not in llegaron],
                con_facturas=bool(facturas), sin_estimar=[e['nombre'] for e in explicacion if e.get('falta')],
                listas=[dict(que=NOMBRES[s], fecha=llegaron[s], vieja=(hoy - llegaron[s]).days > DIAS_LISTA) for s in NOMBRES if s in llegaron])
