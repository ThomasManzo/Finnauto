"""«El mes» de quien trae bancos y cajas ya clasificados: en qué entró y en qué se fue la plata, y si eso explica los saldos.

La categoría viene puesta en cada movimiento: acá no se clasifica nada, solo se suma.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal


from .bancos import cuentas_propias, datos, hasta_donde, normalizar
from .compromisos import anterior, siguiente
from .tablas import importe, mostrar

MONEDA = 'ARS'
FUENTES = {'Banco_movimientos': 'banco-movimientos', 'Caja_movimientos': 'caja-movimientos'}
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
    return [dict(fecha=date.fromisoformat(d['fecha']), cuenta=d['cuenta'], importe=Decimal(d['importe']), categoria=' '.join((d.get('categoria') or SIN_CATEGORIA).split()),
                 concepto=d.get('concepto') or '', solapa=solapa) for solapa in FUENTES for d in datos(cliente, solapa) if d['fecha'] <= hoy.isoformat()]


def clave_de(categoria):
    limpia = normalizar(categoria)
    return PRESTAMOS if limpia == PRESTAMOS + 'S' else limpia


def empieza(movs):
    """Desde qué día hay datos de todo: si las cajas llegaron después que los bancos, manda el día de las cajas."""
    return max(min(v['fecha'] for v in movs if v['solapa'] == s) for s in {v['solapa'] for v in movs})


def meses_con_movimientos(movs):
    """Del más nuevo al más viejo. El primero puede haber empezado a mitad de mes: se muestra y se avisa."""
    if not movs:
        return []
    mes = max(v['fecha'] for v in movs).replace(day=1)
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


def pantalla_categorias(cliente, mes, hoy, movs):
    elegido = date.fromisoformat(mes + '-01')
    claves = [c for c in reversed(meses_con_movimientos(movs)) if c <= mes][-MESES_A_LA_VISTA:]
    por_mes, nombres = {c: [] for c in claves}, {}
    for v in movs:
        if f"{v['fecha']:%Y-%m}" in por_mes:
            por_mes[f"{v['fecha']:%Y-%m}"].append(v)
            nombres.setdefault(clave_de(v['categoria']), v['categoria'])
    cuentas, _ = cuentas_propias(cliente, hoy)
    sumas, meses = defaultdict(lambda: defaultdict(Decimal)), {}
    for clave, propios in por_mes.items():
        primero = date.fromisoformat(clave + '-01')
        control, sin_cuenta = controlar(cuentas, propios, primero, siguiente(primero))
        propios = sin_anulados(propios)
        for v in propios:
            categoria = clave_de(v['categoria'])
            sumas[categoria, v['importe'] > 0 if categoria in DOS_PUNTAS else None][clave] += v['importe']
        meses[clave] = dict(movs=propios, control=control, sin_cuenta=sin_cuenta, empezo=sumar(c['empezo'] for c in control), termino=sumar(c['termino'] for c in control))
    entra, sale, historia = [], [], defaultdict(Decimal)
    for v in movs:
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
        x['diferencia'] = None if None in (x['empezo'], x['termino']) else x['termino'] - x['empezo'] - x['resultado'] - x['pases']

    celda = lambda valor, clave: dict(texto='—' if valor is None else mostrar(valor, 'n', MONEDA), elegido=clave == mes, negativo=bool(valor and valor < 0))
    fila = lambda nombre, valores, clase='': dict(nombre=nombre, clase=clase, valores=[celda(valores(c), c) for c in claves])
    # Mandan los importes del mes elegido; los que ese mes no tuvieron nada quedan al final.
    orden = lambda filas: sorted(filas, key=lambda f: (-abs(f[1][mes]), -abs(sum(f[1].values()))))
    bloques = [dict(titulo=titulo, filas=[fila(nombres[c], lambda k, v=v: v[k] or None) for c, v in orden(filas)], total=fila(total, lambda k, campo=campo: meses[k][campo], 'total'))
               for titulo, total, filas, campo in (('Entró por', 'Entró', entra, 'entro'), ('Se fue en', 'Salió', sale, 'salio'))]
    saldo = [fila('Saldo al empezar', lambda k: meses[k]['empezo']), fila('Entró menos salió', lambda k: meses[k]['resultado'])]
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
    return dict(tarjetas=[dict(titulo=t, nota=n, importe=importe(actual[k], MONEDA)) for t, k, n in (
            ('Entró', 'entro', 'Sin los pases entre cuentas propias.'), ('Salió', 'salio', 'Bancos y cajas, todo junto.'),
            ('Resultado de caja', 'resultado', 'Entró menos salió. No es la ganancia.'), ('Sin préstamos', 'sin_prestamos', 'El resultado, sin lo que prestaron los bancos ni lo que se les devolvió.'))],
        meses=[dict(nombre=nombre_mes(c).split()[0], elegido=c == mes) for c in claves], bloques=bloques, saldo=saldo, detalle=detalle,
        no_cierran=no_cierran, sin_saldo=sin_saldo, calculados=calculados, sin_cuenta=sin_cuenta, cortos=cortos, empezo_despues=empezo_despues, cierra=cierra, cierran_bancos=cierran_bancos,
        total_no_cierra=bool(actual['diferencia']) and not no_cierran, pases=bool(actual['pases']),
        hasta=hasta_donde(cliente) if en_curso else [], en_curso=en_curso)
