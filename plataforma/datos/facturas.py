"""Hacer facturas y notas: qué letra corresponde, cómo se calcula el IVA y los pasos para que ARCA autorice sin que salga dos veces."""
import re
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid5

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import arca, models as m
from .acceso import es_del_equipo
from .gestion import COBRO, Gestion, leer_dia, leer_importe

INSCRIPTO, EXENTO, FINAL, MONOTRIBUTO = 1, 4, 5, 6
CONDICIONES = {FINAL: 'Consumidor final', INSCRIPTO: 'Responsable inscripto', MONOTRIBUTO: 'Monotributo', EXENTO: 'IVA exento'}
FACTURA, DEBITO, CREDITO = 'factura', 'debito', 'credito'
CLASES = {FACTURA: 'Factura', DEBITO: 'Nota de débito', CREDITO: 'Nota de crédito'}
TIPOS = {('A', FACTURA): 1, ('A', DEBITO): 2, ('A', CREDITO): 3, ('B', FACTURA): 6, ('B', DEBITO): 7, ('B', CREDITO): 8, ('C', FACTURA): 11, ('C', DEBITO): 12, ('C', CREDITO): 13}
MIPYME = 200  # Las de crédito MiPyME son los mismos códigos más 200: 201 es una factura A, 208 una nota de crédito B.
DE_TIPO = {v + mas: k for k, v in TIPOS.items() for mas in (0, MIPYME)}
CIRCUITOS = {'SCA': 'Circulación abierta', 'ADC': 'Agente de depósito colectivo'}
MONEDAS = {'ARS': 'PES', 'USD': 'DOL'}
IVA = {'21': (5, Decimal('0.21')), '10.5': (4, Decimal('0.105')), '27': (6, Decimal('0.27')), '5': (8, Decimal('0.05')), '2.5': (9, Decimal('0.025')), '0': (3, Decimal(0))}
SIN_IVA = 'exento'
CUIT, DNI, NADIE = 80, 96, 99
PRODUCTOS, SERVICIOS, AMBOS = 1, 2, 3
CONCEPTOS = {PRODUCTOS: 'Productos', SERVICIOS: 'Servicios', AMBOS: 'Productos y servicios'}
CENTAVO = Decimal('0.01')
RENGLONES = 40
CON_DATOS = 10_000_000  # Desde este importe hay que decir quién es el consumidor final (arca.gob.ar/fe/emision-autorizacion/datos-comprobantes.asp).
ESPERA = timedelta(seconds=90)  # Más que lo que se espera a ARCA: antes de eso, el pedido puede seguir viajando.
FUERA_DE_ORDEN = 10016
E_ = m.Factura.Estado

A_MONOTRIBUTO = ('El crédito fiscal discriminado en el presente comprobante, sólo podrá ser computado a efectos del Régimen de Sostenimiento e Inclusión Fiscal para Pequeños Contribuyentes '
                 'de la Ley Nº 27.618.')


def redondo(n):
    return n.quantize(CENTAVO, ROUND_HALF_UP)


def letra_de(condicion_emisor, condicion_receptor):
    if condicion_emisor != m.Emisor.Condicion.INSCRIPTO:
        return 'C'
    return 'A' if condicion_receptor in (INSCRIPTO, MONOTRIBUTO) else 'B'


def es_mipyme(f):
    return f.tipo > MIPYME


def falta_cambio(f):
    return f.estado == E_.AUTORIZADA and f.moneda != 'ARS' and not f.cambio


def habil_anterior(dia):
    dia -= timedelta(days=1)
    return dia - timedelta(days=max(dia.weekday() - 4, 0))


def cbu_valido(cbu):
    """Los dos dígitos de control que lleva todo CBU: el del banco con la sucursal y el de la cuenta."""
    if not re.fullmatch(r'\d{22}', cbu, re.ASCII):
        return False
    bien = lambda parte, pesos: -sum(int(n) * p for n, p in zip(parte, pesos)) % 10 == int(parte[-1])
    return bien(cbu[:8], (7, 1, 3, 9, 7, 1, 3)) and bien(cbu[8:], (3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3))


