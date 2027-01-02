"""Las compras de mercadería cargadas en la plataforma: qué viene, cuándo llega y qué falta pagar.

Lo que falta pagar se guarda como cualquier comprobante, así aparece solo en «Por pagar», en «Cash flow» y en Inicio. Los productos se suman a «Stock».
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
import hashlib

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import models as m
from .cargas import normalizar
from .gestion import MEGAS, Gestion, adjuntos, leer_dia, leer_importe, limpiar_nombre
from .lectura import NoSeLeyo, leer_aparte

ORIGEN = 'Compra'
CENTAVO = Decimal('0.01')
RENGLONES = 200
PARTES = ('Anticipo', 'Saldo')
# De dónde salen las fechas propuestas. Son solo para arrancar: se ven y se cambian antes de cargar.
HASTA_ANTICIPO, DEMORA_HABIL, ANTES_DE_SALIR, VIAJE = 3, 45, 5, 60
EXCEL = 'application/octet-stream'  # Se baja: el navegador no lo abre.
FIRMAS = ((b'%PDF-', '.pdf', 'application/pdf'), (b'\xff\xd8\xff', '.jpg', 'image/jpeg'), (b'\x89PNG\r\n\x1a\n', '.png', 'image/png'),
          (b'PK\x03\x04', '.xlsx', EXCEL), (b'\xd0\xcf\x11\xe0', '.xls', EXCEL))


# --- Lo que ven las demás pantallas -----------------------------------------------------------

def vigentes(cliente):
    return m.Compra.objects.filter(cliente=cliente, borrado_en=None)


def de_la_planilla(cliente, solapa='Contenedores'):
    return {normalizar(n) for n in m.Carga.objects.filter(cliente=cliente, solapa=solapa).values_list('datos__contenedor', flat=True)}


def llegadas_en_la_planilla(cliente):
    """{contenedor: si ya llegó}, según la planilla."""
    from .inicio import YA_LLEGO
    return {normalizar(d.get('contenedor')): bool(d.get('llegada_real')) or str(d.get('estado') or '').strip().casefold() in YA_LLEGO
            for d in m.Carga.objects.filter(cliente=cliente, solapa='Contenedores').values_list('datos', flat=True)}


def renglones(cliente, solapa):
    """Con los mismos campos que trae la planilla. Las que ya están allá no se repiten."""
    suyas = list(vigentes(cliente).order_by('pk'))
    if not suyas:
        return []
    # Allá puede estar el contenedor y todavía no sus productos: se mira cada cosa por separado.
    estan = de_la_planilla(cliente, solapa)
    suyas = [c for c in suyas if normalizar(c.nombre) not in estan]
    if solapa == 'Contenedores':
        return [dict(contenedor=c.nombre, proveedor=c.proveedor, fecha_pedido=c.fecha.isoformat(), llegada_estimada=c.llega.isoformat(), llegada_real=c.llego and c.llego.isoformat(),
                     estado='recibido' if c.llego else 'comprado', fob_usd=str(c.total), compra=c.pk) for c in suyas]
    return [dict(contenedor=c.nombre, sku=p['sku'], unidades=p['unidades'], fob_unitario_usd=p['fob']) for c in suyas for p in c.productos]


def pagos_reemplazados(cliente):
    """Los comprobantes de compras cuyo pago ya está en la planilla: contarlos acá también los restaría dos veces.

    Cada pago de la planilla reemplaza a uno solo, el del mismo importe. El que falte allá se sigue contando acá."""
    suyas = [c for c in vigentes(cliente).only('nombre', 'pagos') if c.pagos]
    alla = defaultdict(list)
    for d in m.Carga.objects.filter(cliente=cliente, solapa='Contenedor_pagos').values_list('datos', flat=True) if suyas else ():
        if str(d.get('moneda') or '').strip().upper() == 'USD' and d.get('importe'):
            alla[normalizar(d.get('contenedor'))].append((Decimal(str(d['importe'])), normalizar(d.get('concepto')), str(d.get('fecha') or '')))
    if not alla:
        return set()
    suyos, listos = {c.pk: c for c in m.Comprobante.objects.filter(cliente=cliente, pk__in=[pk for c in suyas for pk in c.pagos])}, set()
    for c in suyas:
        for pago in list(alla[normalizar(c.nombre)]):
            importe, concepto, fecha = pago
            dice = [q for q in map(normalizar, PARTES) if q in concepto]  # Con anticipo y saldo iguales, el nombre dice cuál es.
            iguales = [p for pk in c.pagos if pk not in listos and (p := suyos.get(pk)) and abs(importe - p.importe) <= max(1, p.importe / 100)
                       and (len(dice) != 1 or normalizar(p.concepto).startswith(dice[0]))]
            cual = min(iguales, key=lambda p: abs((date.fromisoformat(fecha[:10]) - p.vence).days) if fecha else 0, default=None)
            if cual:
                listos.add(cual.pk)
                alla[normalizar(c.nombre)].remove(pago)  # Otra compra con el mismo nombre no lo puede usar de nuevo.
    return listos


# --- La proforma --------------------------------------------------------------------------------

def leer_archivo(archivo):
    from .recepcion import Rechazado, controlar_excel
    if archivo.size > MEGAS * 1024 * 1024:
        raise ValidationError(f'El archivo pesa más de {MEGAS} MB.')
    contenido = archivo.read()
    _, extension, tipo = next((f for f in FIRMAS if contenido.startswith(f[0])), (None,) * 3)
    if extension is None:
        raise ValidationError('El archivo tiene que ser Excel, PDF, JPG o PNG.')
    leido = {}
    if extension in ('.xls', '.xlsx'):
        try:
            controlar_excel(contenido)
            leido = leer_aparte('proforma.py', contenido, extension, {}, 20)
        except Rechazado:
            raise ValidationError('El Excel es demasiado grande.') from None
        except NoSeLeyo:
            pass
    return dict(nombre=limpiar_nombre(archivo.name, 'proforma'), tipo=tipo, contenido=contenido, sha256=hashlib.sha256(contenido).hexdigest(), leido=leido)


def sumar_habiles(dia, cuantos):
    while cuantos:
        dia += timedelta(days=1)
        cuantos -= dia.weekday() < 5
    return dia


def proponer(cliente, leido, hoy):
    """Con qué completar el formulario."""
    from .stock import catalogo, codigo
    nombres, oficial, _ = catalogo(cliente)
    skus = {codigo(d): d for d in m.Carga.objects.filter(cliente=cliente, solapa='Productos').values_list('datos__sku', flat=True)}
    filas = []
    for p in leido.get('productos', ()):
        entero = ' '.join(x for x in (p['modelo'], p['color']) if x)
        cual = next((o for texto in (entero, p['modelo']) if (o := oficial(texto)) in nombres), None)
        filas.append(dict(sku=skus.get(cual) or entero, unidades=p['unidades'], fob=p['fob'].replace('.', ',')))
    fecha = date.fromisoformat(leido['fecha']) if leido.get('fecha') else hoy
    demora = leido.get('demora') or DEMORA_HABIL
    anticipo = fecha + timedelta(days=HASTA_ANTICIPO)
    lista = sumar_habiles(anticipo, demora) if leido.get('habiles', True) else anticipo + timedelta(days=demora)
    en_formulario = lambda v: v and v.replace('.', ',') or ''
    return dict(proveedor=leido.get('proveedor', ''), nombre=f"{fecha:%Y-%m} {leido['productos'][0]['modelo']}"[:80] if filas else '', fecha=fecha.isoformat(), llega=(lista + timedelta(days=VIAJE)).isoformat(),
                anticipo=en_formulario(leido.get('anticipo')), dia_anticipo=anticipo.isoformat(), saldo=en_formulario(leido.get('saldo')), dia_saldo=(lista - timedelta(days=ANTES_DE_SALIR)).isoformat()), filas


# --- Lo que se puede hacer ------------------------------------------------------------------------

class Compras(Gestion):
    def adjuntar(self, archivo):
        datos = leer_archivo(archivo)  # Antes de trabar: puede tardar.
        with transaction.atomic():
            self._trabar()
            m.Adjunto.objects.filter(cliente=self.cliente, clave='', creado__lt=timezone.now() - timedelta(days=1)).delete()
            return self._guardar(m.Adjunto, origen=ORIGEN, clave='', **datos)

    def leer(self, datos, filas):
        """Lo escrito en el formulario, ya controlado: la compra y sus pagos."""
        uno = lambda c: ' '.join((datos.get(c) or '').split())
        nombre, proveedor, lejos = uno('nombre'), uno('proveedor'), timedelta(days=1100)
        if not nombre or not proveedor:
            raise ValidationError('Falta el nombre de la compra.' if proveedor else 'Falta el proveedor.')
        if len(nombre) > 80 or len(proveedor) > 100:
            raise ValidationError('El nombre es demasiado largo.')
        fecha = leer_dia(datos.get('fecha'), 'la fecha de la compra', self.hoy - lejos, self.hoy + timedelta(days=60), 'Revisá la fecha de la compra.')
        llega = leer_dia(datos.get('llega'), 'cuándo llega', fecha, self.hoy + lejos, 'Revisá cuándo llega.')
        if len(filas) > RENGLONES:
            raise ValidationError(f'Entran hasta {RENGLONES} productos por compra.')
        productos, total = [], Decimal(0)
        for f in filas:
            if not any(f.values()):
                continue
            sku = ' '.join(f['sku'].split())
            if not sku or len(sku) > 100:
                raise ValidationError('Falta el nombre de un producto.')
            unidades, fob = leer_importe(f['unidades'], f'cuántas unidades de {sku}'), leer_importe(f['fob'], f'el precio de {sku}')
            if unidades != int(unidades) or unidades > 10_000_000:
                raise ValidationError(f'Revisá las unidades de {sku}.')
            productos.append(dict(sku=sku, unidades=str(int(unidades)), fob=str(fob)))
            total += int(unidades) * fob
        if not productos:
            raise ValidationError('Falta cargar los productos.')
        total, partes = total.quantize(CENTAVO), []
        for que in PARTES:
            campo = que.lower()
            if uno(campo):
                partes.append(dict(que=que, importe=leer_importe(uno(campo), f'el {que.lower()}'), pagado=bool(datos.get(f'{campo}_pagado')),
                                   dia=leer_dia(datos.get(f'dia_{campo}'), f'cuándo se paga el {que.lower()}', fecha, self.hoy + lejos, f'Revisá cuándo se paga el {que.lower()}.')))
        if abs(sum(p['importe'] for p in partes) - total) > 1:
            raise ValidationError(f'El anticipo y el saldo tienen que sumar US$ {total:,.2f}.'.replace(',', '_').replace('.', ',', 1).replace('_', '.'))
        return dict(nombre=nombre, proveedor=proveedor, fecha=fecha, llega=llega, total=total, productos=productos), partes

    def parecida(self, leida, archivo):
        """Otra compra que puede ser la misma: mismo proveedor y total, o el mismo archivo."""
        cerca = lambda total: abs(Decimal(total or 0) - leida['total']) <= leida['total'] / 100
        mismo = lambda proveedor: normalizar(proveedor) == normalizar(leida['proveedor'])
        otra = next((c.nombre for c in vigentes(self.cliente) if mismo(c.proveedor) and cerca(c.total)), None)
        if otra is None:
            otra = next((d['contenedor'] for d in m.Carga.objects.filter(cliente=self.cliente, solapa='Contenedores').values_list('datos', flat=True) if mismo(d.get('proveedor')) and cerca(d.get('fob_usd'))), None)
        if otra is None and archivo:
            claves = adjuntos(self.cliente).filter(origen=ORIGEN, sha256=archivo.sha256).values_list('clave', flat=True)
            otra = vigentes(self.cliente).filter(pk__in=[int(c) for c in claves]).values_list('nombre', flat=True).first()
        return otra

    def ya_cargada(self, envio):
        return m.Compra.objects.filter(cliente=self.cliente, envio=envio).first()

    @transaction.atomic
    def cargar(self, leida, partes, envio, archivo=None):
        self._trabar()
        if hecha := self.ya_cargada(envio):
            return hecha
        if normalizar(leida['nombre']) in de_la_planilla(self.cliente) | {normalizar(c.nombre) for c in vigentes(self.cliente)}:
            raise ValidationError('Ya hay una compra con ese nombre.')
        T = m.Comprobante.Tipo
        pagos = [self._guardar(m.Comprobante, tipo=T.PAGAR, quien=leida['proveedor'], concepto=f"{p['que']} de {leida['nombre']}", importe=p['importe'], moneda='USD', fecha=leida['fecha'], vence=p['dia']).pk
                 for p in partes if not p['pagado']]
        compra = self._guardar(m.Compra, envio=envio, pagos=pagos, **leida)
        if archivo:
            self.asignar(archivo, ORIGEN, str(compra.pk))
        return compra

    def _vigente(self, pk):
        self._trabar()
        compra = vigentes(self.cliente).filter(pk=pk).first()
        if compra is None:
            raise ValidationError('Esa compra ya no está.')
        return compra

    def _de_aca(self, pk):
        compra = self._vigente(pk)
        if normalizar(compra.nombre) in de_la_planilla(self.cliente):
            raise ValidationError('Está en la planilla: se cambia ahí.')
        return compra

    @transaction.atomic
    def llego(self, pk, dia):
        """El día que entró al depósito. Vacío: todavía no llegó."""
        compra = self._de_aca(pk)
        compra.llego = leer_dia(dia, 'qué día llegó', compra.fecha, self.hoy, 'Revisá qué día llegó.') if dia is not None else None
        return self.acceso.guardar(compra)

    @transaction.atomic
    def pasar(self, pk, dia):
        compra = self._de_aca(pk)
        compra.llega = leer_dia(dia, 'cuándo llega', compra.fecha, self.hoy + timedelta(days=1100), 'Revisá cuándo llega.')
        return self.acceso.guardar(compra)

    @transaction.atomic
    def quitar(self, pk):
        """Se va con sus pagos. Si alguno ya se marcó, primero hay que deshacerlo: esa plata salió."""
        compra = self._vigente(pk)
        pagos = [c for c in m.Comprobante.objects.filter(cliente=self.cliente, pk__in=compra.pagos, borrado_en=None)]
        if any(self.propio(c.pk) is None for c in pagos):
            raise ValidationError('Tiene un pago marcado. Deshacelo primero.')
        for c in pagos:
            self._sacar(c)
        compra.borrado_en = timezone.now()
        for archivo in adjuntos(self.cliente).filter(origen=ORIGEN, clave=str(compra.pk)):
            self.soltar(archivo.pk)
        return self.acceso.guardar(compra)


def lo_que_falta(cliente, hoy):
    """Los pagos pendientes de cada compra: {número de compra: [renglones de «Por pagar»]}."""
    from .gestion import COMPROBANTE, por_pagar
    pendientes, de = {f['clave']: f for f in por_pagar(cliente, hoy) if f['origen'] == COMPROBANTE}, defaultdict(list)
    for c in vigentes(cliente).only('pagos'):
        de[c.pk] = [pendientes[str(pk)] for pk in c.pagos if str(pk) in pendientes]
    return de
