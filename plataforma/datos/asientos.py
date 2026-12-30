"""«Para el contador»: los asientos de un mes, armados con lo que se movió en los bancos, en Mercado Pago y en las cajas.

Cada movimiento es un asiento de dos renglones: la cuenta donde se movió la plata y de qué fue. Por eso el debe y el haber siempre dan igual.
Es lo cobrado y lo pagado. Lo facturado no está acá: el contador lo toma del libro de IVA, y sumarlo sería contar dos veces la misma venta.
"""
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Min
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

from . import models as m
from .bancos import datos, normalizar
from .clasificar import de_que_es, reglas
from .gastos import CONTEO, EFECTIVO, OTROS, PASE, arqueos, lleva_caja, patas
from .gastos import vigentes as gastos_vigentes
from .gestion import OTRA, Gestion, cuentas_de_pago, es_cobro
from .resumen_caja import DIAS_PASE, pases_propios
from .tablas import mostrar

SIN_CLASIFICAR = 'A clasificar'
PASES = 'Pases entre cuentas propias'
DEUDORES, PROVEEDORES = 'Deudores por ventas', 'Proveedores'
DIFERENCIA = 'Diferencias de caja'
MESES_A_LA_VISTA = 12
# Lo que el banco escribe siempre igual. Por palabra entera: un apellido puede tener adentro «iva» o «imp».
DEL_BANCO = [(re.compile(patron), nombre) for patron, nombre in (
    (r'\bIMP\w*\.?\s+(DEB|CRE)\w*\.?\s+LEY\b|\bLEY 25\.?413\b', 'Impuesto al cheque'),
    (r'\bING\w*\.?\s+BRUTOS\b|\bSIRCREB\b|\bIIBB\b', 'Ingresos brutos'),
    (r'^PERCEP\w*\b', 'Percepciones'),
    (r'^I\.?V\.?A\b', 'IVA'),
    (r'^(COMISION|COM\.|MANTENIMIENTO|SERVICIO DE CUENTA|INTERES\w*|SELLADO)\b', 'Gastos bancarios'),
)]
PAGOS_MP = 'Pagos con Mercado Pago'
# Mercado Pago informa un código por cada cosa. Los cobros llegan con las comisiones ya descontadas.
DE_MERCADO_PAGO = {'payment': 'Cobros de Mercado Pago', 'refund': 'Devoluciones a compradores', 'mediation': 'Devoluciones a compradores', 'chargeback': 'Devoluciones a compradores', 'mediation_cancel': 'Devoluciones a compradores',
                   'shipping': 'Envíos de Mercado Libre', 'shipping_cancel': 'Envíos de Mercado Libre', 'fee-release_in_advance': 'Costo de adelantar cobros', 'reserve_for_refund': 'Dinero retenido en Mercado Pago',
                   'payout': 'Retiros de Mercado Pago', 'asset_management': 'Rendimientos de Mercado Pago', 'reserve_for_dispute': 'Dinero retenido en Mercado Pago', 'reserve_for_payout': 'Dinero retenido en Mercado Pago',
                   'reserve_for_payment': 'Dinero retenido en Mercado Pago', 'reserve_for_bpp_shipping_return': 'Dinero retenido en Mercado Pago'}
IGUALES = {'TRANSFERENCIA INTERNA': PASES, 'OTROS': SIN_CLASIFICAR, 'SIN CATEGORIA': SIN_CLASIFICAR, '': SIN_CLASIFICAR, 'PRESTAMOS': 'Prestamo'}


def del_banco(texto):
    limpio = normalizar(texto)
    return next((nombre for patron, nombre in DEL_BANCO if patron.search(limpio)), SIN_CLASIFICAR)


