"""Ingresos Brutos de cada mes: cuánto toca en cada provincia, con los porcentajes que da el contador.

Ventas sin IVA × la parte de esa provincia × su alícuota − lo que ya retuvieron − lo que quedó a favor.
Cada provincia va por su lado: lo que sobra en una no paga lo de otra, pasa al mes siguiente de la misma.
"""
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import models as m
from .gestion import Gestion, leer_importe
from .iva import VENTAS, signo, siguiente
from .resumen_mes import repartir
from .ventas import LISTA, tiene_tango_ventas, total_de_la_base

CERO, CIEN, CENTAVO = Decimal(0), Decimal(100), Decimal('0.01')
JUSTO = Decimal('0.02')  # Los coeficientes vienen redondeados: la suma puede no dar 100 clavado.
ALICUOTA_MAXIMA = 20
PROVINCIAS = ('Buenos Aires', 'Ciudad de Buenos Aires', 'Catamarca', 'Chaco', 'Chubut', 'Córdoba', 'Corrientes', 'Entre Ríos', 'Formosa', 'Jujuy', 'La Pampa', 'La Rioja', 'Mendoza', 'Misiones',
              'Neuquén', 'Río Negro', 'Salta', 'San Juan', 'San Luis', 'Santa Cruz', 'Santa Fe', 'Santiago del Estero', 'Tierra del Fuego', 'Tucumán')
SIN_IVA_A_LA_VISTA = range(6, 9)  # Las B pueden venir sin el IVA aparte: ahí no se sabe cuánto fue la venta.


def a_centavos(v):
    return v.quantize(CENTAVO, ROUND_HALF_UP)


def vendido(cliente, libros, mes):
    """(ventas del mes sin IVA, si es seguro). Sale de ARCA; si no, de Tango cuando hay una sola empresa. None si no se sabe."""
    if suyas := libros.del_mes(VENTAS, mes):
        # Los archivos que se subieron antes de la tarea 208 no dicen cuánto fue de otros tributos.
        raro = lambda x: x['tipo'] in SIN_IVA_A_LA_VISTA and not x['iva'] and not x['neto'] or x['otros'] is None and x['neto'] + x['iva'] != x['total']
        seguro = libros.entero(VENTAS, mes) and not any(map(raro, suyas))
        return sum(((x['total'] - x['iva'] - (x['otros'] or CERO)) * signo(x['tipo']) for x in suyas), CERO), seguro
    if tiene_tango_ventas(cliente):
        del_mes = m.Carga.objects.filter(cliente=cliente, solapa=LISTA, fecha__gte=mes, fecha__lt=siguiente(mes))
        # Con varias empresas no se sabe cuál declara: se escribe a mano.
        if del_mes.exists() and m.Carga.objects.filter(cliente=cliente, solapa=LISTA).order_by().values('datos__empresa').distinct().count() == 1:
            return total_de_la_base(cliente, mes, siguiente(mes) - date.resolution), timezone.localdate() >= siguiente(mes)
    return None, False


def cuentas(cliente, libros, hasta):
    """La cuenta del mes pedido. Arranca en el primer mes con porcentajes y pasa de un mes al otro lo que sobra en cada provincia."""
    guardados = {x.mes: x for x in m.IngresosBrutosMes.objects.filter(cliente=cliente, mes__lte=hasta)}
    con_porcentajes = [x for x, f in guardados.items() if f.provincias]
    mes, vigentes, sobro, r = min(con_porcentajes, default=hasta), [], {}, None
    while mes <= hasta:
        fila = guardados.get(mes)
        vigentes = fila.provincias if fila and fila.provincias else vigentes
        r = cuenta_del_mes(cliente, libros, mes, vigentes, fila, sobro)
        # Sin las ventas de un mes no se sabe qué sobró. Una provincia que ese mes no está conserva lo suyo.
        sobro.update({x['provincia']: (x['a_favor'] if r['ventas'] is not None else None, x['firme']) for x in r['filas']})
        mes = siguiente(mes)
    return r


