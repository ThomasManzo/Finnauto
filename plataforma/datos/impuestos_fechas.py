"""Los impuestos de todos los meses, con el día en que vencen, y los planes de pago con todas sus cuotas.

El importe sale de «IVA» e «Ingresos Brutos» o se escribe. Mientras nadie lo pase a «Por pagar» ni diga que ya está, se resta en Cash flow.
"""
import re
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid5

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import iibb, iva
from . import models as m
from .bancos import datos, normalizar
from .compromisos import CERCA, IMPUESTOS, anterior, nombre_simple, siguiente, vigente
from .gestion import Gestion, comprobantes, leer_dia, leer_importe

QUE = 'impuesto'
SUGERIDOS = ('IVA', 'Ingresos Brutos', 'Cargas sociales', 'Ganancias', 'Retenciones', 'Autónomos', 'Monotributo')
FAMILIAS = (('iva', r'\bIVA\b'), ('iibb', r'INGRESOS BRUTOS|\bIIBB\b|CONVENIO MULTILATERAL'), ('sociales', r'CARGAS SOCIALES|\bSUSS\b|F\.? ?931|APORTES Y CONTRIB'), ('ganancias', r'GANANCIAS'),
            ('retenciones', r'RETENCION|SICORE'), ('autonomos', r'AUTONOMO'), ('monotributo', r'MONOTRIBUTO'))
PLAN = re.compile(r'\b(PLAN|CUOTA|MORATORIA|FACILIDADES|RETENIDO|PERCEPCION)')
ATRAS = 60       # Uno que venció hace más ya no se pregunta.
CUOTAS_MAXIMO = 120


def familia(texto):
    texto = normalizar(texto)
    return None if PLAN.search(texto) else next((codigo for codigo, patron in FAMILIAS if re.search(patron, texto)), nombre_simple(texto))


def fechas(cliente):
    return list(m.FechaImpuesto.objects.filter(cliente=cliente, borrado_en=None).order_by('dia', 'impuesto'))


def ya_estan(cliente):
    """{(impuesto, mes en que vence)} de lo que ya figura en otro lado, y los que son un gasto fijo: esos no se cuentan acá."""
    estan, fijos = set(), []
    for c in comprobantes(cliente).filter(tipo=m.Comprobante.Tipo.PAGAR):
        estan |= {(familia(x), c.vence.replace(day=1)) for x in (c.quien, f'{c.quien} {c.concepto}')}
    for solapa, campos, vence in ((IMPUESTOS, ('impuesto',), 'vencimiento'), ('Deudas', ('acreedor', 'concepto'), 'vencimiento')):
        for d in datos(cliente, solapa):
            if d.get(vence):
                estan |= {(familia(d.get(c) or ''), date.fromisoformat(d[vence]).replace(day=1)) for c in campos}
    for g in datos(cliente, 'Gastos_fijos'):
        fijos.append((g, {familia(g.get(c) or '') for c in ('concepto', 'proveedor')}))
    for clave in m.Revisado.objects.filter(cliente=cliente, que=QUE).values_list('clave', flat=True):
        codigo, _, mes = clave.rpartition(' ')
        estan.add((codigo, date.fromisoformat(mes + '-01')))
    return estan, fijos


def calculado(cliente, codigo, mes, libros):
    """Lo que toca de un mes terminado, si acá se sabe. (importe, si es firme)."""
    if codigo == 'iva':
        c = iva.cuentas(libros, mes)
        manda = c['dj'] or (c if c['hay_ventas'] and c['hay_compras'] else None)
        return manda and (manda['pagar'], bool(c['dj']))
    if codigo == 'iibb':
        c = iibb.cuentas(cliente, libros, mes)
        return (c['pagar'], c['completo']) if c['filas'] and c['ventas'] is not None else None
    return None


def proximos(cliente, hoy, hasta):
    """Los vencimientos que nadie resolvió todavía, del más viejo al más lejano. Sin importe si no se sabe."""
    suyas = fechas(cliente)
    if not suyas:
        return []
    (estan, fijos), libros, lista = ya_estan(cliente), iva.Libros(cliente), []
    for f in suyas:
        codigo, mes, ultimo = familia(f.impuesto), anterior(anterior(hoy.replace(day=1))), None
        while mes <= hasta:
            vence, periodo = mes.replace(day=min(f.dia, monthrange(mes.year, mes.month)[1])), anterior(mes)
            sale = None if f.importe is not None else calculado(cliente, codigo, periodo, libros) if periodo < hoy.replace(day=1) else None
            ultimo = sale or ultimo
            # Uno cargado antes de existir esta fecha no se pregunta para atrás.
            desde = max(hoy - timedelta(days=ATRAS), min(timezone.localdate(f.creado), hoy))
            fijo = any(codigo in nombres and vigente(g, anterior(mes)) for g, nombres in fijos)
            if desde <= vence <= hasta and (codigo, mes) not in estan and not fijo:
                importe, firme = (f.importe, True) if f.importe is not None else sale or (ultimo and (ultimo[0], False)) or (None, False)
                if not importe and not firme:
                    importe = None  # Que el último haya dado cero no dice nada del que viene.
                if importe is None or importe > 0:
                    lista.append(dict(fila=f, clave=f'{codigo} {mes:%Y-%m}', impuesto=f.impuesto, vence=vence, periodo=periodo, importe=importe, aproximado=importe is not None and not firme))
            mes = siguiente(mes)
    return sorted(lista, key=lambda x: (x['vence'], x['impuesto']))