def a_mano(cliente, desde, hasta):
    """Lo cargado en la plataforma que no va a venir con ningún banco: el efectivo y lo que salió de una cuenta que no se ve. Lo pagado desde un banco ya viene con el banco."""
    filas, cajas = [], {f'{moneda} {EFECTIVO}': 'Caja en efectivo' for moneda in m.Moneda.values if lleva_caja(cliente, moneda)} | {OTRA: 'Otras cuentas'}
    for g in gastos_vigentes(cliente).filter(dia__gte=desde, dia__lt=hasta).exclude(tipo=CONTEO).order_by('dia', 'pk'):
        for cuenta, valor in patas(g):
            if cuenta in cajas:
                contra = PASES if g.tipo == PASE else SIN_CLASIFICAR if g.categoria in ('', OTROS) else g.categoria
                filas.append((g.dia, cajas[cuenta], valor, g.moneda, contra, g.concepto))
    for x in m.Marca.objects.filter(cliente=cliente, deshecha_en=None, tipo=m.Marca.Tipo.PAGO, repetida=False, cuenta__in=cajas, dia__gte=desde, dia__lt=hasta).order_by('dia', 'pk'):
        cobro, en_dolares = es_cobro(x.origen), x.cuenta.startswith('USD')
        moneda = 'USD' if en_dolares or x.cuenta == OTRA and x.moneda == 'USD' and x.pesos is None else 'ARS'
        filas.append((x.dia, cajas[x.cuenta], (x.pesos or x.importe) * (1 if cobro else -1), moneda, DEUDORES if cobro else PROVEEDORES, ' · '.join(filter(None, (x.quien, x.concepto)))))
    for moneda in m.Moneda.values:
        if lleva_caja(cliente, moneda):
            filas += [(c['conteo'].dia, 'Caja en efectivo', c['diferencia'], moneda, DIFERENCIA, 'Conteo de caja') for c in arqueos(cliente, moneda)[0] if desde <= c['conteo'].dia < hasta and c['diferencia']]
    return filas


def reunir(cliente, desde, hasta):
    """Todo lo que se movió entre esos días (el último no entra)."""
    filas = []

    def anotar(dia, cuenta, importe, moneda, contra, detalle):
        if importe:
            filas.append(dict(dia=dia, cuenta=cuenta, importe=importe, moneda=moneda, contra=contra, detalle=' '.join((detalle or '').split())))
    # 1. Bancos y billeteras conectados. Los pases se buscan con unos días de cada lado: la otra punta puede caer en el mes vecino.
    cerca = dict(fecha__gte=desde - timedelta(days=3 * DIAS_PASE), fecha__lt=hasta + timedelta(days=3 * DIAS_PASE))
    banco = list(m.Movimiento.objects.filter(cliente=cliente, fuente='galicia_movimientos.csv', **cerca).select_related('cuenta').order_by('fecha', 'orden_origen', 'pk'))
    liberado = list(m.Liberacion.objects.filter(cliente=cliente, fuente='mp_liberaciones.csv', **cerca).select_related('cuenta').order_by('instante', 'pk'))
    pases = pases_propios(banco, liberado)
    del_mismo = defaultdict(set)
    for x in m.Cuenta.objects.filter(cliente=cliente):
        del_mismo[x.entidad].add(x.identificador)
    nombre = lambda c: f'{c.entidad} {c.identificador}' if len(del_mismo[c.entidad]) > 1 else c.entidad
    recibidos = set(pases.values())
    vinieron, con_algo = defaultdict(set), set()
    for x in banco:
        vinieron[nombre(x.cuenta), x.monto].add(x.fecha)
        con_algo.add((nombre(x.cuenta), x.fecha))

    def ya_vino(cuenta, dia, importe):
        """El banco conectado trajo ese día, o el mismo importe muy cerca. Un día que no trajo se completa con lo de la planilla o el extracto."""
        return (cuenta, dia) in con_algo or any(abs((x - dia).days) <= 3 for x in vinieron.get((cuenta, importe), ()))
    for x in banco:
        if desde <= x.fecha < hasta:
            anotar(x.fecha, nombre(x.cuenta), x.monto, x.moneda, PASES if x in recibidos else del_banco(x.descripcion), x.descripcion)
    por_dia = defaultdict(lambda: [Decimal(0), 0])  # Son cientos por día: un asiento por día y por concepto.
    for x in liberado:
        if desde <= x.fecha < hasta:
            contra = PASES if x in pases else PAGOS_MP if x.descripcion == 'payment' and x.debito > x.credito else DE_MERCADO_PAGO.get(x.descripcion, SIN_CLASIFICAR)
            suma = por_dia[x.fecha, nombre(x.cuenta), x.moneda, contra, x.descripcion if contra == SIN_CLASIFICAR else '']
            suma[0] += x.credito - x.debito
            suma[1] += 1
    for (dia, cuenta, moneda, contra, detalle), (importe, cuantos) in por_dia.items():
        anotar(dia, cuenta, importe, moneda, contra, detalle or f"{contra} ({cuantos} movimiento{'s' * (cuantos != 1)})")
    # 2. Los bancos y las cajas que ya llegan clasificados, y los extractos subidos a mano. Si la misma cuenta también está conectada, esos días ya están arriba.
    conectadas = {f'{x.entidad} {x.identificador}': (nombre(x), dias) for x in m.Cuenta.objects.filter(cliente=cliente, moneda='ARS')
                  if (dias := m.Movimiento.objects.filter(cliente=cliente, cuenta=x, fuente='galicia_movimientos.csv').aggregate(a=Min('fecha'), b=Max('fecha')))['a']}
    iguales = {i: conectadas[x] for c in (cuentas_de_pago(cliente, timezone.localdate()).values() if conectadas else ()) for x in (k.partition(' ')[2] for k in c['ids']) if x in conectadas for i in (k.partition(' ')[2] for k in c['ids'])}
    for solapa in ('Banco_movimientos', 'Caja_movimientos'):
        for d in datos(cliente, solapa):
            dia = date.fromisoformat(d['fecha'])
            cuenta, dias = iguales.get(normalizar(d['cuenta']), (' '.join(d['cuenta'].split()), None))
            if desde <= dia < hasta and not (dias and dias['a'] <= dia <= dias['b'] and ya_vino(cuenta, dia, Decimal(d['importe']))):
                categoria = ' '.join((d.get('categoria') or '').split())
                contra = IGUALES.get(normalizar(categoria), categoria)
                anotar(dia, cuenta, Decimal(d['importe']), 'ARS', del_banco(d.get('concepto')) if contra == SIN_CLASIFICAR and solapa == 'Banco_movimientos' else contra, d.get('concepto') or d.get('leyenda'))
    # 3. Lo cargado a mano.
    for fila in a_mano(cliente, desde, hasta):
        anotar(*fila)
    # 4. Lo que alguien ya dijo de qué era.
    recordado = reglas(cliente)
    for f in filas:
        if f['contra'] == SIN_CLASIFICAR:
            f['contra'] = de_que_es(recordado, f['detalle'], f['dia'], f['cuenta'], f['importe'], f['moneda']) or SIN_CLASIFICAR
    # La misma cuenta escrita de dos formas es una sola: queda la más usada.
    escritas = defaultdict(Counter)
    for f in filas:
        escritas[normalizar(f['contra'])][f['contra']] += 1
    for f in filas:
        f['contra'] = escritas[normalizar(f['contra'])].most_common(1)[0][0]
    return sorted(filas, key=lambda f: (f['moneda'], f['dia'], f['cuenta']))


