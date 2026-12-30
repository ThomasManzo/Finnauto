"""«El mes» por categorías: en qué entró y en qué se fue la plata.

Quien trae bancos y cajas ya clasificados ve además si eso explica los saldos. Los demás ven la misma lista con la que se arman los asientos.
A los dos se les suma lo cargado a mano en la plataforma que no pasó por un banco. Lo que se clasificó en la pantalla vale también acá.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal


from .asientos import DEUDORES, SIN_CLASIFICAR, a_mano, reunir
from .asientos import PASES as PASES_ASIENTOS
from .bancos import cuentas_propias, datos, hasta_donde, normalizar
from .clasificar import VACIAS, de_que_es, reglas
from .compromisos import anterior, siguiente
from .tablas import importe, mostrar

MONEDA = 'ARS'
FUENTES = {'Banco_movimientos': 'banco-movimientos', 'Caja_movimientos': 'caja-movimientos'}
A_MANO = 'A mano'
PASES, PRESTAMOS = 'TRANSFERENCIA INTERNA', 'PRESTAMO'
# De qué lado va cada categoría no depende de un mes: una devolución de sueldo suelta no es un ingreso. Las demás van según toda su historia.
SON_ENTRADAS = ('COBRANZA', 'VENTA', 'DESCUENTO DE CHEQUE')
SON_SALIDAS = ('SUELDO', 'IMPUESTO', 'COMISION', 'HONORARIO', 'PROVEEDOR', 'GASTO')
# En estas, lo que entra y lo que sale son cosas distintas. En las demás, el signo contrario es una corrección y resta de su propia categoría.
DOS_PUNTAS = {PRESTAMOS, 'CHEQUES', 'OTROS'}
MESES_A_LA_VISTA = 4
MAS_GRANDES = 8
SIN_CATEGORIA = 'Sin categoría'


def movimientos(cliente, hoy):
    recordado, filas = reglas(cliente), []
    for solapa in FUENTES:
        for d in datos(cliente, solapa):
            if d['fecha'] <= hoy.isoformat():
                v = dict(fecha=date.fromisoformat(d['fecha']), cuenta=d['cuenta'], importe=Decimal(d['importe']), categoria=' '.join((d.get('categoria') or SIN_CATEGORIA).split()), concepto=d.get('concepto') or '', solapa=solapa)
                if recordado and normalizar(v['categoria']) in VACIAS:
                    v['categoria'] = nombre_aca(de_que_es(recordado, v['concepto'] or d.get('leyenda') or '', v['fecha'], v['cuenta'], v['importe']) or v['categoria'])
                filas.append(v)
    return filas


def nombre_aca(cuenta):
    """Las cuentas de los asientos, con el nombre que tienen en estas categorías."""
    return {PASES_ASIENTOS: PASES, DEUDORES: 'Cobranza', SIN_CLASIFICAR: 'Otros'}.get(cuenta, cuenta)


def cargado_a_mano(cliente, desde, hasta):
    """En pesos, como el resto de estas categorías. Un pase entre cuentas propias no es un gasto."""
    recordado = reglas(cliente)
    return [dict(fecha=dia, cuenta=cuenta, importe=valor, categoria=nombre_aca(contra if contra != SIN_CLASIFICAR else de_que_es(recordado, detalle, dia, cuenta, valor) or contra), concepto=detalle, solapa=A_MANO)
            for dia, cuenta, valor, moneda, contra, detalle in a_mano(cliente, desde, hasta) if moneda == MONEDA and contra != PASES_ASIENTOS]


def clave_de(categoria):
    limpia = normalizar(categoria)
    return PRESTAMOS if limpia == PRESTAMOS + 'S' else limpia


def empieza(movs):
    """Desde qué día hay datos de todo: si las cajas llegaron después que los bancos, manda el día de las cajas."""
    return max(min(v['fecha'] for v in movs if v['solapa'] == s) for s in {v['solapa'] for v in movs})


def meses_con_movimientos(movs, aparte=()):
    """Del más nuevo al más viejo. El primero puede haber empezado a mitad de mes: se muestra y se avisa. Un mes que por ahora solo tiene lo cargado a mano también está."""
    if not movs:
        return []
    mes = max(v['fecha'] for v in [*movs, *aparte]).replace(day=1)
    desde, meses = empieza(movs).replace(day=1), []
    while mes >= desde:
        meses.append(f'{mes:%Y-%m}')
        mes = anterior(mes)
    return meses


def sin_anulados(movs):
    """Saca los pares que se anulan el mismo día: igual importe, cuenta y categoría, al revés."""
    grupos = defaultdict(lambda: ([], []))
    for v in movs:
        grupos[v['fecha'], v['solapa'], normalizar(v['cuenta']), clave_de(v['categoria']), abs(v['importe'])][v['importe'] < 0].append(v)
    quedan = []
    for entra, sale in grupos.values():
        pares = min(len(entra), len(sale))
        quedan += entra[pares:] + sale[pares:]
    return quedan


def controlar(cuentas, movs, primero, termina):
    """Por cuenta: lo que había, lo que hubo al final y lo que no se explica con sus movimientos. Aparte, los movimientos que no son de ninguna.

    El saldo de una caja sale de su último cierre contado más lo que se movió: sin un cierre en el mes, «cierra» contra sí mismo y no prueba nada.
    """
    de_quien = defaultdict(list)
    for n, c in enumerate(cuentas):
        for apodo in c['apodos'] | {normalizar(c['nombre'])}:
            de_quien[c['caja'], apodo].append(n)
    movio, sin_cuenta = defaultdict(Decimal), []
    for v in movs:
        # Una caja y un banco pueden llamarse igual, y dos bancos tener el mismo número: cada movimiento va a una sola cuenta o a ninguna.
        cuales = de_quien[v['solapa'] == 'Caja_movimientos', normalizar(v['cuenta'])]
        if len(cuales) == 1:
            movio[cuales[0]] += v['importe']
        else:
            sin_cuenta.append(v)
    filas = []
    for n, c in enumerate(cuentas):
        antes = lambda dia: next((c['saldos'][d] for d in sorted(c['saldos'], reverse=True) if d < dia), None)
        empezo, termino = antes(primero), antes(termina)
        filas.append(dict(nombre=c['nombre'], caja=c['caja'], empezo=empezo, termino=termino, diferencia=None if None in (empezo, termino) else termino - empezo - movio[n],
                          calculado=c['caja'] and not any(primero <= d < termina for d in c['contados'])))
    return filas, sin_cuenta


def ultimo_habil(dia):
    """El viernes, si cae en fin de semana. Los feriados no se miran: a lo sumo avisa de más."""
    return dia - timedelta(days=max(dia.weekday() - 4, 0))


def sumar(valores):
    valores = list(valores)
    return None if not valores or None in valores else sum(valores, Decimal(0))


def pantalla_categorias(cliente, mes, hoy, movs, aparte=()):
    elegido = date.fromisoformat(mes + '-01')
    claves = [c for c in reversed(meses_con_movimientos(movs, aparte)) if c <= mes][-MESES_A_LA_VISTA:]
    por_mes, nombres = {c: [] for c in claves}, {}
    for v in [*movs, *aparte]:
        if f"{v['fecha']:%Y-%m}" in por_mes:
            por_mes[f"{v['fecha']:%Y-%m}"].append(v)
            nombres.setdefault(clave_de(v['categoria']), v['categoria'])
    cuentas, _ = cuentas_propias(cliente, hoy)
    sumas, meses = defaultdict(lambda: defaultdict(Decimal)), {}
    for clave, propios in por_mes.items():
        primero = date.fromisoformat(clave + '-01')
        control, sin_cuenta = controlar(cuentas, [v for v in propios if v['solapa'] != A_MANO], primero, siguiente(primero))
        propios = sin_anulados(propios)
        for v in propios:
            categoria = clave_de(v['categoria'])
            sumas[categoria, v['importe'] > 0 if categoria in DOS_PUNTAS else None][clave] += v['importe']
        meses[clave] = dict(movs=propios, control=control, sin_cuenta=sin_cuenta, empezo=sumar(c['empezo'] for c in control), termino=sumar(c['termino'] for c in control),
                            a_mano=sum((v['importe'] for v in propios if v['solapa'] == A_MANO), Decimal(0)))
    entra, sale, historia = [], [], defaultdict(Decimal)
    for v in [*movs, *aparte]:
        historia[clave_de(v['categoria'])] += v['importe']
    es_entrada = lambda c: c.startswith(SON_ENTRADAS) or not c.startswith(SON_SALIDAS) and historia[c] > 0
    for (categoria, punta), valores in sumas.items():
        if categoria != PASES and any(valores.values()):
            (entra if punta or punta is None and es_entrada(categoria) else sale).append((categoria, valores))
    suma = lambda filas, clave: sum((v[clave] for _, v in filas), Decimal(0))
    for clave, x in meses.items():
        x.update(entro=suma(entra, clave), salio=suma(sale, clave), pases=sumas[PASES, None][clave])
        x['resultado'] = x['entro'] + x['salio']
        x['sin_prestamos'] = x['resultado'] - sumas[PRESTAMOS, True][clave] - sumas[PRESTAMOS, False][clave]
        x['diferencia'] = None if None in (x['empezo'], x['termino']) else x['termino'] - x['empezo'] - x['resultado'] - x['pases'] + x['a_mano']

    celda = lambda valor, clave: dict(texto='—' if valor is None else mostrar(valor, 'n', MONEDA), elegido=clave == mes, negativo=bool(valor and valor < 0))
    fila = lambda nombre, valores, clase='': dict(nombre=nombre, clase=clase, valores=[celda(valores(c), c) for c in claves])
    # Mandan los importes del mes elegido; los que ese mes no tuvieron nada quedan al final.
    orden = lambda filas: sorted(filas, key=lambda f: (-abs(f[1][mes]), -abs(sum(f[1].values()))))
    bloques = [dict(titulo=titulo, filas=[fila(nombres[c], lambda k, v=v: v[k] or None) for c, v in orden(filas)], total=fila(total, lambda k, campo=campo: meses[k][campo], 'total'))
               for titulo, total, filas, campo in (('Ingresos', 'Total', entra, 'entro'), ('Egresos', 'Total', sale, 'salio'))]
    saldo = [fila('Saldo al empezar', lambda k: meses[k]['empezo']), fila('Ingresos menos egresos', lambda k: meses[k]['resultado'])]
    if any(x['a_mano'] for x in meses.values()):
        # No pasó por ninguna de estas cuentas: para llegar al saldo hay que sacarlo.
        saldo.append(fila('Sin lo cargado a mano', lambda k: -meses[k]['a_mano']))
    if any(x['pases'] for x in meses.values()):
        saldo.append(fila('Pases entre cuentas propias que no se compensan', lambda k: meses[k]['pases']))
    if any(x['diferencia'] for x in meses.values()):
        saldo.append(fila('Diferencia sin explicar', lambda k: meses[k]['diferencia'], 'diferencia'))
    saldo.append(fila('Saldo al terminar', lambda k: meses[k]['termino'], 'termino'))

    actual = meses[mes]
    por_categoria = defaultdict(list)
    for v in actual['movs']:
        por_categoria[clave_de(v['categoria'])].append(v)
    limites = dict(desde=elegido.isoformat(), hasta=min(date.fromordinal(siguiente(elegido).toordinal() - 1), hoy).isoformat())
    detalle = []
    for categoria, propios in sorted(por_categoria.items(), key=lambda x: -sum(abs(v['importe']) for v in x[1])):
        propios.sort(key=lambda v: (-abs(v['importe']), v['fecha']))
        solapas = [s for s in FUENTES if any(v['solapa'] == s for v in propios)]
        detalle.append(dict(nombre=nombres[categoria], cantidad=len(propios), total=mostrar(sum(v['importe'] for v in propios), 'n', MONEDA),
            filas=[dict(v, texto=mostrar(v['importe'], 'n', MONEDA)) for v in propios[:MAS_GRANDES]], hay_mas=len(propios) > MAS_GRANDES,
            # Lo que se busca no viaja en la dirección: cada uno es un botón que manda el mismo formulario que las tablas.
            enlaces=[dict(limites, nombre='Ver todos los de bancos' if s == 'Banco_movimientos' else 'Ver todos los de cajas', tabla=FUENTES[s], texto=nombres[categoria])
                     for s in solapas if nombres[categoria] != SIN_CATEGORIA]))
    from .resumen import nombre_mes
    en_curso = elegido <= hoy < siguiente(elegido)
    desde, no_cierran = empieza(movs), [dict(nombre=c['nombre'], caja=c['caja'], texto=mostrar(c['diferencia'], 'n', MONEDA)) for c in actual['control'] if c['diferencia']]
    sin_saldo = [c['nombre'] for c in actual['control'] if c['diferencia'] is None]
    calculados = [c['nombre'] for c in actual['control'] if c['calculado'] and c['diferencia'] is not None]
    sin_cuenta = sorted({v['cuenta'] for v in actual['sin_cuenta']})
    # Un banco que se quedó en el medio, o antes de empezar el mes, «cierra» contra sí mismo. Puede ser una cuenta quieta: por eso se pregunta, no se afirma.
    alcanza = elegido if en_curso else ultimo_habil(siguiente(elegido) - timedelta(days=1))
    cortos = [(nombre, dia) for nombre, dia in hasta_donde(cliente) if dia < alcanza]
    empezo_despues = desde if desde > elegido else None
    sin_problemas = bool(actual['control']) and not (no_cierran or sin_saldo or sin_cuenta or cortos or empezo_despues or actual['diferencia'] or actual['pases'])
    # Con una caja sin contar, lo único que quedó probado son los bancos.
    cierra, cierran_bancos = sin_problemas and not calculados, sin_problemas and bool(calculados) and not all(c['caja'] for c in actual['control'])
    return dict(tarjetas=[dict(titulo=t, importe=dict(importe(actual[k], MONEDA), **({'negativo': False} if k == 'salio' else {}))) for t, k in (
            ('Ingresos', 'entro'), ('Egresos', 'salio'), ('Ingresos menos egresos', 'resultado'), ('Sin préstamos', 'sin_prestamos'))],
        meses=[dict(nombre=nombre_mes(c).split()[0], elegido=c == mes) for c in claves], bloques=bloques, saldo=saldo, detalle=detalle,
        no_cierran=no_cierran, sin_saldo=sin_saldo, calculados=calculados, sin_cuenta=sin_cuenta, cortos=cortos, empezo_despues=empezo_despues, cierra=cierra, cierran_bancos=cierran_bancos,
        total_no_cierra=bool(actual['diferencia']) and not no_cierran, pases=bool(actual['pases']),
        hasta=hasta_donde(cliente) if en_curso else [], en_curso=en_curso)


def pantalla_asientos(cliente, mes, hoy):
    """Lo mismo para quien no trae las categorías puestas. Una tabla por moneda; el neto es el de la caja más lo cargado a mano.

    No lleva totales de cada lado: acá una devolución resta de lo suyo, y «Caja mes a mes» suma todo lo que entró y todo lo que salió.
    """
    from .resumen import nombre_mes
    primero = date.fromisoformat(mes + '-01')
    desde = primero
    for _ in range(MESES_A_LA_VISTA - 1):
        desde = anterior(desde)
    por = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    sueltos, faltan = defaultdict(list), 0
    for f in reunir(cliente, desde, min(siguiente(primero), hoy + timedelta(days=1))):
        if f['contra'] == PASES_ASIENTOS:
            continue
        clave, suelta = f"{f['dia']:%Y-%m}", f['contra'] == SIN_CLASIFICAR
        lado = (f['contra'], f['importe'] > 0 if suelta else None)
        por[f['moneda']][lado][clave] += f['importe']
        if clave == mes:
            faltan += suelta
            sueltos[f['moneda'], lado].append(f)
    tablas = []
    for moneda, categorias in sorted(por.items()):
        claves = sorted({c for v in categorias.values() for c in v})
        if mes not in claves:
            continue
        celda = lambda v, c: dict(texto=mostrar(v, 'n', moneda) if v else '—', elegido=c == mes)
        filas = {True: [], False: []}
        for lado, valores in sorted(categorias.items(), key=lambda x: (-abs(x[1][mes]), -abs(sum(x[1].values())))):
            if any(valores[c] for c in claves):
                filas[sum(valores.values()) > 0 if lado[1] is None else lado[1]].append(dict(nombre=lado[0], falta=lado[1] is not None and bool(valores[mes]), valores=[celda(valores[c], c) for c in claves],
                                                                                               mayores=mayores(sueltos[moneda, lado], moneda)))
        tablas.append(dict(moneda=moneda, meses=[dict(nombre=nombre_mes(c).split()[0], elegido=c == mes) for c in claves], bloques=[(t, filas[lado]) for t, lado in (('Ingresos', True), ('Egresos', False)) if filas[lado]],
                           neto=[celda(sum((v[c] for v in categorias.values()), Decimal(0)), c) for c in claves]))
    return dict(tablas=tablas, faltan=faltan)


def mayores(filas, moneda):
    filas = sorted(filas, key=lambda f: (-abs(f['importe']), f['dia']))
    return dict(cantidad=len(filas), filas=[dict(fecha=f['dia'], concepto=f['detalle'], cuenta=f['cuenta'], texto=mostrar(f['importe'], 'n', moneda)) for f in filas[:MAS_GRANDES]])
