"""Los pases entre cuentas propias que el banco no nombra como tales. Mover plata de una cuenta a otra no es cobrar ni pagar.

La categoría original no se toca en la base: se corrige al leer, así las cuentas del mes, los gastos estimados y los débitos parecidos dicen lo mismo.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import re

INTERNA = 'Transferencia Interna'
# Lo único que se puede corregir. Un sueldo, un impuesto o un cheque tienen un texto propio del banco.
CORREGIBLES = ('COBRANZA FACTURAS', 'PROVEEDORES MP Y LOGIST.', 'OTROS', 'SIN CATEGORIA', '')
CUENTA_ENTERA = 8  # Con menos cifras, un número de cuenta puede aparecer de casualidad adentro de otro.
CERCA = 3  # Días entre una punta y la otra.


def con_pases(filas):
    """Devuelve los mismos movimientos, con los pases entre cuentas propias en su categoría."""
    from .bancos import normalizar  # Ese archivo usa este.
    filas = list(filas)
    cuentas = {d['cuenta'] for d in filas}
    if len(cuentas) < 2:
        return filas
    # El nombre de la cuenta puede traer más de un número: «GALICIA 0005459-5 070-1».
    numeros = {c: {n for n in [re.sub(r'\D', '', c), *(re.sub(r'\D', '', p) for p in c.split())] if len(n) >= CUENTA_ENTERA} for c in cuentas}
    de_quien = defaultdict(set)
    for cuenta, suyos in numeros.items():
        for n in suyos:
            de_quien[n].add(cuenta)
    sirve = lambda d: normalizar(d.get('categoria')) in CORREGIBLES
    cambian = set()
    # 1. El texto trae el número de otra cuenta propia, y allá está el importe contrario: el número solo podría ser el de una factura.
    puntas = defaultdict(list)
    for d in filas:
        puntas[d['cuenta'], Decimal(d['importe'])].append(date.fromisoformat(d['fecha']))
    for i, d in enumerate(filas):
        if sirve(d):
            nombradas = {c for escrito in re.findall(r'\d+', d.get('concepto') or '') for n, suyas in de_quien.items() if escrito.endswith(n) for c in suyas - {d['cuenta']}}
            if any(abs((dia - date.fromisoformat(d['fecha'])).days) <= CERCA for c in nombradas for dia in puntas[c, -Decimal(d['importe'])]):
                cambian.add(i)
    # 2. Un banco dice que es un pase y del otro lado hay, ese mismo día, un solo movimiento por el importe contrario.
    por_importe = defaultdict(list)
    for i, d in enumerate(filas):
        por_importe[d['fecha'], abs(Decimal(d['importe']))].append(i)
    interna = lambda i: i in cambian or normalizar(filas[i].get('categoria')) == INTERNA.upper()
    for juntos in por_importe.values():
        dicen = [i for i in juntos if interna(i)]
        otros = [i for i in juntos if not interna(i) and sirve(filas[i])]
        if len(dicen) == len(otros) == 1:
            a, b = filas[dicen[0]], filas[otros[0]]
            if a['cuenta'] != b['cuenta'] and Decimal(a['importe']) == -Decimal(b['importe']):
                cambian.add(otros[0])
    return [dict(d, categoria=INTERNA) if i in cambian else d for i, d in enumerate(filas)]
