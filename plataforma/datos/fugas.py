"""«Para revisar»: pagos que parecen repetidos, lo que siempre costaba lo mismo y saltó, y cobros nuevos del banco.

Son pistas, no acusaciones: una persona mira cada una y, si está bien, no vuelve a aparecer.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from statistics import median

from . import models as m
from .asientos import DEUDORES, DIFERENCIA, PASES, reunir
from .bancos import normalizar
from .clasificar import clave
from .gestion import por_pagar
from .tablas import mostrar

QUE = 'fuga'
DIAS = 120          # Cuánto se mira para atrás.
RECIENTE = 45       # De qué se avisa: lo más viejo ya no tiene arreglo.
JUNTOS = 5          # Días entre dos pagos iguales para sospechar.
HABITUAL = 4        # El mismo importe tantas veces ya es una costumbre, no un error.
MINIMO = Decimal(10000)
PAREJO, SALTO = Decimal('1.3'), Decimal('1.3')
DEL_BANCO = {normalizar(x) for x in ('Gastos bancarios', 'Costo de adelantar cobros')}
SIN_MIRAR = {normalizar(x) for x in (PASES, DEUDORES, DIFERENCIA, 'Impuesto al cheque', 'Percepciones', 'Ingresos brutos', 'Dinero retenido en Mercado Pago', 'Retiros de Mercado Pago')}


def codigo(*partes):
    return sha256('|'.join(map(str, partes)).encode()).hexdigest()[:24]


def limpiar(detalle):
    return ' '.join((detalle or 'Sin detalle').split())[:90]


def repetidos(filas, hoy):
    salidas, vuelven = defaultdict(list), defaultdict(list)
    for f in filas:
        k = clave(f['detalle'], f['dia'], f['cuenta'], f['importe'], f['moneda']), abs(f['importe'])
        (vuelven if f['importe'] > 0 else salidas)[k].append(f)
    for k, suyas in salidas.items():
        if k[1] < MINIMO or not 2 <= len(suyas) < HABITUAL or normalizar(suyas[0]['contra']) in DEL_BANCO:
            continue
        for a, b in zip(suyas, suyas[1:]):
            # Si uno volvió, ya se corrigió.
            if (b['dia'] - a['dia']).days <= JUNTOS and (hoy - b['dia']).days <= RECIENTE and not any(0 <= (v['dia'] - a['dia']).days <= 30 for v in vuelven[k]):
                yield dict(tipo='repetido', clave=codigo('repetido', k[0], k[1], a['dia'], b['dia']), quien=limpiar(b['detalle']), importe=k[1], fecha=b['dia'],
                           detalle=f"Dos salidas iguales: {a['dia']:%d/%m} de {a['cuenta']} y {b['dia']:%d/%m} de {b['cuenta']}")


def aumentos(filas, hoy):
    """Lo que venía parejo todos los meses y saltó. Lo que varía siempre no dice nada."""
    por_mes, textos = defaultdict(lambda: defaultdict(Decimal)), {}
    for f in filas:
        if f['importe'] < 0:
            k = clave(f['detalle'], f['dia'], f['cuenta'], f['importe'], f['moneda'])
            por_mes[k][f['dia'].replace(day=1)] -= f['importe']
            textos[k] = f
    for k, meses in por_mes.items():
        orden = sorted(meses)
        if len(orden) < 4 or (hoy - textos[k]['dia']).days > RECIENTE:
            continue
        *antes, ultimo = [meses[x] for x in orden[-4:]]
        normal = Decimal(median(antes))
        if max(antes) <= min(antes) * PAREJO and ultimo >= normal * SALTO and ultimo - normal >= MINIMO:
            yield dict(tipo='aumento', clave=codigo('aumento', k, orden[-1]), quien=limpiar(textos[k]['detalle']), importe=ultimo - normal, fecha=textos[k]['dia'],
                       detalle=f"Pasó de {mostrar(normal, 'n', 'ARS')} a {mostrar(ultimo, 'n', 'ARS')} por mes, {round((ultimo / normal - 1) * 100)} % más")


def del_banco_nuevos(filas, hoy):
    suyas = [f for f in filas if normalizar(f['contra']) in DEL_BANCO and f['importe'] < 0]
    if not suyas or (hoy - min(f['dia'] for f in filas)).days < DIAS - 30:
        return  # Con poca historia, todo parece nuevo.
    primera, suma = {}, defaultdict(Decimal)
    for f in suyas:
        k = clave(f['detalle'], f['dia'], f['cuenta'], f['importe'], f['moneda']), f['cuenta']
        primera.setdefault(k, f)
        suma[k] -= f['importe']
    for k, f in primera.items():
        # Solo si esa cuenta ya cobraba otras cosas de antes: una cuenta recién conectada trae todo nuevo.
        if (hoy - f['dia']).days <= RECIENTE and suma[k] >= MINIMO / 10 and any(g['cuenta'] == f['cuenta'] and (f['dia'] - g['dia']).days > 40 for g in suyas):
            yield dict(tipo='banco', clave=codigo('banco', *k), quien=limpiar(f['detalle']), importe=suma[k], fecha=f['dia'], detalle=f"{f['cuenta']} empezó a cobrarlo el {f['dia']:%d/%m}")


def facturas_dobles(cliente, hoy):
    """Dos pendientes iguales: mismo proveedor, número, importe y vencimiento."""
    grupos = defaultdict(list)
    for f in por_pagar(cliente, hoy):
        if f['clase'] in ('Proveedores', 'Cargado a mano') and f['fecha'] and not f.get('aparte'):
            grupos[clave(f['quien'], f['fecha'], '', f['figura'], f['moneda']), ' '.join(f['concepto'].split()).casefold(), f['figura'], f['moneda'], f['fecha']].append(f)
    for k, suyas in grupos.items():
        if len(suyas) > 1:
            f = suyas[0]
            yield dict(tipo='factura', clave=codigo('factura', *sorted(x['clave'] for x in suyas)), quien=f['quien'], importe=f['importe'], moneda=f['moneda'], fecha=f['fecha'], detalle=f"{f['concepto'].capitalize()}: está {len(suyas)} veces en «Por pagar»")


TITULOS = (('factura', 'Facturas que pueden estar dos veces'), ('repetido', 'Pagos que pueden estar repetidos'), ('aumento', 'Subió más de lo normal'), ('banco', 'Cobros nuevos del banco'))


def buscar(cliente, hoy):
    """Todo lo que falta mirar, de mayor a menor."""
    filas = sorted((f for f in reunir(cliente, hoy - timedelta(days=DIAS), hoy + timedelta(days=1)) if f['moneda'] == 'ARS' and normalizar(f['contra']) not in SIN_MIRAR), key=lambda f: f['dia'])
    vistos = set(m.Revisado.objects.filter(cliente=cliente, que=QUE).values_list('clave', flat=True))
    return sorted((x for x in (*facturas_dobles(cliente, hoy), *repetidos(filas, hoy), *aumentos(filas, hoy), *del_banco_nuevos(filas, hoy)) if x['clave'] not in vistos), key=lambda x: -x['importe'])