def identificado(condicion, total, *datos):
    if condicion == FINAL and total >= CON_DATOS and not all(datos):
        raise ValidationError('Desde $ 10.000.000 ARCA pide el nombre, el domicilio y el documento del cliente.')


def cuentas(renglones, letra, con_iva):
    """El IVA se calcula por alícuota sobre la suma, y los centavos se reparten entre los renglones para que siempre sumen lo mismo que el total."""
    grupos = {}
    for r in renglones:
        r['bruto'] = redondo(Decimal(r['cantidad']) * Decimal(r['precio']))
        grupos.setdefault('0' if letra == 'C' else r['iva'], []).append(r)
    neto = exento = iva = Decimal(0)
    alicuotas = []
    for clave, suyos in grupos.items():
        suma = sum(r['bruto'] for r in suyos)
        if letra == 'C' or clave == SIN_IVA:
            for r in suyos:
                r['neto'] = r['final'] = r['bruto']
            neto, exento = (neto + suma, exento) if letra == 'C' else (neto, exento + suma)
            continue
        codigo, tasa = IVA[clave]
        base, otro, va, fue = (redondo(suma / (1 + tasa)) if con_iva else suma), 'neto' if con_iva else 'final', Decimal(0), Decimal(0)
        impuesto = suma - base if con_iva else redondo(base * tasa)
        for r in suyos:
            va += r['bruto']
            hasta = redondo(va / (1 + tasa)) if con_iva else redondo(va * (1 + tasa))
            r['final' if con_iva else 'neto'], r[otro], fue = r['bruto'], hasta - fue, hasta
        neto, iva = neto + base, iva + impuesto
        alicuotas.append(dict(id=codigo, tasa=clave, base=str(base), importe=str(impuesto)))
    return dict(neto=neto, exento=exento, iva=iva, total=neto + exento + iva, alicuotas=sorted(alicuotas, key=lambda a: -Decimal(a['tasa'])),
                renglones=[{k: str(v) if isinstance(v, Decimal) else v for k, v in r.items() if k != 'bruto'} for r in renglones])


def detalle_de(f):
    """El comprobante como lo pide ARCA, en el orden del manual."""
    fecha = lambda d: f'{d:%Y%m%d}' if d else None
    servicio = f.concepto != PRODUCTOS
    aso, clase = f.asociada, DE_TIPO[f.tipo][1]
    dolares = f.moneda == 'USD'
    vence = f.vence if (clase == FACTURA or f.anula if es_mipyme(f) else servicio) else None
    extra = {} if not es_mipyme(f) else {'2101': f.emisor['cbu'], '27': f.circuito} if clase == FACTURA else {'22': 'S' if f.anula else 'N'}
    return dict(Concepto=f.concepto, DocTipo=f.documento_tipo, DocNro=f.documento or 0, CbteDesde=f.numero, CbteHasta=f.numero, CbteFch=fecha(f.fecha), ImpTotal=f.total, ImpTotConc=Decimal(0),
                ImpNeto=f.neto, ImpOpEx=f.exento, ImpTrib=Decimal(0), ImpIVA=f.iva, FchServDesde=fecha(f.desde) if servicio else None, FchServHasta=fecha(f.hasta) if servicio else None,
                FchVtoPago=fecha(vence), MonId=MONEDAS[f.moneda],
                # Si se cobra en dólares, el cambio lo pone ARCA.
                MonCotiz=(None if f.misma_moneda else f'{f.cambio:f}') if dolares else 1, CanMisMonExt=('S' if f.misma_moneda else 'N') if dolares else None, CondicionIVAReceptorId=f.receptor_condicion,
                CbtesAsoc=dict(CbteAsoc=dict(Tipo=aso.tipo, PtoVta=aso.punto, Nro=aso.numero, Cuit=aso.emisor['cuit'], CbteFch=fecha(aso.fecha))) if aso else None,
                Iva=dict(AlicIva=[dict(Id=a['id'], BaseImp=Decimal(a['base']), Importe=Decimal(a['importe'])) for a in f.alicuotas]) if f.alicuotas else None,
                Opcionales=dict(Opcional=[dict(Id=k, Valor=v) for k, v in extra.items()]) if extra else None)


