"""«A quién reclamar»: lo vencido de cada cliente, cuándo se le reclamó, qué prometió y cuánto suele tardar en pagar.

La plataforma no manda nada: arma el mensaje y lo manda una persona. Los clientes se reconocen por el nombre, igual que en «Por cobrar».
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from statistics import median
from urllib.parse import quote
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from . import bcra, memoria
from . import models as m
from .compromisos import nombre_simple
from .cuentas import COBRAR
from .gestion import COBRO, Gestion, leer_dia, por_cobrar
from .tablas import mostrar

CERO = Decimal(0)
ESPERA = 7            # Recién reclamado: se vuelve a insistir una semana después.
PAGOS_PARA_SABER = 3  # Con menos facturas pagadas no se dice cuánto tarda.
HISTORIA = 'cobranza', 'pagadas.json'  # Lo que ya se sabía en otra plataforma (ver `cargado.py`).
SIN_HISTORIA = 15     # Si está anotado que paga tarde y no hay historia, cuánto se corre.


def codigo(clave):
    """Para la dirección de la página: el nombre del cliente no queda en el historial del navegador."""
    return sha256(clave.encode()).hexdigest()[:16]


def pagadas(cliente):
    """{quién: [cuántos días después del vencimiento pagó cada una]}. Una factura que dejó de estar pendiente en Tango se pagó cerca de ese día."""
    antes = memoria.leer_propio(cliente, *HISTORIA)
    dias = defaultdict(list, antes.get('dias', {}))
    # Lo que trajo la otra plataforma llega hasta un momento: de ahí en adelante se cuenta lo de acá, así nada vale dos veces.
    bajas = m.Carga.todos.filter(cliente=cliente, solapa=COBRAR).exclude(baja_en=None)
    marcas = m.Marca.objects.filter(cliente=cliente, tipo=m.Marca.Tipo.PAGO, origen=COBRO, repetida=False, deshecha_en=None).exclude(vencia=None)
    if antes:
        bajas, marcas = bajas.filter(baja_en__gt=antes['hasta']), marcas.filter(creado__gt=antes['hasta'])
    for d, baja in bajas.values_list('datos', 'baja_en'):
        dias[nombre_simple(d['cliente'])].append((timezone.localdate(baja) - date.fromisoformat(d['vencimiento'])).days)
    # Una factura cobrada en partes es una sola, y cuenta cuando se termina de cobrar. Un cheque no dice cuánto tarda.
    cheques = {str(pk) for pk in m.Comprobante.objects.filter(cliente=cliente, tipo=m.Comprobante.Tipo.CHEQUE).values_list('pk', flat=True)}
    for clave, quien, dia, vencia, importe, quedaba in marcas.values_list('clave', 'quien', 'dia', 'vencia', 'importe', 'quedaba'):
        if clave not in cheques and importe >= quedaba:
            dias[nombre_simple(quien)].append((dia - vencia).days)
    return dias


def demoras(cliente):
    """Cuánto tarda en pagar cada uno: el caso del medio de lo que ya pagó."""
    return {quien: round(median(suyos)) for quien, suyos in pagadas(cliente).items() if len(suyos) >= PAGOS_PARA_SABER}


def promesas(cliente, hoy):
    """Lo último que prometió cada uno, si todavía no llegó el día."""
    ultima = {}
    for clave, promesa in m.Reclamo.objects.filter(cliente=cliente, borrado_en=None).order_by('dia', 'pk').values_list('clave', 'promesa'):
        ultima[clave] = promesa
    return {clave: dia for clave, dia in ultima.items() if dia and dia >= hoy}


def para_la_caja(cliente, hoy):
    """Lo que Cash flow necesita de cada cliente: (cómo paga, cuánto tarda, cuándo prometió pagar lo vencido)."""
    paga = {c.clave: c.paga for c in m.Contacto.objects.filter(cliente=cliente).exclude(paga='')}
    return paga, demoras(cliente), promesas(cliente, hoy)


def deudores(cliente, hoy):
    """Los clientes con algo vencido, del que más debe al que menos."""
    grupos = defaultdict(list)
    for f in por_cobrar(cliente, hoy):
        if f['clase'] in ('Facturas', 'Cargado a mano') and not f['cheque'] and not f['aparte'] and f['fecha']:
            grupos[nombre_simple(f['quien'])].append(f)
    contactos = {c.clave: c for c in m.Contacto.objects.filter(cliente=cliente)}
    reclamos, tarda, lista = defaultdict(list), demoras(cliente), []
    for r in m.Reclamo.objects.filter(cliente=cliente, borrado_en=None).select_related('creado_por').order_by('-dia', '-pk'):
        reclamos[r.clave].append(r)
    for clave, filas in grupos.items():
        vencidas = [f for f in filas if f['fecha'] < hoy]
        if not vencidas:
            continue
        suma = lambda cuales, moneda: sum((f['importe'] for f in cuales if f['moneda'] == moneda), CERO)
        ultimo = next(iter(reclamos[clave]), None)
        promesa = ultimo.promesa if ultimo else None
        dias = max((hoy - f['fecha']).days for f in vencidas)
        estado = 'prometio' if promesa and promesa >= hoy else 'fallo' if promesa else 'esperar' if ultimo and (hoy - ultimo.dia).days < ESPERA else 'reclamar'
        lista.append(dict(clave=clave, codigo=codigo(clave), quien=vencidas[-1]['quien'], filas=filas, vencidas=sorted(vencidas, key=lambda f: f['fecha']), debe=suma(vencidas, 'ARS'), dolares=suma(vencidas, 'USD'),
                          por_vencer=suma([f for f in filas if f['fecha'] >= hoy], 'ARS'), dolares_por_vencer=suma([f for f in filas if f['fecha'] >= hoy], 'USD'), dias=dias, ultimo=ultimo, promesa=promesa, estado=estado, reclamos=reclamos[clave], contacto=contactos.get(clave), demora=tarda.get(clave)))
    return sorted(lista, key=lambda d: (-d['debe'], -d['dolares'], d['quien']))


def mensaje(d, empresa):
    """Corto y sin amenazas. Lo corrige y lo manda una persona."""
    partes = [mostrar(v, 'n', moneda) for v, moneda in ((d['debe'], 'ARS'), (d['dolares'], 'USD')) if v]
    n = len(d['vencidas'])
    facturas = '\n'.join(f"- {f['concepto'].capitalize()}, venció el {f['fecha']:%d/%m/%Y}: {mostrar(f['importe'], 'n', f['moneda'])}" for f in d['vencidas'][:10])
    mas = f'\n- Y {n - 10} más' if n > 10 else ''
    return (f"Hola, ¿cómo estás? Te escribo de {empresa}. Nos figura{'n' * (n > 1)} {n} factura{'s' * (n > 1)} vencida{'s' * (n > 1)} por {' y '.join(partes)}:\n{facturas}{mas}\n"
            f"¿Me confirmás qué día la{'s' * (n > 1)} podés pagar? Si ya lo hiciste, pasame el comprobante y lo anoto. ¡Gracias!")


def direccion_de_whatsapp(telefono, texto):
    return f'https://wa.me/{telefono}?text={quote(texto)}' if telefono else ''


def leer_telefono(texto):
    numero = re.sub(r'\D', '', texto or '').removeprefix('00')
    if not numero:
        return ''
    if not (texto or '').strip().startswith(('+', '00')) and not numero.startswith('54'):
        numero = '549' + numero.removeprefix('0')  # Un celular de acá escrito como se usa: 3794 123456.
    if not 11 <= len(numero) <= 15:
        raise ValidationError('Revisá el teléfono. Escribilo con la característica, sin el 15: 3794 123456')
    return numero


def leer_cuit(texto):
    numero = re.sub(r'\D', '', texto or '')
    if not numero:
        return ''
    if len(numero) != 11 or (11 - sum(int(a) * b for a, b in zip(numero, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11) % 11 != int(numero[10]):
        raise ValidationError('Revisá el CUIT: los números no cierran.')
    return numero


class Cobranza(Gestion):
    @transaction.atomic
    def anotar(self, d, datos):
        self._trabar()
        nota = ' '.join((datos.get('nota') or '').split())
        if len(nota) > 300:
            raise ValidationError('La nota es demasiado larga.')
        promesa = leer_dia(datos['promesa'], 'qué día paga', self.hoy, self.hoy + timedelta(days=365), 'El día en que va a pagar tiene que ser de hoy en adelante.') if datos.get('promesa') else None
        return self._guardar(m.Reclamo, clave=d['clave'], dia=self.hoy, nota=nota, promesa=promesa)

    @transaction.atomic
    def borrar(self, d, pk):
        self._trabar()
        fila = m.Reclamo.objects.filter(cliente=self.cliente, clave=d['clave'], borrado_en=None, pk=pk).first() if str(pk or '').isdigit() else None
        if fila is None:
            raise ValidationError('Eso ya no estaba.')
        fila.borrado_en = timezone.now()
        self.acceso.guardar(fila)

    @transaction.atomic
    def guardar_contacto(self, clave, nombre, datos):
        self._trabar()
        fila = m.Contacto.objects.filter(cliente=self.cliente, clave=clave).first() or m.Contacto(cliente=self.cliente, creado_por=self.acceso.usuario, clave=clave, nombre=nombre)
        mail, paga, cuit = (datos.get('mail') or '').strip(), datos.get('paga') or '', leer_cuit(datos.get('cuit'))
        if mail:
            try:
                validate_email(mail)
            except ValidationError:
                raise ValidationError('Revisá el mail.') from None
        if paga and paga not in m.Contacto.Paga.values:
            raise ValidationError('Elegí cómo paga.')
        if cuit != fila.cuit:
            fila.situacion, fila.situacion_en = None, None  # Lo que se sabía era de otro CUIT.
        fila.telefono, fila.mail, fila.paga, fila.cuit = leer_telefono(datos.get('telefono')), mail, paga, cuit
        self.acceso.guardar(fila)
        return fila

    def consultar_situacion(self, clave, nombre):
        """Le pregunta al Banco Central por el CUIT anotado. Solo el equipo, mientras no esté la autorización."""
        if not self.acceso.es_interno():
            raise PermissionDenied
        fila = m.Contacto.objects.filter(cliente=self.cliente, clave=clave).first()
        cuit = fila.cuit if fila else ''
        try:
            dice = bcra.consultar(cuit)  # Antes de trabar: puede tardar.
        except bcra.SinRespuesta as error:
            raise ValidationError(str(error)) from None
        with transaction.atomic():
            self._trabar()
            fila.refresh_from_db()
            if fila.cuit != cuit:
                raise ValidationError('El CUIT cambió mientras se consultaba. Probá de nuevo.')
            fila.situacion, fila.situacion_en = dice, timezone.now()
            self.acceso.guardar(fila)
