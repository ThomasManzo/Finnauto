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
    interna = lambda d: normalizar(d.get('categoria')) == INTERNA.upper()
    dias, importes = [date.fromisoformat(d['fecha']) for d in filas], [Decimal(d['importe']) for d in filas]
    lejos = lambda i, j: abs((dias[i] - dias[j]).days)
    nombra = lambda d: {c for escrito in re.findall(r'\d+', d.get('concepto') or '') for n, suyas in de_quien.items() if escrito.endswith(n) for c in suyas}
    puntas = defaultdict(list)  # Dónde está cada importe.
    for i, d in enumerate(filas):
        if sirve(d) or interna(d):
            puntas[importes[i]].append(i)
    cambian, usados = set(), set()  # Cada movimiento es la punta de un solo pase.
    # 1. El texto trae el número de otra cuenta propia, y allá está el importe contrario: el número solo podría ser el de una factura.
    for i, d in enumerate(filas):
        if i in usados or not (sirve(d) or interna(d)):
            continue
        nombradas = nombra(d) - {d['cuenta']}
        otra = min((j for j in puntas[-importes[i]] if j not in usados and filas[j]['cuenta'] in nombradas and lejos(i, j) <= CERCA), key=lambda j: (d['cuenta'] not in nombra(filas[j]), lejos(i, j)), default=None) if nombradas else None
        if otra is not None:
            usados |= {i, otra}
            cambian |= {k for k in (i, otra) if sirve(filas[k])}
    # 2. Un banco dice que es un pase y del otro lado hay, ese mismo día, un solo movimiento por el importe contrario. Si en esos días hay otro, no se sabe cuál es.
    for i, d in enumerate(filas):
        if i in usados or not interna(d):
            continue
        otras = [j for j in puntas[-importes[i]] if j not in usados and filas[j]['cuenta'] != d['cuenta'] and lejos(i, j) <= CERCA]
        iguales = [j for j in puntas[importes[i]] if j != i and j not in usados and interna(filas[j]) and dias[j] == dias[i]]
        if len(otras) == 1 and dias[otras[0]] == dias[i] and not iguales:
            usados |= {i, otras[0]}
            cambian |= {otras[0]} if sirve(filas[otras[0]]) else set()
    return [dict(d, categoria=INTERNA) if i in cambian else d for i, d in enumerate(filas)]