def renglones(filas):
    """El libro diario: dos renglones por asiento. Lo que entra a una cuenta va al debe; de qué fue, al haber. Si salió, al revés."""
    libro = []
    for numero, f in enumerate(filas, 1):
        valor = abs(f['importe'])
        debe, haber = (f['cuenta'], f['contra']) if f['importe'] > 0 else (f['contra'], f['cuenta'])
        libro += [dict(numero=numero, dia=f['dia'], cuenta=debe, debe=valor, haber=None, detalle=f['detalle'], moneda=f['moneda']),
                  dict(numero=numero, dia=f['dia'], cuenta=haber, debe=None, haber=valor, detalle=f['detalle'], moneda=f['moneda'])]
    return libro


def sumas(libro):
    """{moneda: [cuenta, debe, haber]}, con lo que falta clasificar primero."""
    por = defaultdict(lambda: defaultdict(lambda: [Decimal(0), Decimal(0)]))
    for r in libro:
        por[r['moneda']][r['cuenta']][0] += r['debe'] or 0
        por[r['moneda']][r['cuenta']][1] += r['haber'] or 0
    return {moneda: sorted(((c, *v) for c, v in cuentas.items()), key=lambda x: (x[0] != SIN_CLASIFICAR, -max(x[1:]), x[0])) for moneda, cuentas in sorted(por.items())}


def codigos(cliente):
    """Qué número tiene cada cuenta en el plan del contador. Se busca con `normalizar`: no cambia porque un mes venga en mayúsculas."""
    return {normalizar(nombre): codigo for nombre, codigo in m.CuentaContable.objects.filter(cliente=cliente).exclude(codigo='').values_list('nombre', 'codigo')}