def cuenta_del_mes(cliente, libros, mes, vigentes, fila, sobro):
    ventas, seguro = vendido(cliente, libros, mes)
    a_mano = fila.ventas if fila else None
    if a_mano is not None:
        ventas, seguro = a_mano, True
    seguro = seguro and ventas >= 0  # Más notas de crédito que ventas: lo ve el contador.
    cargado, filas = fila.cargado if fila else {}, []
    # Los coeficientes vienen redondeados: se reparte en proporción, así no queda nada afuera.
    bases = repartir(a_centavos(max(ventas or CERO, CERO)), [Decimal(p['reparto']) for p in vigentes]) if vigentes else []
    for p, base in zip(vigentes, bases):
        nombre, puesto = p['provincia'], cargado.get(p['provincia'], {})
        escrito = puesto.get('antes')
        antes, firme = (Decimal(escrito), True) if escrito is not None else sobro.get(nombre, (None, False))
        retenido, reparto, alicuota = Decimal(puesto.get('retenido', 0)), Decimal(p['reparto']), Decimal(p['alicuota'])
        impuesto = a_centavos(base * alicuota / CIEN)
        queda = impuesto - retenido - (antes or CERO)
        filas.append(dict(provincia=nombre, reparto=reparto, alicuota=alicuota, base=base, impuesto=impuesto, retenido=retenido, antes=antes, antes_escrito=escrito is not None, firme=firme and seguro,
                          pagar=max(queda, CERO), a_favor=max(-queda, CERO)))
    suma = lambda campo: sum((x[campo] for x in filas), CERO)
    return dict(mes=mes, ventas=ventas, seguro=seguro, ventas_a_mano=a_mano, filas=filas, impuesto=suma('impuesto'), retenido=suma('retenido'), pagar=suma('pagar'), a_favor=suma('a_favor'),
                # De dónde arranca: sin saber qué venía a favor, la cuenta puede dar de más.
                completo=bool(filas) and all(x['firme'] for x in filas))


# --- Guardar ---------------------------------------------------------------------------------

def leer_porcentaje(texto, que, tope):
    limpio = (texto or '').replace('%', '').replace(' ', '').replace(',', '.')
    if not re.fullmatch(r'\d{1,3}(\.\d{1,4})?', limpio, re.ASCII) or not 0 <= Decimal(limpio) <= tope:
        raise ValidationError(f'Revisá {que}. Escribilo así: 3,5')
    return Decimal(limpio)


def leer_plata(texto, que):
    """Vacío es «no se escribió nada»; cero es cero."""
    texto = (texto or '').strip()
    if not texto:
        return None
    return CERO if re.fullmatch(r'(\$\s*)?0+([.,]0+)?', texto) else leer_importe(texto, que)


def leer_filas(columnas):
    """Las provincias del formulario. Un renglón sin provincia se saltea: así se saca una."""
    provincias, cargado = [], {}
    for nombre, reparto, alicuota, retenido, antes in columnas:
        if not nombre:
            continue
        if nombre not in PROVINCIAS:
            raise ValidationError('No se reconoce una provincia.')
        if any(p['provincia'] == nombre for p in provincias):
            raise ValidationError(f'{nombre} está dos veces.')
        provincias.append(dict(provincia=nombre, reparto=str(leer_porcentaje(reparto, f'qué parte de las ventas va a {nombre}', CIEN)), alicuota=str(leer_porcentaje(alicuota, f'la alícuota de {nombre}', ALICUOTA_MAXIMA))))
        puesto = dict(retenido=leer_plata(retenido, f'lo retenido en {nombre}'), antes=leer_plata(antes, f'lo que había a favor en {nombre}'))
        if puesto := {k: str(v) for k, v in puesto.items() if v is not None}:
            cargado[nombre] = puesto
    if not provincias:
        raise ValidationError('Elegí al menos una provincia.')
    total = sum(Decimal(p['reparto']) for p in provincias)
    if abs(total - CIEN) > JUSTO:
        raise ValidationError(f"Las partes suman {str(total.normalize() if total % 1 else total.quantize(Decimal(1))).replace('.', ',')} %. Tienen que dar 100 %.")
    return provincias, cargado


class CargadorIngresosBrutos(Gestion):
    @transaction.atomic
    def guardar(self, mes, columnas, ventas, vigentes):
        """`vigentes`: los porcentajes que ya valían ese mes. Si no cambiaron, no se guardan de nuevo: así una corrección de antes sigue llegando a este mes."""
        provincias, cargado = leer_filas(columnas)
        ventas = leer_plata(ventas, 'las ventas del mes')
        self._trabar()
        fila = m.IngresosBrutosMes.objects.filter(cliente=self.cliente, mes=mes).first()
        igual = lambda a, b: [(x['provincia'], Decimal(x['reparto']), Decimal(x['alicuota'])) for x in a] == [(x['provincia'], Decimal(x['reparto']), Decimal(x['alicuota'])) for x in b]
        if not (fila and fila.provincias) and igual(provincias, vigentes):
            provincias = []
        if fila is None:
            return self._guardar(m.IngresosBrutosMes, mes=mes, provincias=provincias, ventas=ventas, cargado=cargado) if provincias or cargado or ventas is not None else None
        if (fila.provincias, fila.ventas, fila.cargado) != (provincias, ventas, cargado):
            fila.provincias, fila.ventas, fila.cargado = provincias, ventas, cargado
            return self.acceso.guardar(fila)
