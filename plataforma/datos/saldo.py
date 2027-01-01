"""Del saldo de una cuenta a los movimientos que lo explican: con cuánto empezó, qué entró, qué salió y si da."""
from datetime import timedelta
from decimal import Decimal

from .asientos import reunir
from .bancos import normalizar
from .inicio import cajas, marca_de

CERO = Decimal(0)
DIAS = (7, 30, 90)


def la_cuenta(cliente, hoy, moneda, clave):
    return next((c for g in cajas(cliente, hoy) if g['moneda'] == moneda for c in g['cuentas'] if marca_de(c['nombre']) == clave), None)


def explicar(cliente, cuenta, moneda, dias):
    """Las cajas que se muestran juntas se explican juntas: un pase entre ellas entra y sale. Cada una se mide entre dos saldos informados, no contra un día sin dato."""
    filas, empezo, termino, desde_cual = [], CERO, CERO, []
    for nombre, ids, saldos in cuenta['detras']:
        ultimo = max(saldos)
        antes = [d for d in saldos if d <= ultimo - timedelta(days=dias)]
        desde = max(antes) if antes else min(saldos)
        nombres = {normalizar(nombre), *(normalizar(i) for i in ids), *(normalizar(i.partition(' ')[2]) for i in ids)} | ({'CAJA EN EFECTIVO'} if nombre == 'Efectivo' else set())
        empezo, termino = empezo + saldos[desde], termino + saldos[ultimo]
        desde_cual.append((desde, ultimo))
        filas += [f for f in reunir(cliente, desde + timedelta(days=1), ultimo + timedelta(days=1)) if f['moneda'] == moneda and normalizar(f['cuenta']) in nombres]
    entro, salio = sum((f['importe'] for f in filas if f['importe'] > 0), CERO), sum((f['importe'] for f in filas if f['importe'] < 0), CERO)
    return dict(desde=sorted({d for d, _ in desde_cual}), hasta=sorted({h for _, h in desde_cual}), empezo=empezo, entro=entro, salio=salio, termino=termino, sin_explicar=termino - empezo - entro - salio,
                filas=sorted(filas, key=lambda f: f['dia'], reverse=True))
