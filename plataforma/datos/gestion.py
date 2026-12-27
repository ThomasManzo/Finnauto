"""Lo que se hace desde la plataforma con los pagos: marcarlos, pasarlos a otra fecha y cargar comprobantes.

Lo marcado se anota encima de lo que llegó y nunca lo cambia: el importe pendiente se calcula juntando las dos cosas cada vez.
Así, cuando el pago después aparece en Tango o en el banco, no se descuenta dos veces.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import hashlib
import re
import unicodedata

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import models as m

COMPROBANTE = 'Comprobante'
OTRA = 'otra'            # Pagado desde una cuenta que la plataforma no ve: no toca la caja.
MEGAS = 10
DE_MAS = Decimal('1.20')  # Un pago con intereses puede ser mayor que lo que faltaba. Mucho mayor es un error de tipeo.
CERO = Decimal(0)
FIRMAS = ((b'%PDF-', 'application/pdf'), (b'\xff\xd8\xff', 'image/jpeg'), (b'\x89PNG\r\n\x1a\n', 'image/png'))
NUMERO = re.compile(r'(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?|\d+\.\d{1,2}', re.ASCII)


# --- Lo marcado -----------------------------------------------------------------------------

def cuentas_de_pago(cliente, hoy):
    """Las cuentas que se ven en Inicio y hasta qué día llega el saldo de cada una."""
    from .inicio import cajas  # Esa pantalla usa funciones de esta.
    return {f"{g['moneda']} {c['nombre']}": dict(nombre=c['nombre'], moneda=g['moneda'], hasta=c['hasta']) for g in cajas(cliente, hoy) for c in g['cuentas']}


def en_el_saldo(marca, cuentas, hoy):
    """¿El saldo de esa cuenta ya tiene este pago? El de hoy todavía puede ser de antes de pagar."""
    if marca.cuenta == OTRA or marca.dia >= hoy:
        return False
    cuenta = cuentas.get(marca.cuenta)
    # Si la cuenta ya no está con ese nombre, vale la más al día: no se puede restar para siempre.
    hasta = cuenta['hasta'] if cuenta else max((c['hasta'] for c in cuentas.values()), default=None)
    return hasta is not None and hasta >= marca.dia


class Marcas:
    """Lo marcado de un cliente. `estimar`: solo los pagos que el banco ya muestra. Lo de todos los meses se estima restando lo que está en las listas
    y lo que salió del banco: un pago recién marcado salió de la lista y no llegó al banco, y sin esto se estimaría de nuevo."""

    def __init__(self, cliente, hoy, estimar=False):
        self.por_pago = defaultdict(list)
        marcas = list(m.Marca.objects.filter(cliente=cliente, deshecha_en=None).order_by('pk'))
        if estimar and marcas:
            cuentas = cuentas_de_pago(cliente, hoy)
            marcas = [x for x in marcas if x.tipo == m.Marca.Tipo.PAGO and en_el_saldo(x, cuentas, hoy)]
        for x in marcas:
            self.por_pago[x.origen, x.clave].append(x)

    def queda(self, origen, clave, importe):
        """Lo que falta pagar. Si el origen bajó después de marcar, ese descuento ya está hecho; si subió, se suma la diferencia."""
        pago = next((x for x in reversed(self.por_pago.get((origen, clave), ())) if x.tipo == m.Marca.Tipo.PAGO), None)
        if pago is None:
            return importe
        quedo = max(pago.quedaba - pago.importe, CERO)
        return quedo + importe - pago.figuraba if importe > pago.figuraba else min(importe, quedo)

    def dia(self, origen, clave):
        """Para cuándo se pasó, si se pasó."""
        return next((x.dia for x in reversed(self.por_pago.get((origen, clave), ())) if x.tipo == m.Marca.Tipo.FECHA), None)


def salidas_marcadas(cliente, hoy):
    """Lo marcado como pagado que el saldo de la cuenta todavía no muestra: se resta hoy, para no contar plata que ya salió."""
    marcas = list(m.Marca.objects.filter(cliente=cliente, deshecha_en=None, tipo=m.Marca.Tipo.PAGO, repetida=False).exclude(cuenta=OTRA).order_by('pk'))
    cuentas = cuentas_de_pago(cliente, hoy) if marcas else {}
    eventos = []
    for x in marcas:
        cuenta = cuentas.get(x.cuenta)
        if en_el_saldo(x, cuentas, hoy) or not x.cuenta.startswith('ARS'):
            continue
        eventos.append(dict(fecha=hoy, tipo='pagados', quien=x.quien, concepto=f"pagado el {x.dia:%d/%m}, falta verlo en {cuenta['nombre'] if cuenta else 'la cuenta'}",
                            importe=-(x.pesos or x.importe), moneda='ARS' if x.pesos else x.moneda))
    return eventos


def adjuntos(cliente):
    return m.Adjunto.objects.filter(cliente=cliente, borrado_en=None).exclude(clave='').defer('contenido')


# --- Lo cargado a mano ----------------------------------------------------------------------

def comprobantes(cliente):
    return m.Comprobante.objects.filter(cliente=cliente, borrado_en=None).order_by('vence', 'pk')


def cerrados_en_tango(cliente, lista):
    """Los comprobantes que también estaban en Tango y ya no: allá se pagaron, y acá no tienen que volver a aparecer como pendientes."""
    from .compromisos import CERCA, nombre_simple
    from .cuentas import PAGAR
    lista = [c for c in lista if c.moneda == 'ARS']
    if not lista:
        return set()
    margen, estaban = timedelta(days=CERCA), defaultdict(list)
    for d in m.Carga.todos.filter(cliente=cliente, solapa=PAGAR, baja_en__isnull=False, fecha__range=(min(c.vence for c in lista) - margen, max(c.vence for c in lista) + margen)).values_list('datos', flat=True):
        for importe in {Decimal(d.get('total') or d['pendiente']), Decimal(d['pendiente'])}:
            estaban[nombre_simple(d['proveedor']), importe].append(d['vencimiento'])
    cerrados = set()
    for c in lista:
        dias = estaban.get((nombre_simple(c.quien), c.importe), [])
        cual = next((d for d in dias if abs((c.vence - type(c.vence).fromisoformat(d)).days) <= CERCA), None)
        if cual:
            cerrados.add(c.pk)
            dias.remove(cual)
    return cerrados


def deudas_cargadas(cliente, hoy, estimar=False):
    """Las deudas de la planilla y los comprobantes cargados acá, con la misma forma."""
    marcas = Marcas(cliente, hoy, estimar)
    suyos = list(comprobantes(cliente))
    cerrados = cerrados_en_tango(cliente, suyos)
    filas = [('Deudas', clave, d) for clave, d in m.Carga.objects.filter(cliente=cliente, solapa='Deudas').order_by('fecha', 'pk').values_list('clave', 'datos')]
    filas += [(COMPROBANTE, str(c.pk), dict(fecha=c.fecha.isoformat(), acreedor=c.quien, concepto=c.concepto, moneda=c.moneda, importe=str(c.importe), vencimiento=c.vence.isoformat(),
                                            pagada=c.pk in cerrados)) for c in suyos]
    resultado = []
    for origen, clave, d in filas:
        queda = marcas.queda(origen, clave, Decimal(d['importe']))
        if queda != Decimal(d['importe']) and d.get('pagada') is False:
            d = dict(d, pagada=not queda, importe=str(queda or d['importe']))
        resultado.append(dict(d, origen=origen, clave=clave, previsto=marcas.dia(origen, clave)))
    return resultado


# --- La lista de todo lo que falta pagar ----------------------------------------------------

def por_pagar(cliente, hoy):
    """Un renglón por cosa a pagar, venga de donde venga. Lo que está por dos caminos es un renglón solo."""
    from .compromisos import CERCA, CUOTAS, buscar_debitos, hay_listas, nombre_simple, vencimientos
    from .cuentas import PAGAR, PROPIOS, pendientes, tiene_tango
    from .inicio import pagos
    filas = []
    if tiene_tango(cliente):
        filas += [dict(origen=f['solapa'], clave=f['clave'], clase='Proveedores' if f['solapa'] == PAGAR else 'Cheques propios', quien=f['quien'], concepto=f['detalle'], empresa=f['empresa'],
                       fecha=f['fecha'], previsto=f['previsto'], importe=f['importe'], figura=f['figura'], moneda='ARS')
                  for f in pendientes(cliente, hoy) if f['solapa'] in (PAGAR, PROPIOS) and not f['motivo'] and f['importe'] > 0]
    if hay_listas(cliente):
        lista = vencimientos(cliente, hoy)
        buscar_debitos(cliente, lista, hoy)
        filas += [dict(origen=f['origen'], clave=f['clave'], clase='Préstamos' if f['origen'] == CUOTAS else 'Impuestos', quien=f['quien'], concepto=f['concepto'], empresa=f['empresa'],
                       fecha=f['fecha'], previsto=f['previsto'], importe=f['importe'], figura=f['figura'], moneda='ARS', debito=f.get('debito'))
                  for f in lista if not f['pagado'] and f['importe'] > 0]
    repetidas = defaultdict(list)
    for f in filas:
        f['gemelos'] = []
        # Lo vencido con bancos e impuestos no se resta en la caja: juntarlo con lo cargado a mano lo haría desaparecer de la cuenta.
        if f['clase'] in ('Proveedores', 'Cheques propios') or (f['previsto'] or f['fecha']) >= hoy:
            repetidas[nombre_simple(f['quien']), f['importe']].append(f)
    for p in pagos(cliente, hoy):
        fila = dict(origen=p['origen'], clave=p['clave'], clase='Contenedores' if not p['deuda'] else 'Cargado a mano', quien=p['quien'], concepto=p['concepto'], empresa='', fecha=p['vencia'], previsto=p['previsto'],
                    importe=p['importe'], figura=p['figura'], moneda=p['moneda'], gemelos=[], socios=p['socios'])
        iguales = [f for n in {nombre_simple(p['quien']), nombre_simple(p['concepto'])} for f in repetidas.get((n, p['importe']), ())
                   if not f['gemelos'] and p['deuda'] and p['moneda'] == 'ARS' and (p['vencia'] is None or abs((f['fecha'] - p['vencia']).days) <= CERCA)]
        if iguales:
            iguales[0]['gemelos'].append(fila)
        else:
            filas.append(fila)
    archivos = defaultdict(int)
    for x in adjuntos(cliente).values_list('origen', 'clave'):
        archivos[x] += 1
    for f in filas:
        f['cuando'] = f['previsto'] or f['fecha']
        f['archivos'] = sum(archivos[x['origen'], x['clave']] for x in (f, *f['gemelos']))
    return sorted(filas, key=lambda f: (f['cuando'] is None, f['cuando'] or hoy, f['quien'], f['clave']))


def buscar(cliente, hoy, origen, clave):
    return next((f for f in por_pagar(cliente, hoy) if any((x['origen'], x['clave']) == (origen, clave) for x in (f, *f['gemelos']))), None)


# --- Lo que se puede hacer ------------------------------------------------------------------

def leer_importe(texto, que='el importe'):
    limpio = re.sub(r'(?i)^(u\$s|us\$|usd|ars|\$)', '', re.sub(r'\s+', '', texto or ''))
    if not limpio:
        raise ValidationError(f'Falta poner {que}.')
    if not NUMERO.fullmatch(limpio):
        raise ValidationError(f'No se entiende {que}. Escribilo así: 1.250.000,50')
    limpio = limpio.replace('.', '').replace(',', '.') if ',' in limpio or re.fullmatch(r'\d{1,3}(\.\d{3})+', limpio) else limpio
    try:
        valor = Decimal(limpio)
    except InvalidOperation:
        raise ValidationError(f'No se entiende {que}.') from None
    if not 0 < valor < Decimal('1e13'):
        raise ValidationError(f'Revisá {que}.')
    return valor


def leer_dia(texto, que, desde, hasta, fuera):
    try:
        dia = type(desde).fromisoformat(texto or '')
    except ValueError:
        raise ValidationError(f'Falta {que}.') from None
    if not desde <= dia <= hasta:
        raise ValidationError(fuera)
    return dia


def leer_archivo(archivo):
    """Se mira el contenido y no el nombre: un archivo cualquiera puede llamarse «factura.pdf»."""
    if archivo.size > MEGAS * 1024 * 1024:
        raise ValidationError(f'El archivo pesa más de {MEGAS} MB.')
    contenido = archivo.read()
    tipo = next((t for firma, t in FIRMAS if contenido.startswith(firma)), None)
    if tipo is None:
        raise ValidationError('El archivo tiene que ser PDF, JPG o PNG.')
    nombre = ''.join(c for c in unicodedata.normalize('NFC', archivo.name.replace('\\', '/').split('/')[-1]) if c.isprintable() and c not in '"<>')[-150:].strip() or 'comprobante'
    return dict(nombre=nombre, tipo=tipo, contenido=contenido, sha256=hashlib.sha256(contenido).hexdigest())


class Gestion:
    """Cada cosa que se guarda pasa por `acceso`, que mira el permiso y anota quién fue. Todo o nada."""

    def __init__(self, acceso, cliente):
        self.acceso, self.cliente, self.hoy = acceso, cliente, timezone.localdate()

    def _guardar(self, modelo, **datos):
        return self.acceso.guardar(modelo(cliente=self.cliente, creado_por=self.acceso.usuario, **datos))

    def _trabar(self):
        # Dos toques seguidos en el botón entran de a uno: el segundo ya ve lo que hizo el primero.
        m.Cliente.objects.select_for_update().get(pk=self.cliente.pk)

    def _pendiente(self, origen, clave, queda):
        fila = buscar(self.cliente, self.hoy, origen, clave)
        if fila is None:
            raise ValidationError('Este pago ya no está pendiente.')
        # Se comparan como números: «100» y «100.00» son lo mismo.
        if not re.fullmatch(r'\d{1,13}(\.\d{1,6})?', queda or '', re.ASCII) or Decimal(queda) != fila['importe']:
            raise ValidationError('El importe cambió mientras lo mirabas. Fijate y volvé a confirmarlo.')
        return fila

    def _marcar(self, fila, tipo, dia, importe=None, pesos=None, cuenta=''):
        primera = None
        for n, x in enumerate((fila, *fila['gemelos'])):
            datos = dict(grupo=primera.grupo) if primera else {}
            marca = self._guardar(m.Marca, origen=x['origen'], clave=x['clave'], tipo=tipo, dia=dia, importe=importe, pesos=pesos, cuenta=cuenta, repetida=bool(n), figuraba=x['figura'], quedaba=x['importe'],
                                  quien=x['quien'], concepto=x['concepto'], moneda=x['moneda'], vencia=x['fecha'], **datos)
            primera = primera or marca
        return primera

    @transaction.atomic
    def pagar(self, origen, clave, datos):
        self._trabar()
        fila = self._pendiente(origen, clave, datos.get('queda'))
        dia = leer_dia(datos.get('dia'), 'el día en que se pagó', self.hoy - timedelta(days=365), self.hoy, 'El día del pago no puede ser futuro. Si sale más adelante, usá «Otra fecha».' if (datos.get('dia') or '') > str(self.hoy) else 'Revisá el día del pago.')
        importe = leer_importe(datos.get('importe'))
        if importe > fila['importe'] * DE_MAS:
            raise ValidationError('Es bastante más de lo que falta pagar. Revisá el importe.')
        cuentas, cuenta = cuentas_de_pago(self.cliente, self.hoy), datos.get('cuenta') or ''
        if cuenta != OTRA and cuenta not in cuentas:
            raise ValidationError('Elegí de qué cuenta salió.')
        pesos = None
        if fila['moneda'] != 'ARS' and cuenta != OTRA and cuentas[cuenta]['moneda'] == 'ARS':
            pesos = leer_importe(datos.get('pesos'), 'cuántos pesos salieron')
        elif fila['moneda'] == 'ARS' and cuenta != OTRA and cuentas[cuenta]['moneda'] != 'ARS':
            raise ValidationError('Es un pago en pesos: elegí una cuenta en pesos.')
        return self._marcar(fila, m.Marca.Tipo.PAGO, dia, importe, pesos, cuenta)

    @transaction.atomic
    def pasar(self, origen, clave, datos):
        self._trabar()
        fila = self._pendiente(origen, clave, datos.get('queda'))
        dia = leer_dia(datos.get('dia'), 'la fecha nueva', self.hoy, self.hoy + timedelta(days=730), 'La fecha nueva tiene que ser de hoy en adelante.')
        return self._marcar(fila, m.Marca.Tipo.FECHA, dia)

    @transaction.atomic
    def deshacer(self, pk):
        self._trabar()
        marca = m.Marca.objects.filter(cliente=self.cliente, pk=pk, deshecha_en=None).first()
        if marca is None:
            raise ValidationError('Eso ya estaba deshecho.')
        juntas = list(m.Marca.objects.filter(cliente=self.cliente, grupo=marca.grupo, deshecha_en=None))
        for x in juntas:
            # Cada pago parcial se calculó sobre el anterior: se deshacen del último al primero.
            if x.tipo == m.Marca.Tipo.PAGO and m.Marca.objects.filter(cliente=self.cliente, origen=x.origen, clave=x.clave, tipo=x.tipo, deshecha_en=None, pk__gt=x.pk).exclude(grupo=x.grupo).exists():
                raise ValidationError('Hay un pago posterior. Deshacé primero ese.')
        for x in juntas:
            x.deshecha_en, x.deshecha_por = timezone.now(), self.acceso.usuario
            self.acceso.guardar(x)
        return marca

    @transaction.atomic
    def adjuntar(self, archivo, origen='', clave=''):
        self._trabar()
        # Los borradores que nadie confirmó no se guardan más de un día.
        m.Adjunto.objects.filter(cliente=self.cliente, clave='', creado__lt=timezone.now() - timedelta(days=1)).delete()
        datos = leer_archivo(archivo)
        if clave and adjuntos(self.cliente).filter(origen=origen, clave=clave, sha256=datos['sha256']).exists():
            raise ValidationError('Ese archivo ya está adjunto.')
        return self._guardar(m.Adjunto, origen=origen, clave=clave, **datos)

    def borrador(self, pk):
        """El archivo ya subido de un formulario que todavía no se terminó. Solo el propio."""
        return m.Adjunto.objects.filter(cliente=self.cliente, clave='', creado_por=self.acceso.usuario, pk=pk).first() if str(pk or '').isdigit() else None

    def leer(self, datos):
        quien, concepto = (' '.join((datos.get(c) or '').split()) for c in ('quien', 'concepto'))
        if not quien:
            raise ValidationError('Falta a quién hay que pagarle.')
        if len(quien) > 120 or len(concepto) > 200:
            raise ValidationError('El nombre o el concepto es demasiado largo.')
        if datos.get('moneda') not in m.Moneda.values:
            raise ValidationError('Elegí la moneda.')
        importe, lejos = leer_importe(datos.get('importe')), timedelta(days=1825)
        fecha = leer_dia(datos.get('fecha'), 'la fecha del comprobante', self.hoy - lejos, self.hoy + timedelta(days=60), 'Revisá la fecha del comprobante.')
        vence = leer_dia(datos.get('vence'), 'cuándo vence', self.hoy - lejos, self.hoy + lejos, 'Revisá cuándo vence.')
        if vence < fecha:
            raise ValidationError('El vencimiento no puede ser anterior a la fecha del comprobante.')
        return dict(quien=quien, concepto=concepto, importe=importe, moneda=datos['moneda'], fecha=fecha, vence=vence)

    def parecidos(self, leido, archivo=None, menos=None):
        """Lo que ya está cargado y puede ser lo mismo: el mismo importe con un nombre que coincide, o el mismo archivo."""
        from .compromisos import nombre_simple
        nombre, iguales = nombre_simple(leido['quien']), []
        for f in por_pagar(self.cliente, self.hoy):
            otro = nombre_simple(f['quien'])
            if f['importe'] == leido['importe'] and f['moneda'] == leido['moneda'] and (nombre in otro or otro in nombre) and (f['origen'], f['clave']) != (COMPROBANTE, str(menos)):
                iguales.append(f)
        repetido = adjuntos(self.cliente).filter(sha256=archivo.sha256).first() if archivo else None
        return iguales, repetido

    @transaction.atomic
    def cargar(self, leido, archivo=None):
        self._trabar()
        nuevo = self._guardar(m.Comprobante, **leido)
        if archivo:
            self.asignar(archivo, COMPROBANTE, str(nuevo.pk))
        return nuevo

    @transaction.atomic
    def asignar(self, archivo, origen, clave):
        if adjuntos(self.cliente).filter(origen=origen, clave=clave, sha256=archivo.sha256).exists():
            raise ValidationError('Ese archivo ya está adjunto.')
        archivo.origen, archivo.clave = origen, clave
        self.acceso.guardar(archivo)

    @transaction.atomic
    def soltar(self, pk):
        """Quita un archivo adjunto por error. En la base queda, con la fecha en que se quitó."""
        archivo = adjuntos(self.cliente).filter(pk=pk).first()
        if archivo is None:
            raise ValidationError('Ese archivo ya no está.')
        archivo.borrado_en = timezone.now()
        self.acceso.guardar(archivo)

    def propio(self, clave):
        """Un comprobante que todavía se puede corregir o quitar: nadie marcó nada sobre él."""
        c = comprobantes(self.cliente).filter(pk=clave).first() if str(clave).isdigit() else None
        if c is None or m.Marca.objects.filter(cliente=self.cliente, origen=COMPROBANTE, clave=str(c.pk), deshecha_en=None).exists():
            return None
        return c

    @transaction.atomic
    def corregir(self, clave, leido):
        self._trabar()
        c = self.propio(clave)
        if c is None:
            raise ValidationError('Este comprobante tiene algo marcado. Deshacelo primero.')
        for campo, valor in leido.items():
            setattr(c, campo, valor)
        return self.acceso.guardar(c)

    @transaction.atomic
    def quitar(self, clave):
        self._trabar()
        c = self.propio(clave)
        if c is None:
            raise ValidationError('Este comprobante tiene algo marcado. Deshacelo primero.')
        c.borrado_en = timezone.now()
        # Sus archivos se van con él: si no, volver a cargar el mismo avisaría que ya está.
        for archivo in adjuntos(self.cliente).filter(origen=COMPROBANTE, clave=str(c.pk)):
            archivo.borrado_en = c.borrado_en
            self.acceso.guardar(archivo)
        return self.acceso.guardar(c)
