"""Lo que una bajada ya leyó y le sirve a la próxima. Un servidor no conserva archivos: vive en la base.

De las ventas se guardan solo los campos que usan las cuentas. El nombre, la dirección y el teléfono del comprador no entran.
"""
import gzip
import hashlib
import json
import os
import re
import time

from django.db import transaction

from .conectores import recorte
from .models import Guardado

NOMBRE = re.compile(r'[A-Za-z0-9][\w-]*(\.[a-z]+)*\.(json|csv|xlsx)')
REPORTE = re.compile(r'(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.(csv|xlsx|config\.json|pedido\.json)')
MARCA = 'ultima.json'
HECHOS = 'hechos.json'  # Qué se repasó en una pasada que se cortó, y cuándo.
CUENTA = 'cuenta.json'  # De qué cuenta es todo lo guardado.
PROPIOS = (MARCA, HECHOS, CUENTA)
VALE_LO_HECHO = 6 * 60 * 60
MOLDE_PAGO = {
    'id': 1, 'status': 1, 'description': 1, 'transaction_amount': 1, 'transaction_amount_refunded': 1,
    'transaction_details': {'net_received_amount': 1},
    'charges_details': {'type': 1, 'name': 1, 'accounts': {'from': 1}, 'amounts': {'original': 1}},
}
MOLDES = {
    'orden': {
        'id': 1, 'pack_id': 1, 'status': 1, 'date_closed': 1, 'date_last_updated': 1, 'shipping': {'id': 1}, 'payments': {'id': 1},
        'order_items': {'quantity': 1, 'unit_price': 1, 'item': {
            'id': 1, 'title': 1, 'seller_sku': 1, 'variation_attributes': {'name': 1, 'value_name': 1}}},
    },
    'pago': MOLDE_PAGO,
    'envio': {'status': 1, 'substatus': 1, 'logistic_type': 1, 'receiver_address': {'state': {'name': 1}},
              'status_history': {'date_delivered': 1}},
    'costos': {'gross_amount': 1, 'receiver': {'cost': 1}, 'senders': {'cost': 1, 'save': 1}},
    'envio_pagos': {'results': MOLDE_PAGO},
}


def recortar(dato, molde):
    """Deja solo lo que nombra el molde. Un campo que falta sigue faltando y uno vacío sigue vacío."""
    if molde == 1 or dato is None:
        return dato
    if isinstance(dato, list):
        return [recortar(d, molde) for d in dato]
    if not isinstance(dato, dict):
        # Vino algo distinto de lo esperado: no se guarda a ciegas.
        raise ValueError('Formato inesperado al guardar lo bajado.')
    return {campo: recortar(dato[campo], resto) for campo, resto in molde.items() if campo in dato}


def limpiar(fuente, nombre, contenido):
    if nombre in PROPIOS:
        return contenido
    if fuente in ('mercadopago', 'mercadopago_saldo') and nombre.endswith(('.csv', '.xlsx')):
        return recorte.reporte(contenido, recorte.LIQUIDACIONES if fuente == 'mercadopago' else recorte.LIBERACIONES, nombre.endswith('.xlsx'))
    if fuente in ('mercadopago', 'mercadopago_saldo') and nombre.endswith('.config.json'):
        # La configuración también trae a qué mails se manda cada reporte.
        return json.dumps(recortar(json.loads(contenido), {'separator': 1, 'display_timezone': 1})).encode()
    if fuente != 'mercadolibre':
        return contenido
    # Un tipo de archivo nuevo tiene que decidir acá qué guarda.
    molde = MOLDES[nombre.split('-')[0]]
    return json.dumps(recortar(json.loads(contenido), molde), ensure_ascii=False).encode('utf-8')


def vigentes(nombres):
    """Mercado Pago deja un reporte por día para el mes en curso; el más largo contiene a los otros."""
    maximo = {}
    for nombre in nombres:
        partes = REPORTE.fullmatch(nombre)
        if partes and partes[3] in ('csv', 'xlsx'):
            maximo[partes[1]] = max(maximo.get(partes[1], ''), partes[2])
    return {n for n in nombres if not (p := REPORTE.fullmatch(n)) or p[2] >= maximo.get(p[1], '')}


def huella(contenido):
    return hashlib.sha256(contenido).hexdigest()


