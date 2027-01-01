"""Lo que se cargó a mano en una plataforma, para llevarlo a otra: lo que no sale de ningún archivo del cliente.

Viaja en un solo archivo y solo suma: lo que del otro lado ya está, queda como estaba. No lleva quién lo cargó: los usuarios de un lado no son
los del otro. Los archivos de ARCA se vuelven a leer al llegar, con los mismos controles que al subirlos.
"""
import base64
import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from . import cobranza, iva, memoria, models as m
from .adaptadores.saldos_banco import ARCHIVO as LECTURAS, FUENTE as BANCOS

FORMATO = 1
# De cada cosa, qué se lleva y qué la distingue: con eso igual, es la misma y no se carga otra vez.
LISTAS = {
    'parametros': (m.ParametroCliente, ('nombre', 'valor'), ('nombre',)),
    'vencimientos': (m.Vencimiento, ('creado', 'cuenta', 'linea', 'dia', 'figuraba'), ('creado', 'cuenta', 'linea')),
    'clasificaciones': (m.Clasificacion, ('creado', 'clave', 'entra', 'texto', 'cuenta'), ('clave', 'entra')),
    'iva': (m.IvaMes, ('creado', 'mes', 'importacion', 'a_cuenta'), ('mes',)),
}
# Otras cosas que se cargan a mano y todavía no viajan: si hay alguna, se avisa en vez de dejarla en silencio.
NO_VIAJAN = (m.Comprobante, m.Compra, m.Gasto, m.Marca, m.Adjunto, m.Extracto, m.Factura, m.Emisor, m.CuentaContable, m.FechaImpuesto, m.IngresosBrutosMes, m.Presupuesto, m.Revisado)


def juntar(cliente):
    """(lo que viaja, los nombres de lo que queda)."""
    sale = {'formato': FORMATO, 'cliente': cliente.codigo}
    for nombre, (modelo, campos, _) in LISTAS.items():
        sale[nombre] = list(modelo.objects.filter(cliente=cliente).order_by('pk').values(*campos))
    sale['libros'] = [dict(creado=x.creado, nombre=x.nombre, contenido=base64.b64encode(bytes(x.contenido)).decode()) for x in iva.vigentes(cliente)]
    sale['lecturas'] = memoria.leer_propio(cliente, BANCOS, LECTURAS)
    sale['pagadas'] = cobranza.pagadas(cliente)
    return json.dumps(sale, default=lambda v: v.isoformat() if hasattr(v, 'isoformat') else str(v), ensure_ascii=False), \
        [x._meta.model_name for x in NO_VIAJAN if x.objects.filter(cliente=cliente).exists()]


def _sumar(cliente, modelo, campos, distingue, filas):
    nuevas = 0
    for fila in filas:
        if set(fila) != set(campos):
            raise ValueError
        dato = modelo(cliente=cliente, **{c: modelo._meta.get_field(c).to_python(v) for c, v in fila.items()})
        if modelo.objects.filter(cliente=cliente, **{c: getattr(dato, c) for c in distingue}).exists():
            continue
        dato.full_clean(exclude=['creado_por', *(c for c in campos if getattr(dato, c) is None and modelo._meta.get_field(c).null)])
        dato.save()
        nuevas += 1
    return nuevas


def _sumar_libros(cliente, libros):
    nuevos = 0
    for libro in libros:
        contenido = base64.b64decode(libro['contenido'], validate=True)
        huella = hashlib.sha256(contenido).hexdigest()
        estan = iva.vigentes(cliente)
        if estan.filter(sha256=huella).exists():
            continue
        _, leido = iva.leer(ContentFile(contenido, name=libro['nombre']))
        cuits = set(estan.exclude(cuit='').values_list('cuit', flat=True))
        if leido['cuit'] and cuits and leido['cuit'] not in cuits:
            raise ValidationError('Un archivo de ARCA es de otra empresa.')
        desde, hasta = iva.periodo(leido)
        dato = m.LibroArca(cliente=cliente, creado=m.LibroArca._meta.get_field('creado').to_python(libro['creado']), lado=leido['lado'], nombre=iva.limpiar_nombre(libro['nombre'], 'arca'),
                           sha256=huella, contenido=contenido, cuit=leido['cuit'], desde=desde, hasta=hasta, datos=leido['datos'])
        dato.save()
        nuevos += 1
    return nuevos


def _sumar_lecturas(cliente, lecturas):
    """Lo que cada banco dejaba usar, día por día. Un día que ya está no se toca."""
    if not lecturas:
        return 0
    guardado = memoria.leer_propio(cliente, BANCOS, LECTURAS) or dict(visto=0, cuentas={})
    hoy, nuevas = timezone.localdate(), 0
    for cuenta, dias in lecturas['cuentas'].items():
        if not re.fullmatch(r'\w{1,20} \w{1,40}', cuenta):
            raise ValueError
        for dia, da in dias.items():
            if date.fromisoformat(dia) > hoy + timedelta(days=1) or not Decimal(da).is_finite():
                raise ValueError
            if dia not in guardado['cuentas'].setdefault(cuenta, {}):
                guardado['cuentas'][cuenta][dia] = str(Decimal(da))
                nuevas += 1
    memoria.guardar_propio(cliente, BANCOS, LECTURAS, guardado)
    return nuevas


def _sumar_pagadas(cliente, pagadas):
    """Cuánto tardó en pagar cada uno. Se trae una sola vez: lo que se pague después ya se ve acá, y traerlo de nuevo lo contaría dos veces."""
    if not pagadas or memoria.leer_propio(cliente, *cobranza.HISTORIA):
        return 0
    if not all(isinstance(quien, str) and all(type(d) is int and abs(d) < 20000 for d in dias) for quien, dias in pagadas.items()):
        raise ValueError
    memoria.guardar_propio(cliente, *cobranza.HISTORIA, pagadas)
    return sum(map(len, pagadas.values()))


@transaction.atomic
def sumar(cliente, contenido):
    """Entra todo o nada. Devuelve {qué: cuántos nuevos}."""
    try:
        viene = json.loads(contenido)
        if viene['formato'] != FORMATO or viene['cliente'] != cliente.codigo:
            raise ValidationError('El archivo es de otro cliente o de otra versión.')
        m.Cliente.objects.select_for_update().get(pk=cliente.pk)
        nuevos = {nombre: _sumar(cliente, *forma, viene[nombre]) for nombre, forma in LISTAS.items()}
        return nuevos | {'libros': _sumar_libros(cliente, viene['libros']), 'lecturas': _sumar_lecturas(cliente, viene['lecturas']),
                         'pagadas': _sumar_pagadas(cliente, viene['pagadas'])}
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError):
        raise ValidationError('El archivo de lo cargado a mano no tiene la forma esperada.') from None
