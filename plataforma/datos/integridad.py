"""Publica una unidad completa y conserva cómo llegó y qué cambió."""
import gzip
import hashlib
import io
import json
from collections import Counter, defaultdict, deque
from contextvars import ContextVar
from datetime import datetime
from uuid import uuid4

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone
from datos import models as m

LIMITE_BAJAS_CSV = 5
PORCENTAJE_BAJAS_CSV = .05
LIMITE_BAJAS_EXCEL = 3
PORCENTAJE_BAJAS_EXCEL = .25
REEMPLAZO_TOTAL = 3  # De acá para arriba, que no quede ni una de las filas anteriores no es normal.
pendientes = ContextVar('pendientes', default=None)


class ArchivoMemoria:
    def __init__(self, nombre, contenido):
        self.name, self.contenido = nombre, contenido

    def read_bytes(self):
        return self.contenido

    def open(self, **opciones):
        return io.StringIO(self.contenido.decode(opciones.get('encoding', 'utf-8')), newline=opciones.get('newline'))


def original(cliente, fuente, contenido):
    return m.Original.objects.get_or_create(
        cliente=cliente, fuente=fuente, sha256=hashlib.sha256(contenido).hexdigest(),
        defaults={'tamano': len(contenido), 'contenido': gzip.compress(contenido, mtime=0)},
    )[0]


def serializar(valor):
    return json.loads(json.dumps(valor, cls=DjangoJSONEncoder))


def anotar(dato, corrida, accion, antes, despues):
    campos = {c for c in antes.keys() | despues.keys() if antes.get(c) != despues.get(c)}
    if campos:
        if isinstance(dato, m.Carga):
            campos.add('datos')
            antes.setdefault('datos', dato.datos)
            despues.setdefault('datos', dato.datos)
        m.Cambio.objects.bulk_create([m.Cambio(cliente_id=dato.cliente_id, corrida=corrida,
            tipo=dato._meta.model_name, registro=dato.pk, accion=accion,
            antes=serializar({c: antes.get(c) for c in campos}),
            despues=serializar({c: despues.get(c) for c in campos}))])


def base(dato):
    if isinstance(dato, m.Carga):
        return (dato.solapa, dato.base_identidad), True
    if isinstance(dato, m.Movimiento):
        if dato.fuente == 'galicia_movimientos.csv':
            return (dato.fecha, dato.monto, dato.saldo, dato.descripcion, dato.referencia), False
        return (dato.id_externo, dato.descripcion), bool(dato.id_externo)
    if isinstance(dato, m.Liberacion):
        return (dato.id_externo, dato.descripcion, dato.instante), bool(dato.id_externo)
    if isinstance(dato, m.FlexMensual):
        return (dato.periodo, dato.proveedor.casefold(), dato.fecha_factura), True
    if isinstance(dato, m.PublicidadMensual):
        return (dato.periodo, dato.plataforma.casefold(), dato.fuente.casefold()), True
    if isinstance(dato, m.Venta):
        return (dato.fuente, dato.tienda, dato.base_identidad or dato.id_externo), True
    if isinstance(dato, m.Cotizacion):
        return (dato.origen, dato.fecha, dato.tipo, dato.moneda_base, dato.moneda), True
    if isinstance(dato, m.PublicidadDiaria):
        return (dato.fuente, dato.tienda, dato.fecha, dato.publicacion), True
    return (dato.fuente, dato.cuenta_id, dato.fecha), True


def identidad_variable(dato):
    """La fuente no trae un número único: la clave la pone la plataforma."""
    return hasattr(dato, 'clave') or (isinstance(dato, m.Venta) and dato.fuente == 'Ventas_mostrador')


def unico(dato):
    """La clave la pone la plataforma, pero la fuente dice cuál es cuál: si vuelve con otra fecha, es la misma fila corregida."""
    from .cargas import TODOS
    return isinstance(dato, m.Carga) and TODOS[dato.solapa][2]


def de_comprobante(dato):
    """Los renglones de un comprobante no traen número propio, pero se sabe de qué comprobante son: si vuelven distintos, son los mismos corregidos."""
    from .cargas import VENTAS_TANGO
    return isinstance(dato, m.Carga) and dato.solapa in VENTAS_TANGO


def comprobante(dato):
    return tuple(dato.datos.get(c) for c in ('empresa', 'tipo', 'comprobante')) if de_comprobante(dato) else None


def parecido(dato):
    return [str(dato.datos.get(c)) for c in ('total', 'bonificado', 'cantidad')], dato.pk or 0


def fecha(dato):
    valor = getattr(dato, 'periodo', None) or dato.fecha
    if isinstance(dato, m.Movimiento) and dato.fuente == 'mp_movimientos.csv':
        valor = dato.fecha_acreditacion or valor
    return timezone.localdate(valor) if isinstance(valor, datetime) else valor