def sacar(cliente, fuente, carpeta):
    """Escribe lo guardado en la carpeta de trabajo y devuelve sus huellas."""
    huellas = {}
    for nombre, sha, contenido in Guardado.objects.filter(cliente=cliente, fuente=fuente).exclude(
            nombre__in=PROPIOS).values_list('nombre', 'sha256', 'contenido').iterator():
        (carpeta / nombre).write_bytes(gzip.decompress(contenido))
        os.utime(carpeta / nombre, (0, 0))  # Si después tiene otra hora, lo escribió esta bajada.
        huellas[nombre] = sha
    return huellas


@transaction.atomic
def guardar(cliente, fuente, archivos, huellas=None):
    """Guarda lo nuevo o cambiado. Devuelve cuántos archivos no estaban antes."""
    if huellas is None:
        huellas = dict(Guardado.objects.filter(cliente=cliente, fuente=fuente).values_list('nombre', 'sha256'))
    lote = []
    for nombre, contenido in archivos:
        if not NOMBRE.fullmatch(nombre):
            raise ValueError('Nombre inesperado al guardar lo bajado.')
        contenido = limpiar(fuente, nombre, contenido)
        sha = huella(contenido)
        if huellas.get(nombre) != sha:
            lote.append(Guardado(cliente=cliente, fuente=fuente, nombre=nombre, sha256=sha,
                                 contenido=gzip.compress(contenido, mtime=0)))
    Guardado.objects.bulk_create(lote, batch_size=500, update_conflicts=True, unique_fields=['cliente', 'fuente', 'nombre'],
                                 update_fields=['sha256', 'contenido', 'actualizado'])
    nombres = set(huellas) | {g.nombre for g in lote}
    if fuente.startswith('mercadopago'):
        Guardado.objects.filter(cliente=cliente, fuente=fuente, nombre__in=nombres - vigentes(nombres)).delete()
    return sum(g.nombre not in huellas for g in lote)


@transaction.atomic
def recoger(cliente, fuente, carpeta, huellas, hechos=None):
    """Guarda lo que dejó la bajada y devuelve cuánto avanzó. Con 'hechos', también anota qué repasó, aunque no haya cambiado."""
    # Los nombres sin terminación son archivos que quedaron a medio escribir.
    rutas = [r for r in sorted(carpeta.iterdir()) if NOMBRE.fullmatch(r.name)]
    nuevos = guardar(cliente, fuente, ((r.name, r.read_bytes()) for r in rutas), huellas)
    if hechos is None:
        return nuevos
    ahora = {r.name: r.stat().st_mtime for r in rutas if r.stat().st_mtime and not r.name.startswith('orden-') and r.name not in hechos}
    if ahora:
        guardar_propio(cliente, fuente, HECHOS, {**hechos, **ahora})
    return max(nuevos, len(ahora))


def leer_propio(cliente, fuente, nombre):
    dato = Guardado.objects.filter(cliente=cliente, fuente=fuente, nombre=nombre).first()
    return json.loads(gzip.decompress(dato.contenido)) if dato else {}


def guardar_propio(cliente, fuente, nombre, dato):
    guardar(cliente, fuente, [(nombre, json.dumps(dato).encode())])


def leer_hechos(cliente, fuente):
    """Lo repasado hace poco. Lo más viejo se vuelve a preguntar: un pago pudo cambiar."""
    return {n: cuando for n, cuando in leer_propio(cliente, fuente, HECHOS).items() if 0 <= time.time() - cuando < VALE_LO_HECHO}


@transaction.atomic
def atar(cliente, fuente, cuentas):
    """Lo guardado, acá y en la historia, es de una cuenta. Con otra devuelve False y no toca nada: seguir mezclaría dos empresas."""
    antes = leer_propio(cliente, fuente, CUENTA)
    if any(antes.get(permiso, numero) != numero for permiso, numero in cuentas.items()):
        return False
    if {**antes, **cuentas} != antes:
        guardar_propio(cliente, fuente, CUENTA, {**antes, **cuentas})
    return True


def leer_marca(cliente, fuente):
    return leer_propio(cliente, fuente, MARCA)


def guardar_marca(cliente, fuente, marca):
    guardar_propio(cliente, fuente, MARCA, marca)
    Guardado.objects.filter(cliente=cliente, fuente=fuente, nombre=HECHOS).delete()  # La pasada terminó.
