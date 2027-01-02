"""Mercado Libre, Mercado Pago y Tiendanube con un permiso prestado. Corre en el proceso aparte, sin base.

Reusa las ingestas tal como están. Lo único que cambia es de dónde sale el permiso: acá no hay llavero ni forma de renovarlo.
"""
import csv
import json
import re
import urllib.parse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from ingestas import (meli_oauth as oauth, meli_publicidad as publicidad, meli_ventas as ml,
                      mp_liquidaciones as liquidaciones, mp_saldo as saldo, tiendanube as tn)
import recorte

rechazados = set()


def prestar(permisos):
    entregados = set()

    def access_token(cliente, fuente):
        if fuente in entregados:
            # Las ingestas lo piden de nuevo solo si les contestaron que no sirve.
            rechazados.add(fuente)
            raise oauth.ErrorAutorizacion('no aceptaron el permiso; se renueva en el próximo intento')
        entregados.add(fuente)
        return permisos[fuente]['access_token']

    def sin_llavero(*args, **kwargs):
        raise RuntimeError('Este proceso no usa el llavero.')
    oauth.access_token = access_token
    oauth.estado = lambda cliente, fuente: {'user_id': permisos[fuente]['user_id']}
    oauth._llavero = oauth._aplicacion = sin_llavero
    tn._leer = lambda cliente: permisos['tiendanube']


def sin_datos_de_mas(modulo, columnas):
    """Cada reporte se recorta antes de escribirlo: las columnas que no usamos no llegan ni al disco."""
    escribir = modulo.atomico

    def atomico(ruta, contenido):
        if ruta.suffix in ('.csv', '.xlsx') and ruta.stem.count('_') == 1:
            contenido = recorte.reporte(contenido, columnas, ruta.suffix == '.xlsx')
        escribir(ruta, contenido)
    return atomico


def recurso(url):
    """El nombre con que se guarda cada consulta de una venta."""
    partes = urllib.parse.urlsplit(url)
    if partes.path == '/v1/payments/search':
        envio = dict(urllib.parse.parse_qsl(partes.query)).get('external_reference', '')
        return f'envio_pagos-{envio}.json'
    for patron, tipo in ((r'/v1/payments/(\d+)', 'pago'), (r'/shipments/(\d+)', 'envio'), (r'/shipments/(\d+)/costs', 'costos')):
        if encontrado := re.fullmatch(patron, partes.path):
            return f'{tipo}-{encontrado[1]}.json'
    return ''


def seguir(sesion, memoria, hechos):
    """Una pasada larga que se cortó sigue donde estaba: lo que repasó hace un rato no se vuelve a preguntar."""
    preguntar, hechos = sesion.pedir, set(hechos)

    def pedir(fuente, url, *resto, **opciones):
        nombre = recurso(url)
        if nombre in hechos and (memoria / nombre).exists():
            return json.loads((memoria / nombre).read_text())
        return preguntar(fuente, url, *resto, **opciones)
    sesion.pedir = pedir


def saldos_corregidos(memoria, anteriores):
    """Días en que el reporte de hoy dice otro saldo que el que ya teníamos. Se conserva el guardado, pero hay que saberlo."""
    largos = {}
    for ruta in sorted(memoria.glob('*_*.csv')):
        inicio, fin = ruta.stem.split('_')
        largos[inicio] = (fin, ruta)
    nuevos = {}
    for inicio, (fin, ruta) in largos.items():
        config = ruta.with_suffix('.config.json')
        for f in saldo.leer_reporte(ruta.read_bytes(), json.loads(config.read_text()) if config.exists() else {'separator': ';'},
                                    date.fromisoformat(inicio), date.fromisoformat(fin)):
            nuevos[f['fecha']] = f['disponible']
    return [f['fecha'] for f in anteriores
            if f['disponible'] and f['fecha'] in nuevos and Decimal(f['disponible']) != Decimal(nuevos[f['fecha']])]


def leer(ruta):
    if not ruta.exists():
        return []
    with ruta.open(encoding='utf-8-sig', newline='') as archivo:
        return list(csv.DictReader(archivo))