def meses_con_datos(cliente, hoy):
    """Del más nuevo al más viejo, sin huecos."""
    fechas = []
    for modelo, campo, filtro in ((m.Movimiento, 'fecha', dict(fuente='galicia_movimientos.csv')), (m.Liberacion, 'fecha', dict(fuente='mp_liberaciones.csv')), (m.Carga, 'fecha', dict(solapa__in=('Banco_movimientos', 'Caja_movimientos'))),
                                  (m.Gasto, 'dia', dict(borrado_en=None)), (m.Extracto, 'desde', dict(borrado_en=None, cargado_en__isnull=False))):
        fechas.append(modelo.objects.filter(cliente=cliente, **filtro).exclude(**{campo: None}).order_by(campo).values_list(campo, flat=True).first())
    primera, lista, mes = min((f for f in fechas if f), default=None), [], hoy.replace(day=1)
    while primera and mes >= primera.replace(day=1) and len(lista) < MESES_A_LA_VISTA:
        lista.append(mes)
        mes = (mes - timedelta(days=1)).replace(day=1)
    return lista


class Contador(Gestion):
    @transaction.atomic
    def guardar_codigos(self, puestos):
        """`puestos`: {cuenta: código}. Guarda solo lo que cambió y dice cuántos."""
        self._trabar()
        actuales, cambio = {normalizar(c.nombre): c for c in m.CuentaContable.objects.filter(cliente=self.cliente)}, 0
        for nombre, codigo in puestos.items():
            nombre, codigo = ILLEGAL_CHARACTERS_RE.sub('', nombre).strip(), ' '.join(ILLEGAL_CHARACTERS_RE.sub('', codigo).split())
            if len(codigo) > 40 or not nombre or len(nombre) > 200:
                raise ValidationError(f'El código de «{nombre[:60]}» es demasiado largo.')
            fila = actuales.get(normalizar(nombre))
            if fila is None and codigo:
                self._guardar(m.CuentaContable, nombre=nombre, codigo=codigo)
            elif fila is not None and fila.codigo != codigo:
                fila.codigo = codigo
                self.acceso.guardar(fila)
            else:
                continue
            cambio += 1
        return cambio


def excel(libro, codigo):
    """El libro diario y las sumas por cuenta. Los textos van como texto: nada que empiece con «=» se ejecuta."""
    archivo = Workbook(write_only=True)

    def hoja(nombre, titulos, filas, anchos):
        h = archivo.create_sheet(nombre)
        h.freeze_panes = 'A2'
        for letra, ancho in zip('ABCDEFGH', anchos):
            h.column_dimensions[letra].width = ancho

        def celda(valor, negrita=False):
            c = WriteOnlyCell(h, value=ILLEGAL_CHARACTERS_RE.sub('', valor)[:32000] if isinstance(valor, str) else valor)
            if isinstance(valor, str):
                c.data_type = 's'
            elif isinstance(valor, date):
                c.number_format = 'dd/mm/yyyy'
            elif isinstance(valor, Decimal):
                c.number_format = '#,##0.00'
            if negrita:
                c.font = Font(bold=True)
            return c
        h.append([celda(t, True) for t in titulos])
        for fila in filas:
            h.append([celda(v) for v in fila])
    hoja('Asientos', ('Asiento', 'Fecha', 'Código', 'Cuenta', 'Debe', 'Haber', 'Moneda', 'Detalle'),
         ((r['numero'], r['dia'], codigo.get(normalizar(r['cuenta']), ''), r['cuenta'], r['debe'], r['haber'], r['moneda'], r['detalle']) for r in libro), (9, 12, 14, 34, 18, 18, 9, 60))
    hoja('Sumas', ('Código', 'Cuenta', 'Debe', 'Haber', 'Moneda'),
         ((codigo.get(normalizar(c), ''), c, debe, haber, moneda) for moneda, filas in sumas(libro).items() for c, debe, haber in filas), (14, 34, 18, 18, 9))
    salida = BytesIO()
    archivo.save(salida)
    return salida.getvalue()


def pantalla(libro, codigo):
    tablas, puestas = [], set()  # Una cuenta en pesos y en dólares lleva un solo código: se escribe donde aparece primero.
    for moneda, filas in sumas(libro).items():
        plata = lambda v: mostrar(v, 'n', moneda) if v else ''
        tablas.append(dict(moneda=moneda, filas=[dict(nombre=c, codigo=codigo.get(normalizar(c), ''), debe=plata(debe), haber=plata(haber), falta=c == SIN_CLASIFICAR, repetida=normalizar(c) in puestas) for c, debe, haber in filas],
                           debe=plata(sum(x[1] for x in filas)), haber=plata(sum(x[2] for x in filas))))
        puestas |= {normalizar(c) for c, _, _ in filas}
    return tablas