def para_la_caja(cliente, hoy, hasta):
    """Lo que ya venció va aparte, como lo vencido de las listas: se sigue debiendo, pero no se sabe qué día se paga."""
    return [dict(fecha=max(x['vence'], hoy), impago=x['vence'] < hoy, tipo='impuestos', quien=x['impuesto'], concepto=f"de {x['periodo']:%m/%Y}", importe=-x['importe'], moneda='ARS', estimado=x['aproximado']) for x in proximos(cliente, hoy, hasta) if x['importe']]


class Impuestos(Gestion):
    @transaction.atomic
    def guardar_fecha(self, datos_):
        self._trabar()
        nombre, dia = ' '.join((datos_.get('impuesto') or '').split()), datos_.get('dia') or ''
        if not nombre or len(nombre) > 60:
            raise ValidationError('Elegí qué impuesto es.')
        if PLAN.search(normalizar(nombre)):
            raise ValidationError('Un plan de pagos se carga aparte, con sus cuotas.')
        if not dia.isascii() or not dia.isdigit() or not 1 <= int(dia) <= 31:
            raise ValidationError('Revisá qué día vence.')
        importe = leer_importe(datos_['importe']).quantize(Decimal('0.01')) if (datos_.get('importe') or '').strip() else None
        fila = next((f for f in fechas(self.cliente) if familia(f.impuesto) == familia(nombre)), None)
        if fila:
            fila.impuesto, fila.dia, fila.importe = nombre, int(dia), importe
            return self.acceso.guardar(fila)
        return self._guardar(m.FechaImpuesto, impuesto=nombre, dia=int(dia), importe=importe)

    @transaction.atomic
    def sacar_fecha(self, pk):
        self._trabar()
        fila = m.FechaImpuesto.objects.filter(cliente=self.cliente, borrado_en=None, pk=pk).first() if str(pk or '').isdigit() else None
        if fila is None:
            raise ValidationError('Ese impuesto ya no está.')
        fila.borrado_en = timezone.now()
        self.acceso.guardar(fila)
        return fila

    def _buscar(self, clave):
        x = next((x for x in proximos(self.cliente, self.hoy, self.hoy + timedelta(days=60)) if x['clave'] == clave), None)
        if x is None:
            raise ValidationError('Ese vencimiento ya está resuelto.')
        return x

    @transaction.atomic
    def a_pagar(self, clave, importe):
        """Lo deja en «Por pagar» con el importe definitivo: desde ahí se paga, se pasa de fecha o se le adjunta el VEP."""
        self._trabar()
        x, importe = self._buscar(clave), leer_importe(importe)
        return self.cargar(dict(tipo=m.Comprobante.Tipo.PAGAR, quien=x['impuesto'], concepto=f"{x['periodo']:%m/%Y}", importe=importe, moneda='ARS', fecha=min(self.hoy, x['vence']), vence=x['vence']))

    @transaction.atomic
    def ya_esta(self, clave):
        self._trabar()
        self._buscar(clave)
        self._guardar(m.Revisado, que=QUE, clave=clave)

    @transaction.atomic
    def cargar_plan(self, datos_, envio):
        """Una deuda por cuota, todas juntas. Las que ya están, en la lista o cargadas, se saltean. Dice cuántas cargó y cuántas ya estaban."""
        self._trabar()
        nombre = ' '.join((datos_.get('plan') or '').split())
        if not nombre or len(nombre) > 120:
            raise ValidationError('Falta el nombre del plan.')
        numeros = [datos_.get(k) or '' for k in ('desde', 'cuotas')]
        if not all(x.isascii() and x.isdigit() for x in numeros) or not 1 <= int(numeros[0]) <= int(numeros[1]) <= CUOTAS_MAXIMO:
            raise ValidationError('Revisá el número de cuota y cuántas son en total.')
        primera, total = map(int, numeros)
        importe = leer_importe(datos_.get('importe'), 'de cuánto es cada cuota')
        vence = leer_dia(datos_.get('vence'), 'cuándo vence la próxima cuota', self.hoy - timedelta(days=366), self.hoy + timedelta(days=366), 'Revisá cuándo vence la próxima cuota.')
        if m.Comprobante.objects.filter(cliente=self.cliente, envio=uuid5(envio, str(primera))).exists():
            raise ValidationError('Ese plan ya se cargó.')
        ya = [(nombre_simple(d['impuesto']), Decimal(d['importe']), date.fromisoformat(d['vencimiento'])) for d in datos(self.cliente, IMPUESTOS)]
        ya += [(nombre_simple(c.quien), c.importe, c.vence) for c in comprobantes(self.cliente).filter(tipo=m.Comprobante.Tipo.PAGAR, moneda='ARS')]
        cargadas = 0
        for n in range(primera, total + 1):
            corrido = vence.month - 1 + n - primera
            anio, mes = vence.year + corrido // 12, corrido % 12 + 1
            dia = date(anio, mes, min(vence.day, monthrange(anio, mes)[1]))
            if not any(q == nombre_simple(nombre) and i == importe and abs((v - dia).days) <= CERCA for q, i, v in ya):
                self._guardar(m.Comprobante, tipo=m.Comprobante.Tipo.PAGAR, envio=uuid5(envio, str(n)), revisado=timezone.now(), quien=nombre, concepto=f'Cuota {n} de {total}', importe=importe, moneda='ARS', fecha=min(self.hoy, dia), vence=dia)
                cargadas += 1
        return cargadas, total - primera + 1 - cargadas


def leer_envio(texto):
    try:
        return UUID(texto or '')
    except ValueError:
        raise ValidationError('Volvé a abrir la pantalla.') from None