def publicar(corrida, filas, existentes, *, excel=False, confirmar=False, solo_validar=False, omitir_freno=False, limites=None):
    existentes = list(existentes)
    vigentes = [d for d in existentes if d.baja_en is None]
    # Un comprobante viene entero: si está en el archivo, lo que había de él se reemplaza aunque antes tuviera otra fecha.
    en_archivo = {comprobante(modelo(**clave, **valores)) for modelo, clave, valores, _, _ in filas} - {None}
    fechas = [fecha(modelo(**clave, **valores)) for modelo, clave, valores, _, _ in filas]
    fechas = [f for f in fechas if f is not None]
    desde, hasta = (min(fechas), max(fechas)) if fechas else (None, None)
    # Una fila de antes o de después de lo que cubre el archivo no se usa para corregir otra parecida.
    # La excepción es la que tiene un número único de verdad (una venta, el saldo de un día): si vuelve
    # con otra fecha, es la misma.
    elegibles = [d for d in existentes
                 if excel or desde is None or not identidad_variable(d) or unico(d) or desde <= fecha(d) <= hasta or comprobante(d) in en_archivo]
    productos = defaultdict(list)
    ventas = [d.pk for d in elegibles if isinstance(d, m.Venta)]
    if ventas:
        for item in m.VentaItem.todos.filter(venta_id__in=ventas).order_by('posicion').values('venta_id', *m.VentaItem.CAMPOS):
            productos[item.pop('venta_id')].append(m.VentaItem.comparable(item))
    legacy = {d.id_externo: d for d in existentes if isinstance(d, m.Venta) and not d.base_identidad}
    claves_existentes = {d.id_externo for d in existentes if isinstance(d, m.Venta)}
    grupos = defaultdict(list)
    nuevos = defaultdict(list)
    for dato in elegibles:
        grupos[base(dato)[0]].append(dato)
    for modelo, clave, valores, items, peso in filas:
        dato = modelo(**clave, **valores)
        nuevos[base(dato)[0]].append((dato, clave, valores, items, peso))
    usados, parejas = set(), []
    for grupo, entradas in nuevos.items():
        anteriores = grupos[grupo]
        dato_grupo = entradas[0][0]
        if (isinstance(dato_grupo, m.Venta) and dato_grupo.fuente == 'Ventas_mostrador'
                and legacy):
            # La primera carga reconoce también las claves numeradas del importador anterior.
            numero = 1
            while True:
                clave_vieja = hashlib.sha256(json.dumps((dato_grupo.base_identidad, numero),
                    ensure_ascii=False).encode()).hexdigest()
                if clave_vieja not in claves_existentes:
                    break
                if clave_vieja in legacy:
                    anteriores.append(legacy[clave_vieja])
                numero += 1
        ignorados = {'orden_origen', 'corrida', 'base_identidad'}
        if isinstance(dato_grupo, m.Liberacion):
            ignorados.add('saldo')
        campos = sorted(set(entradas[0][2]) - ignorados)
        def congelar(valor):
            if isinstance(valor, list):
                return tuple(congelar(v) for v in valor)
            if isinstance(valor, dict):
                return tuple(sorted((k, congelar(v)) for k, v in valor.items()))
            return valor
        def firma(dato):
            return tuple(congelar(getattr(dato, c)) for c in campos)
        por_contenido = defaultdict(deque)
        por_clave = {}
        campos_clave = tuple(entradas[0][1])
        for viejo in sorted(anteriores, key=lambda d: (d.baja_en is not None, d.pk)):
            por_contenido[firma(viejo)].append(viejo)
            por_clave[tuple(getattr(viejo, viejo._meta.get_field(c).attname) for c in campos_clave)] = viejo
        vigentes_grupo = [d for d in anteriores if d.baja_en is None]
        corregidos = {}
        if de_comprobante(dato_grupo):
            # Primero los que volvieron iguales; los que cambiaron se corresponden de a uno, sin dar de baja y de alta la factura entera.
            iguales, quedan = {f: list(cola) for f, cola in por_contenido.items()}, []
            for n, (dato, *_) in enumerate(entradas):
                if iguales.get(firma(dato)):
                    iguales[firma(dato)].pop(0)
                else:
                    quedan.append(n)
            libres = sorted((d for cola in iguales.values() for d in cola if d.baja_en is None), key=parecido)
            corregidos = dict(zip(sorted(quedan, key=lambda n: (parecido(entradas[n][0])[0], n)), libres))
        for n, (dato, clave, valores, items, peso) in enumerate(entradas):
            variable = identidad_variable(dato)
            cola = por_contenido[firma(dato)]
            while cola and cola[0].pk in usados:
                cola.popleft()
            # Una corrección de una carga única debe seguir la vigente, aunque vuelva a un valor viejo.
            anterior = (vigentes_grupo[0] if isinstance(dato, m.Carga)
                        and len(entradas) == len(vigentes_grupo) == 1
                        else cola.popleft() if cola else None)
            if anterior is None and not variable:
                anterior = por_clave.get(tuple(getattr(v, "pk", v) for v in clave.values()))
            if anterior is None and variable and base(dato)[1] and len(entradas) == len(vigentes_grupo) == 1:
                anterior = vigentes_grupo[0]
            anterior = anterior or corregidos.get(n)
            if anterior:
                usados.add(anterior.pk)
            elif variable:
                campo = 'clave' if 'clave' in clave else 'id_externo'
                clave[campo] = uuid4().hex
            parejas.append((anterior, type(dato), clave, valores, items, peso))
    cubiertos = [d for d in vigentes if excel or desde and (desde <= fecha(d) <= hasta or comprobante(d) in en_archivo)]
    posteriores = [d for d in vigentes if hasta and fecha(d) > hasta and d.pk not in usados and comprobante(d) not in en_archivo] if not excel else []
    alcance = ([d for d in vigentes if excel or desde is None or fecha(d) >= desde or comprobante(d) in en_archivo]
               if confirmar else cubiertos)
    bajas = [d for d in alcance if d.pk not in usados]
    # Cada fuente puede traer su propio tope: en una lista de pendientes, que algo desaparezca es lo normal.
    minimo, porcentaje = limites or ((LIMITE_BAJAS_EXCEL, PORCENTAJE_BAJAS_EXCEL) if excel else (LIMITE_BAJAS_CSV, PORCENTAJE_BAJAS_CSV))
    limite = max(minimo, len(cubiertos) * porcentaje)
    corrida.parametros.update(confirmar_bajas=confirmar, desde=str(desde) if desde else None, hasta=str(hasta) if hasta else None)
    motivo = ''
    if vigentes and not confirmar:
        if not filas:
            motivo = 'La unidad vino vacía'
        elif not excel and desde > max(fecha(d) for d in vigentes):
            motivo = 'El archivo empieza después del último dato vigente'
        elif len(bajas) > limite:
            motivo = 'Las bajas superan el límite'
        elif excel and len(bajas) == len(cubiertos) >= REEMPLAZO_TOTAL:
            # Puede ser la lista de otra empresa, o de otra cosa, con la misma cantidad de filas.
            motivo = 'Las bajas son todo lo que había'
    if motivo and not omitir_freno:
        # La confirmación debe apuntar al freno real, no a un archivo compañero.
        corrida.parametros['rechazo_por_bajas'] = True
        # Al confirmar se van también las que siguen después de lo último que trae el archivo: hay que saberlo antes.
        despues = f', más {len(posteriores)} posteriores a lo último del archivo' if posteriores else ''
        raise ValueError(f'{motivo}: {len(bajas) or len(vigentes)} filas{despues}; confirmar solo si corresponde.')
    if solo_validar:
        return
    totales = Counter()
    for anterior, modelo, clave, valores, items, peso in parejas:
        productos_cambiaron = anterior is None
        if anterior is None:
            dato = modelo.objects.create(**clave, **valores, corrida_alta=corrida, corrida_cambio=corrida)
            estado = 'nuevas'
        else:
            dato = anterior
            antes = {c: getattr(dato, c) for c in valores if c not in ('corrida', 'orden_origen', 'base_identidad')}
            despues = {c: v for c, v in valores.items() if c not in ('corrida', 'orden_origen', 'base_identidad')}
            if items is not None:
                antes['productos'] = productos[dato.pk]
                despues['productos'] = items
                productos_cambiaron = antes['productos'] != items
            reactivar = dato.baja_en is not None
            if reactivar:
                antes['baja_en'], despues['baja_en'] = dato.baja_en, None
            cambio = antes != despues
            estado = 'actualizadas' if cambio else 'repetidas'
            guardar = cambio or any(getattr(dato, c) != v for c, v in valores.items() if c != 'corrida')
            for c, v in valores.items():
                if c != 'corrida' or cambio:
                    setattr(dato, c, v)
            if cambio:
                anotar(dato, corrida, 'reactivacion' if reactivar else 'cambio', antes, despues)
                dato.corrida_cambio = corrida
            dato.baja_en = dato.corrida_baja = None
            if guardar:
                # Los vínculos siguen protegidos por Postgres; no releemos cada relación.
                modelo.todos.filter(pk=dato.pk).update(**{
                    f.attname: getattr(dato, f.attname) for f in dato._meta.concrete_fields if not f.primary_key})
        if items is not None and productos_cambiaron:
            m.VentaItem.todos.filter(venta=dato).delete()
            m.VentaItem.objects.bulk_create(m.VentaItem(cliente_id=dato.cliente_id, venta=dato, **i) for i in items)
        totales[estado] += peso
    for dato in bajas:
        momento = timezone.now()
        anotar(dato, corrida, 'baja', {'baja_en': None}, {'baja_en': momento})
        dato.baja_en, dato.corrida_baja, dato.corrida_cambio = momento, corrida, corrida
        type(dato).todos.filter(pk=dato.pk).update(
            baja_en=momento, corrida_baja=corrida, corrida_cambio=corrida)
    totales['bajas'] = len(bajas)
    corrida.posteriores = len(posteriores) if not confirmar else 0
    return totales