def titulo(f):
    letra, clase = DE_TIPO[f.tipo]
    return f"{CLASES[clase]}{' de crédito MiPyME' * (es_mipyme(f) and clase == FACTURA)}{' MiPyME' * (es_mipyme(f) and clase != FACTURA)} {letra}" + (f' {f.punto:05d}-{f.numero:08d}' if f.numero else '')


def leer_cantidad(texto):
    limpio = (texto or '').strip().replace(' ', '')
    if re.fullmatch(r'\d{1,3}(\.\d{3})+(,\d{1,3})?', limpio, re.ASCII):
        limpio = limpio.replace('.', '')
    if not re.fullmatch(r'\d{1,9}([.,]\d{1,3})?', limpio, re.ASCII) or not Decimal(limpio.replace(',', '.')):
        raise ValidationError('Revisá la cantidad.')
    return Decimal(limpio.replace(',', '.'))


class Facturador(Gestion):
    def emisor(self):
        return m.Emisor.objects.filter(cliente=self.cliente).first()

    @transaction.atomic
    def guardar_emisor(self, datos):
        self._trabar()
        corto = lambda k, largo: ' '.join((datos.get(k) or '').split())[:largo]
        cuit = re.sub(r'[\s.-]', '', datos.get('cuit') or '')
        if not arca.cuit_valido(cuit):
            raise ValidationError('Revisá el CUIT.')
        if not corto('nombre', 120) or not corto('domicilio', 200):
            raise ValidationError('Faltan la razón social o el domicilio.')
        if datos.get('condicion') not in m.Emisor.Condicion.values:
            raise ValidationError('Elegí la condición frente al IVA.')
        punto = (datos.get('punto') or '').strip()
        if not re.fullmatch(r'\d{1,5}', punto, re.ASCII) or not 1 <= int(punto) <= 99998:
            raise ValidationError('Revisá el punto de venta.')
        cbu = re.sub(r'[\s-]', '', datos.get('cbu') or '')
        if cbu and not cbu_valido(cbu):
            raise ValidationError('Revisá el CBU.')
        nuevo = dict(cuit=cuit, cbu=cbu, nombre=corto('nombre', 120), condicion=datos['condicion'], domicilio=corto('domicilio', 200), ingresos_brutos=corto('ingresos_brutos', 30), punto=int(punto),
                     inicio=leer_dia(datos.get('inicio'), 'el inicio de actividades', self.hoy.replace(year=1900, day=1), self.hoy, 'Revisá el inicio de actividades.'))
        e = self.emisor()
        # El permiso de ARCA es uno solo para todos los clientes: si cada uno escribiera su CUIT, uno podría facturar a nombre de otro.
        if (e is None or e.cuit != cuit) and not es_del_equipo(self.acceso.usuario):
            raise ValidationError('El CUIT lo carga finauto. Escribinos para cambiarlo.')
        if e is None:
            return self._guardar(m.Emisor, **nuevo)
        for k, v in nuevo.items():
            setattr(e, k, v)
        return self.acceso.guardar(e)

    def suya(self, pk, trabar=False):
        q = m.Factura.objects.filter(cliente=self.cliente, borrado_en=None)
        return (q.select_for_update() if trabar else q).filter(pk=pk).first() if str(pk or '').isdigit() else None

    # --- Armarla ---

    def leer_factura(self, datos, renglones, asociada=None):
        """`renglones` son los que se escribieron, vacíos incluidos. En una nota, el cliente es siempre el de la factura."""
        emisor = self.emisor()
        if emisor is None:
            raise ValidationError('Faltan los datos de la empresa.')
        clase = datos.get('clase') if asociada else FACTURA
        if clase not in CLASES or (asociada and clase == FACTURA):
            raise ValidationError('Elegí si es una nota de crédito o de débito.')
        if asociada:
            quien = {k: getattr(asociada, k) for k in ('receptor', 'receptor_condicion', 'receptor_domicilio', 'documento_tipo', 'documento')}
            letra = DE_TIPO[asociada.tipo][0]
        else:
            quien = self._receptor(datos)
            letra = letra_de(emisor.condicion, quien['receptor_condicion'])
            if letra == 'A' and quien['documento_tipo'] != CUIT:
                raise ValidationError('Para una factura A hace falta el CUIT.')
        mipyme = es_mipyme(asociada) if asociada else bool(datos.get('mipyme'))
        if mipyme and clase == DEBITO and datos.get('anula'):
            raise ValidationError('Una factura rechazada se anula con una nota de crédito.')
        moneda = asociada.moneda if asociada else datos.get('moneda') or 'ARS'
        if moneda not in MONEDAS:
            raise ValidationError('Elegí la moneda.')
        cobra = asociada.misma_moneda if asociada else moneda == 'USD' and datos.get('cobra') == 'USD'
        if mipyme and not asociada:
            if not emisor.cbu:
                raise ValidationError('Para una factura de crédito MiPyME falta el CBU en los datos de la empresa.')
            if quien['documento_tipo'] != CUIT or quien['receptor_condicion'] == FINAL:
                raise ValidationError('Una factura de crédito MiPyME es para otra empresa: hace falta su CUIT y su condición de IVA.')
            if datos.get('circuito') not in CIRCUITOS:
                raise ValidationError('Elegí cómo se puede negociar la factura de crédito.')
        concepto = int(datos['concepto']) if datos.get('concepto') in map(str, CONCEPTOS) else 0
        if not concepto:
            raise ValidationError('Elegí si son productos o servicios.')
        margen = timedelta(days=5 if concepto == PRODUCTOS else 10)
        fecha = leer_dia(datos.get('fecha'), 'la fecha', self.hoy - margen, self.hoy + margen, f'La fecha puede ser hasta {margen.days} días antes o después de hoy.')
        if concepto == PRODUCTOS and (fecha.year, fecha.month) > (self.hoy.year, self.hoy.month):
            raise ValidationError('La fecha no puede ser del mes que viene.')
        if asociada and fecha < asociada.fecha:
            raise ValidationError('La nota no puede ser anterior a la factura.')
        plazo = {}
        if concepto != PRODUCTOS:
            lejos = timedelta(days=1100)
            plazo = {k: leer_dia(datos.get(k), que, self.hoy - lejos, self.hoy + lejos, f'Revisá {que}.') for k, que in (('desde', 'desde cuándo'), ('hasta', 'hasta cuándo'), ('vence', 'el vencimiento'))}
            if plazo['hasta'] < plazo['desde']:
                raise ValidationError('El período termina antes de empezar.')
        elif mipyme and not asociada:
            plazo = dict(vence=leer_dia(datos.get('vence'), 'el vencimiento', self.hoy, self.hoy + timedelta(days=1100), 'El vencimiento tiene que ser de hoy en adelante.'))
        if plazo and plazo['vence'] < max(fecha, self.hoy if mipyme else fecha):
            raise ValidationError('El vencimiento no puede ser anterior a la fecha.')
        con_iva = datos.get('con_iva') == 'si'
        lineas = [self._renglon(r, letra) for r in renglones if any((r.get(k) or '').strip() for k in ('detalle', 'precio'))]
        if not lineas:
            raise ValidationError('Falta qué se factura.')
        if len(lineas) > RENGLONES:
            raise ValidationError(f'Hasta {RENGLONES} renglones por factura.')
        numeros = cuentas(lineas, letra, con_iva)
        if numeros['total'] >= Decimal('1e13'):
            raise ValidationError('Revisá los importes.')
        if moneda == 'USD' and not asociada and quien['documento_tipo'] == NADIE:
            raise ValidationError('En dólares hace falta decir quién es el cliente, con su CUIT o DNI.')
        identificado(quien['receptor_condicion'], numeros['total'], *(quien[k] for k in ('receptor', 'receptor_domicilio', 'documento')))
        if clase == CREDITO:
            self._cabe(asociada, numeros['total'], datos.get('pk'))
        return dict(quien, moneda=moneda, misma_moneda=cobra, circuito=datos['circuito'] if mipyme and not asociada else '', anula=mipyme and bool(asociada) and bool(datos.get('anula')),
                    tipo=TIPOS[letra, clase] + MIPYME * mipyme, punto=asociada.punto if asociada else emisor.punto, concepto=concepto, fecha=fecha, desde=plazo.get('desde'), hasta=plazo.get('hasta'), vence=plazo.get('vence'),
                    con_iva=con_iva, asociada=asociada, **numeros)

    def _receptor(self, datos):
        nombre, domicilio = (' '.join((datos.get(k) or '').split()) for k in ('receptor', 'receptor_domicilio'))
        condicion = int(datos['receptor_condicion']) if datos.get('receptor_condicion') in map(str, CONDICIONES) else 0
        if not condicion:
            raise ValidationError('Elegí la condición del cliente frente al IVA.')
        numero = re.sub(r'[\s.-]', '', datos.get('documento') or '')
        if not numero:
            if condicion != FINAL:
                raise ValidationError('Falta el CUIT del cliente.')
            tipo = NADIE
        elif len(numero) == 11 and arca.cuit_valido(numero):
            tipo = CUIT
        elif re.fullmatch(r'[1-9]\d{6,7}', numero, re.ASCII) and condicion == FINAL:
            tipo = DNI
        else:
            raise ValidationError('Revisá el CUIT o el DNI.' if condicion == FINAL else 'Revisá el CUIT.')
        if not nombre and condicion != FINAL:
            raise ValidationError('Falta el nombre del cliente.')
        if len(nombre) > 120 or len(domicilio) > 200:
            raise ValidationError('El nombre o el domicilio son demasiado largos.')
        return dict(receptor=nombre, receptor_condicion=condicion, receptor_domicilio=domicilio, documento_tipo=tipo, documento=numero)

    def _renglon(self, r, letra):
        detalle = ' '.join((r.get('detalle') or '').split())
        if not detalle or len(detalle) > 200:
            raise ValidationError('A un renglón le falta el detalle.' if not detalle else 'Un detalle es demasiado largo.')
        tasa = SIN_IVA if letra == 'C' else r.get('iva')
        if tasa not in (*IVA, SIN_IVA):
            raise ValidationError(f'Elegí el IVA de «{detalle}».')
        precio = leer_importe(r.get('precio'), f'el precio de «{detalle}»')
        return dict(detalle=detalle, cantidad=leer_cantidad(r.get('cantidad') or '1'), precio=precio, iva=tasa)

    def sin_devolver(self, factura, menos=None, firmes=False):
        """Lo que falta anular de una factura: su total más las notas de débito, menos las de crédito que ya existen, aunque estén en borrador. `firmes`: solo las autorizadas."""
        queda = factura.total
        for n in m.Factura.objects.filter(cliente=self.cliente, asociada=factura, borrado_en=None).exclude(pk=menos if str(menos or '').isdigit() else None):
            clase = DE_TIPO[n.tipo][1]
            autorizada = n.estado == E_.AUTORIZADA
            queda += (0 if firmes and not autorizada else -n.total) if clase == CREDITO else n.total if autorizada else 0
        return queda

    def _cabe(self, factura, total, menos=None):
        if total > (queda := self.sin_devolver(factura, menos=menos)):
            from .tablas import mostrar
            raise ValidationError(f"De esa factura quedan {mostrar(queda, 'n', factura.moneda)} para devolver.")

    @transaction.atomic
    def guardar_factura(self, datos, envio, pk=None):
        self._trabar()
        if pk is None and (ya := m.Factura.objects.filter(cliente=self.cliente, envio=envio).first()):
            return ya
        if DE_TIPO[datos['tipo']][1] == CREDITO:  # Otra vez, ya de a uno: dos notas a la par pasaron las dos la primera revisión.
            self._cabe(datos['asociada'], datos['total'], pk)
        if pk is None:
            return self._guardar(m.Factura, envio=envio, ambiente=arca.PRUEBA, **datos)
        f = self._borrador(pk)
        for k, v in dict(datos, motivo='').items():
            setattr(f, k, v)
        return self.acceso.guardar(f)

    def _borrador(self, pk):
        f = self.suya(pk, trabar=True)
        if f is None or f.estado != E_.BORRADOR:
            raise ValidationError('Esa factura ya no se puede cambiar.')
        return f

    @transaction.atomic
    def descartar(self, pk):
        self._trabar()
        f = self._borrador(pk)
        f.borrado_en = timezone.now()
        return self.acceso.guardar(f)

    # --- Autorizarla ---
    # El número se reserva y se guarda ANTES de pedir la autorización. Si se corta la comunicación, la factura queda en «Falta confirmar» y no se pide otro número: se le pregunta
    # a ARCA por ese y, si no lo tiene, se manda de nuevo con el mismo. Como ARCA no acepta dos veces un número, aunque el primer pedido llegue tarde sale una sola.

    @transaction.atomic
    def _empezar(self, pk):
        self._trabar()
        f, emisor = self._borrador(pk), self.emisor()
        if not arca.conectado():
            raise ValidationError('Falta conectar ARCA.')
        if f.ambiente != arca.PRUEBA:
            raise ValidationError('Desde acá solo se factura en modo prueba.')
        if not f.asociada:
            f.punto = emisor.punto  # Antes de mirar si hay otra: si cambió, las dos pedirían el mismo número.
        if m.Factura.objects.filter(cliente=self.cliente, ambiente=f.ambiente, tipo=f.tipo, punto=f.punto, estado=E_.ENVIANDO).exists():
            raise ValidationError('Hay otra sin confirmar. Primero hay que resolver esa.')
        margen = timedelta(days=5 if f.concepto == PRODUCTOS else 10)
        if abs(f.fecha - self.hoy) > margen or f.concepto == PRODUCTOS and (f.fecha.year, f.fecha.month) > (self.hoy.year, self.hoy.month):
            raise ValidationError('La fecha quedó vieja. Cambiala y guardala de nuevo.')
        if es_mipyme(f) and DE_TIPO[f.tipo][1] == FACTURA and (not emisor.cbu or f.vence < self.hoy):
            raise ValidationError('Falta el CBU en los datos de la empresa.' if not emisor.cbu else 'El vencimiento ya pasó. Cambialo y guardala de nuevo.')
        if f.asociada and f.asociada.estado != E_.AUTORIZADA:
            raise ValidationError('La factura de esa nota no está autorizada.')
        identificado(f.receptor_condicion, f.total, f.receptor, f.receptor_domicilio, f.documento)
        if DE_TIPO[f.tipo][1] == CREDITO:
            self._cabe(f.asociada, f.total, f.pk)
        if DE_TIPO[f.tipo][1] == FACTURA and DE_TIPO[f.tipo][0] != letra_de(emisor.condicion, f.receptor_condicion) or f.asociada and f.asociada.emisor['cuit'] != emisor.cuit:
            raise ValidationError('Cambiaron los datos de la empresa: abrila, revisala y guardala de nuevo.')
        f.emisor = dict(cbu=emisor.cbu, cuit=emisor.cuit, nombre=emisor.nombre, condicion=emisor.condicion, domicilio=emisor.domicilio, ingresos_brutos=emisor.ingresos_brutos, inicio=emisor.inicio.isoformat())
        f.estado, f.numero, f.motivo, f.enviada_en = E_.ENVIANDO, None, '', timezone.now()
        return self.acceso.guardar(f)

    @transaction.atomic
    def _anotar(self, pk, **cambios):
        self._trabar()
        f = self.suya(pk, trabar=True)
        if f.estado == E_.AUTORIZADA:
            return f
        for k, v in cambios.items():
            setattr(f, k, v)
        self.acceso.guardar(f)
        if f.estado == E_.AUTORIZADA and f.asociada and f.ambiente != arca.PRUEBA:
            self._descontar(f)
        return f

    def _descontar(self, nota):
        """La factura ya estaba en «Por cobrar» cuando salió la nota: se cobra más o menos, también sobre lo que ya se cobró en parte."""
        c = m.Comprobante.objects.filter(cliente=self.cliente, envio=self.envio_cobro(nota.asociada), borrado_en=None).first()
        if c is None:
            return
        cambia = -nota.total if DE_TIPO[nota.tipo][1] == CREDITO else nota.total
        if c.importe + cambia <= 0:
            c.borrado_en = timezone.now()
        else:
            c.importe += cambia
            for x in m.Marca.objects.filter(cliente=self.cliente, origen=COBRO, clave=str(c.pk), tipo=m.Marca.Tipo.PAGO, deshecha_en=None):
                x.figuraba, x.quedaba = x.figuraba + cambia, x.quedaba + cambia  # Puede dar menos de cero: se cobró de más.
                self.acceso.guardar(x)
        self.acceso.guardar(c)

    def _volver(self, pk, motivo):
        return self._anotar(pk, estado=E_.BORRADOR, numero=None, enviada_en=None, motivo=motivo)

    def emitir(self, pk):
        f = self._empezar(pk)
        try:
            if f.moneda != 'ARS' and not f.misma_moneda:  # Si se cobra en dólares, el cambio lo pone ARCA y se le pregunta después.
                # Una nota va al mismo cambio que su factura.
                cambio = f.asociada.cambio if f.asociada else arca.cotizacion(f.emisor['cuit'], MONEDAS[f.moneda], habil_anterior(min(f.fecha, self.hoy)))
                f = self._anotar(pk, cambio=cambio)
            numero = arca.ultimo(f.emisor['cuit'], f.punto, f.tipo) + 1
        except arca.ErrorArca as e:
            return self._volver(pk, str(e))  # No se llegó a pedir nada.
        return self._pedir(self._anotar(pk, numero=numero, enviada_en=timezone.now()))

    def _pedir(self, f):
        pk = f.pk
        try:
            r = arca.autorizar(f.emisor['cuit'], f.punto, f.tipo, detalle_de(f))
        except arca.Rechazo as e:
            if FUERA_DE_ORDEN in e.codigos:  # Puede ser que ese número ya sea esta misma factura, de un pedido anterior.
                return self._preguntar(f, str(e))
            return self._volver(pk, str(e))
        except arca.ErrorArca as e:
            return self._anotar(pk, motivo=str(e))
        return self._traer_cambio(self._anotar(pk, estado=E_.AUTORIZADA, cae=r['cae'], cae_vence=r['vence'], motivo=' '.join(r['notas'])))

    def _traer_cambio(self, f):
        """El cambio que puso ARCA en una que se cobra en dólares. Si no contesta, la factura ya salió: queda sin imprimir hasta saberlo."""
        if not falta_cambio(f):
            return f
        try:
            hay = arca.consultar(f.emisor['cuit'], f.punto, f.tipo, f.numero)
        except arca.ErrorArca:
            return f
        if hay and hay['cae'] == f.cae and hay['moneda'] == MONEDAS[f.moneda] and hay['cambio']:
            f.cambio = hay['cambio']
            self.acceso.guardar(f)
        return f

    def comprobar(self, pk):
        """Para una que quedó sin confirmar: qué hizo ARCA con ese número."""
        f = self.suya(pk)
        if f and falta_cambio(f):
            if falta_cambio(f := self._traer_cambio(f)):
                raise ValidationError('ARCA todavía no informó el cambio. Probá en un rato.')
            return f
        if f is None or f.estado != E_.ENVIANDO:
            raise ValidationError('Esa factura no está esperando una respuesta.')
        if timezone.now() - f.enviada_en < ESPERA:
            raise ValidationError('Todavía se está esperando a ARCA. Probá en un minuto.')
        return self._preguntar(f, 'Ese número lo usó otro comprobante. Se puede enviar de nuevo.', pedir=True) if f.numero else self._volver(pk, '')

    def _preguntar(self, f, motivo, pedir=False):
        try:
            hay = arca.consultar(f.emisor['cuit'], f.punto, f.tipo, f.numero)
        except arca.ErrorArca as e:
            return self._anotar(f.pk, motivo=str(e))
        if hay is None and pedir:
            return self._pedir(f)
        suyo = dict(total=f.total, fecha=f.fecha, documento=int(f.documento or 0), documento_tipo=f.documento_tipo, concepto=f.concepto, neto=f.neto, exento=f.exento, iva=f.iva, moneda=MONEDAS[f.moneda])
        if f.moneda != 'ARS':
            suyo['cambio'] = hay and hay['cambio'] if f.misma_moneda else f.cambio
        es_esta = hay and hay['aprobado'] and hay['cae'] and all(hay[k] in (None, v) for k, v in suyo.items())
        if not es_esta:
            return self._volver(f.pk, motivo)
        if any(hay[k] is None for k in suyo):  # Lo que falta podría ser justo lo que la distingue de otra: sigue sin confirmar.
            return self._anotar(f.pk, motivo='ARCA contestó sin todos los datos. Probá de nuevo en un rato.')
        return self._anotar(f.pk, estado=E_.AUTORIZADA, cae=hay['cae'], cae_vence=hay['vence'], motivo='', cambio=suyo.get('cambio'))

    @transaction.atomic
    def a_cobrar(self, pk, vence):
        """Una factura de verdad pasa a «Por cobrar», con lo que queda después de sus notas. Una de prueba no es plata."""
        self._trabar()
        f = self.suya(pk, trabar=True)
        if f is None or f.estado != E_.AUTORIZADA or DE_TIPO[f.tipo][1] != FACTURA or f.ambiente == arca.PRUEBA:
            raise ValidationError('Esa factura no se puede pasar a «Por cobrar».')
        if m.Comprobante.objects.filter(cliente=self.cliente, envio=self.envio_cobro(f)).exists():
            raise ValidationError('Esa factura ya está en «Por cobrar».')
        queda = self.sin_devolver(f, firmes=True)
        if queda <= 0:
            raise ValidationError('De esa factura no queda nada para cobrar.')
        vence = leer_dia(vence, 'cuándo vence', f.fecha, self.hoy + timedelta(days=1100), 'El vencimiento no puede ser anterior a la factura.')
        return self.cargar(dict(tipo=m.Comprobante.Tipo.COBRAR, quien=f.receptor or 'Consumidor final', concepto=titulo(f), importe=queda, moneda=f.moneda, fecha=f.fecha, vence=vence), envio=self.envio_cobro(f))

    @staticmethod
    def envio_cobro(f):
        return uuid5(f.envio, 'por cobrar')