def bajar_saldo(sesion, memoria, trabajo, desde, hasta):
    anteriores = leer(trabajo / 'mp_saldo.csv')
    # Los movimientos se arman con los reportes de todos los meses. Si falta alguno (primera vez, o memoria perdida),
    # se piden todos; los días que ya estaban guardados no se pisan.
    completos = {inicio.isoformat() for inicio, _ in ml.meses(desde, hasta)} <= {r.stem.split('_')[0] for r in memoria.glob('*.csv')}
    filas, motivo = saldo.bajar(sesion, memoria, trabajo / ('mp_saldo.csv' if completos else 'nada.csv'), desde, hasta)
    if motivo:
        raise ml.ErrorDatos(motivo)
    guardados = {f['fecha'] for f in anteriores}
    filas = sorted(anteriores + [f for f in filas if f['fecha'] not in guardados], key=lambda f: f['fecha'])
    saldo.armar_liberaciones(memoria, trabajo / 'liberaciones.csv')
    return filas, (trabajo / 'liberaciones.csv').read_bytes(), saldos_corregidos(memoria, anteriores)


def dia_de(texto):
    """El día de acá: lo vendido a las 22 puede venir con la fecha del día siguiente."""
    momento = datetime.fromisoformat(texto)
    return str((momento.astimezone(timezone(timedelta(hours=-3))) if momento.tzinfo else momento).date())


def preparar_ecommerce(fuente, trabajo, desde, hasta, pedido, permisos, csv_bytes):
    prestar(permisos)
    memoria = trabajo / 'memoria'
    memoria.mkdir(exist_ok=True)
    marca = pedido.get('marca') or {}
    # Si se amplía el período, volver a buscar lo que antes no se había pedido.
    ultima = marca.get('corrida') if marca.get('desde', '9999') <= desde.isoformat() else None
    extra, avance = {}, dict(corrida=pedido['ahora'], desde=desde.isoformat())
    if fuente == 'tiendanube':
        sesion = tn.Sesion('plataforma')
        if marca.get('store_id') != sesion.permiso['store_id']:
            ultima = None
        filas, extra['raras'] = tn.bajar(sesion, memoria, desde, hasta, ultima)
        avance['store_id'] = sesion.permiso['store_id']
        columnas, campo = tn.COLUMNAS, 'fecha'
    else:
        sesion = ml.Sesion('plataforma')
        if fuente == 'mercadolibre':
            seguir(sesion, memoria, pedido.get('hechos', ()))
            filas, extra['descuadradas'] = ml.bajar(sesion, memoria, desde, hasta, ultima, rapida=pedido['rapida'])
            columnas, campo = ml.COLUMNAS, 'fecha_venta'
        elif fuente == 'mercadolibre_publicidad':
            filas = publicidad.bajar(sesion, memoria, desde, hasta)
            columnas, campo = publicidad.COLUMNAS, 'fecha'
        elif fuente == 'mercadopago':
            liquidaciones.atomico = sin_datos_de_mas(liquidaciones, recorte.LIQUIDACIONES)
            filas, motivo = liquidaciones.bajar(sesion, memoria, desde, hasta, leer(trabajo / 'ventas.csv'))
            if motivo:
                raise ml.ErrorDatos(motivo)
            columnas, campo = liquidaciones.COLUMNAS, 'fecha_liquidacion'
        else:
            saldo.atomico = sin_datos_de_mas(saldo, recorte.LIBERACIONES)
            filas, liberaciones, extra['saldos_corregidos'] = bajar_saldo(sesion, memoria, trabajo, desde, hasta)
            columnas, campo = saldo.COLUMNAS, 'fecha'
    nombre = {'tiendanube': 'tn_ordenes.csv', 'mercadolibre': 'ml_ventas.csv', 'mercadolibre_publicidad': 'ml_publicidad.csv',
              'mercadopago': 'mp_movimientos.csv', 'mercadopago_saldo': 'mp_saldo.csv'}[fuente]
    archivos = {nombre: csv_bytes(columnas, filas)}
    if fuente == 'mercadopago_saldo':
        archivos['mp_liberaciones.csv'] = liberaciones
    fechas = [dia_de(f[campo]) for f in filas if f[campo]]
    return archivos, dict(ok=True, filas=len(filas), desde=min(fechas, default=''), hasta=max(fechas, default=''),
                          motivo='', marca=avance, **extra)
