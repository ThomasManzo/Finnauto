"""«Deuda»: cuánto se debe a los bancos, cuánto cuesta y qué viene. Sale de la lista de cuotas, de los saldos en rojo y de lo que los bancos cobraron."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
import re

from .asientos import reunir
from .bancos import datos, nombre_banco, normalizar
from .compromisos import CUOTAS, vencimientos
from .gestion import falta_en_el_saldo
from .inicio import cajas

CERO = Decimal(0)
MESES_COSTO = 3
# Lo que cobran los bancos y Mercado Pago por prestar o adelantar plata, y por operar. En este orden.
COSTOS = (('Intereses', r'INTERES|\bINT\b|SOBREGIRO|DESCUBIERTO|FINANCIACION'), ('Cheques descontados', r'DESCUENTO DE (CHEQUE|DOCUMENTO|VALOR)'), ('Adelanto de cobros', r'ADELANTAR COBROS'),
          ('Impuesto al cheque', r'IMPUESTO AL CHEQUE|LEY 25\.?413'), ('Comisiones y gastos', r'GASTOS? BANCARIO|COMISION\w* BANCARIA|^COMISION|MANTENIMIENTO'))


def prestamos(cliente, hoy):
    """Uno por préstamo, del que más se debe al que menos. La tasa sale de la próxima cuota: interés sobre el capital que falta. Solo si se conocen los dos."""
    de_lista = {f['clave']: f for f in vencimientos(cliente, hoy) if f['origen'] == CUOTAS}
    from . import models as m
    grupos = defaultdict(list)
    for clave, d in m.Carga.objects.filter(cliente=cliente, solapa=CUOTAS).order_by('fecha', 'pk').values_list('clave', 'datos'):
        f = de_lista[clave]
        if not f['pagado'] and f['importe'] > 0:
            # De una cuota pagada en parte no se sabe cuánto queda de cada cosa.
            capital, interes = (Decimal(d[x]) if d.get(x) and f['importe'] == f['figura'] else None for x in ('capital', 'interes'))
            grupos[nombre_banco(d['banco']), d.get('empresa') or '', d['linea']].append(dict(fecha=f['fecha'], importe=f['importe'], capital=capital, interes=interes, total=f['figura']))
    lista = []
    for (banco, empresa, linea), cuotas in grupos.items():
        por_venir = [c for c in cuotas if c['fecha'] >= hoy]
        # Si a una cuota le falta el dato, la suma sería una parte y parecería el total.
        entero = lambda campo: sum((c[campo] for c in cuotas), CERO) if all(c[campo] is not None for c in cuotas) else None
        proxima = por_venir[0] if por_venir else None
        resto = sum((c['capital'] or CERO for c in por_venir), CERO)
        # Entre una cuota y la siguiente hay un período: con una sola no se sabe de cuántos días es.
        dias = (por_venir[1]['fecha'] - por_venir[0]['fecha']).days if len(por_venir) > 1 else None
        tasa = proxima['interes'] / resto * 365 / dias * 100 if proxima and proxima['interes'] and resto and dias and 5 <= dias <= 370 and all(c['capital'] for c in por_venir) else None
        lista.append(dict(banco=banco, empresa=empresa, linea=linea, cuotas=len(cuotas), capital=entero('capital'), interes=entero('interes'), total=sum((c['importe'] for c in cuotas), CERO),
                          vencido=sum((c['importe'] for c in cuotas if c['fecha'] < hoy), CERO), vencidas=sum(c['fecha'] < hoy for c in cuotas), proxima=proxima, termina=cuotas[-1]['fecha'], tasa=tasa))
    return sorted(lista, key=lambda p: -p['total'])


def en_rojo(cliente, hoy):
    """Las cuentas que hoy están usando descubierto."""
    return [dict(nombre=c['nombre'], usa=-c['importe'], limite=c['limite'], fecha=c['fecha']) for g in cajas(cliente, hoy) if g['moneda'] == 'ARS' for c in g['cuentas'] if c['importe'] < 0 and not c['caja']]


def de_que(f):
    texto = normalizar(f"{f['contra']} {f['detalle']}")
    return next((nombre for nombre, patron in COSTOS if re.search(patron, texto)), None)


def costo(cliente, hoy):
    """Lo que cobraron los bancos en los últimos meses terminados: {concepto: [un importe por mes]} y los meses. Las cuotas de préstamos van aparte."""
    termina = hoy.replace(day=1)
    meses = [termina]
    for _ in range(MESES_COSTO):
        meses.append((meses[-1] - timedelta(days=1)).replace(day=1))
    meses = meses[1:][::-1]
    filas = [f for f in reunir(cliente, meses[0], termina) if f['moneda'] == 'ARS']
    meses = [mes for mes in meses if any(f['dia'].replace(day=1) == mes for f in filas)]
    sumas = defaultdict(lambda: defaultdict(Decimal))
    for f in filas:
        if not normalizar(f['contra']).startswith('PRESTAMO') and (que := de_que(f)):
            sumas[que][f['dia'].replace(day=1)] -= f['importe']
    return [(nombre, [sumas[nombre][mes] for mes in meses]) for nombre, _ in COSTOS if any(sumas[nombre].values())], meses


def dolares(cliente, hoy, grupos):
    """Los que hay en las cuentas, menos lo que ya se pagó y el saldo todavía no muestra."""
    hay = next((g['total'] for g in grupos if g['moneda'] == 'USD' and g['total'] is not None), None)
    return None if hay is None else hay + sum((e['importe'] for e in falta_en_el_saldo(cliente, hoy, 'USD')), CERO)


def en_dolares(cliente, hoy):
    """Lo que hay que pagar en dólares, por fecha, contra los que hay. None si no hay nada. Sin un saldo informado no se dice cuánto falta."""
    from .gestion import por_pagar
    filas = [f for f in por_pagar(cliente, hoy) if f['moneda'] == 'USD' and f['importe'] > 0 and not f.get('aparte')]
    if not filas:
        return None
    hay = dolares(cliente, hoy, cajas(cliente, hoy))
    filas.sort(key=lambda f: f['cuando'] or date.max)
    total = CERO
    for f in filas:
        total += f['importe']
        f['queda'] = None if hay is None else hay - total
    return dict(hay=hay, total=total, faltan=None if hay is None else max(total - hay, CERO), filas=filas)


def contado_o_cheque(importe, descuento, dias, tasa, cae):
    """Pagar hoy con descuento, o el total con cheque. El cheque conviene si la plata, al costo que tiene, vale más que el descuento."""
    contado = importe * (100 - descuento) / 100
    por_periodo = tasa / 100 * dias / 365
    valor_cheque = importe / (1 + por_periodo)
    equivale = descuento / (100 - descuento) * 365 / dias * 100
    return dict(contado=contado, cheque=importe, valor_cheque=valor_cheque, equivale=equivale, conviene='contado' if contado < valor_cheque else 'cheque', ahorra=abs(contado - valor_cheque), cae=cae)
