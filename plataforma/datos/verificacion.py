"""Contrasta lo guardado sin corregirlo; la reconstrucción se descarta siempre."""
import gzip
import hashlib
import json
import zlib
from collections import defaultdict, deque
from datetime import date, timezone as zona_utc
from io import BytesIO
from uuid import uuid4

from django.db import transaction
from django.db.models import DateTimeField
from django.utils.dateparse import parse_datetime
from openpyxl import load_workbook

from datos import models as m
from datos.cargas import ARCHIVO_PROVEEDORES, BANCOS, DE_TANGO, PLANILLA, es_completa, partir_tango, seleccionar
from datos.integridad import ArchivoMemoria, fecha, pendientes, publicar, serializar
from datos.adaptadores import csv_ecommerce as csv, bancos_excel as bancos, cargas_excel as excel, planilla_excel as planilla, proveedores_json as proveedores, tango_excel as tango

MODELOS = {c._meta.model_name: c for c in (
    m.Venta, m.Movimiento, m.SaldoDiario, m.Liberacion, m.PublicidadDiaria,
    m.FlexMensual, m.PublicidadMensual, m.Cotizacion, m.Carga)}
CSV_MODELOS = {
    'ml_ventas.csv': m.Venta, 'tn_ordenes.csv': m.Venta,
    'ml_publicidad.csv': m.PublicidadDiaria, 'mp_movimientos.csv': m.Movimiento,
    'galicia_movimientos.csv': m.Movimiento, 'mp_liberaciones.csv': m.Liberacion,
    'mp_saldo.csv': m.SaldoDiario, 'galicia_saldo.csv': m.SaldoDiario,
    'dolar.csv': m.Cotizacion, 'dolar_tipos.csv': m.Cotizacion,
}


def bytes_original(original):
    try:
        contenido = gzip.decompress(original.contenido)
    except (OSError, EOFError, zlib.error):
        raise ValueError('Original ilegible.') from None
    if len(contenido) != original.tamano or hashlib.sha256(contenido).hexdigest() != original.sha256:
        raise ValueError('Tamaño o huella del original incorrectos.')
    return contenido


def fuente(dato):
    if isinstance(dato, m.Carga):
        return f"{dato.solapa} {dato.datos['empresa']}" if dato.solapa in DE_TANGO else dato.solapa
    if isinstance(dato, m.Cotizacion):
        return dato.origen
    if isinstance(dato, m.FlexMensual):
        return 'Logistica_flex'
    if isinstance(dato, m.PublicidadMensual):
        return 'Publicidad'
    return dato.fuente


def fuente_corrida(c):
    return 'Mostrador_historico' if c.parametros.get('rango') else c.fuente


def datos(cliente, bajas=False):
    resultado = []
    productos = defaultdict(list)
    for item in m.VentaItem.todos.filter(cliente=cliente).order_by('posicion').values('venta_id', *m.VentaItem.CAMPOS):
        productos[item.pop('venta_id')].append(m.VentaItem.comparable(item))
    for modelo in MODELOS.values():
        consulta = modelo.todos if bajas else modelo.objects
        consulta = consulta.filter(cliente=cliente)
        if modelo in (m.Movimiento, m.SaldoDiario, m.Liberacion):
            consulta = consulta.select_related('cuenta')
        for dato in consulta:
            dato.productos = productos[dato.pk] if modelo is m.Venta else []
            resultado.append(dato)
    return resultado


def contenido(dato):
    ignorados = {'id', 'cliente', 'clave', 'corrida', 'corrida_alta', 'corrida_cambio',
                 'corrida_baja', 'baja_en', 'base_identidad', 'orden_origen'}
    if isinstance(dato, m.Carga):
        ignorados.remove('base_identidad')
    if isinstance(dato, m.Venta) and dato.canal == 'mostrador':
        ignorados.remove('base_identidad')
        ignorados.add('id_externo')
    if isinstance(dato, m.Movimiento) and dato.fuente == 'galicia_movimientos.csv':
        ignorados.remove('orden_origen')
    valores = {f.name: getattr(dato, f.attname) for f in dato._meta.concrete_fields if f.name not in ignorados}
    if 'cuenta' in valores:
        # El nombre del banco se puede editar a mano. La moneda no: cambia lo que vale cada importe.
        valores['cuenta'] = [dato.cuenta.identificador, dato.cuenta.moneda]
    if isinstance(dato, m.Venta):
        # El orden de los productos no cambia el negocio; sí importa cuántos hay.
        valores['productos'] = sorted(json.dumps(serializar({k: v for k, v in i.items() if k != 'posicion'}),
                                                sort_keys=True) for i in dato.productos)
    return serializar(valores)


def firma(dato):
    return json.dumps(contenido(dato), sort_keys=True)


def cubre(corrida, dato):
    if fuente_corrida(corrida) != fuente(dato):
        return False
    p = corrida.parametros
    if p.get('rango'):
        return dato.base_identidad in excel.claves_rango(p['rango'])
    if es_completa(corrida.original.fuente):
        return True
    desde, hasta = p.get('desde'), p.get('hasta')
    if not desde:
        # El archivo vino vacío y se aceptó: no tendría que haber nada.
        return True
    return fecha(dato) >= date.fromisoformat(desde) and (
        p.get('confirmar_bajas') or fecha(dato) <= date.fromisoformat(hasta))


def repetir(cliente, corrida, contenido_bytes):
    """Usa los lectores habituales, pero solamente para la unidad que fue aprobada."""
    nueva = m.Corrida.objects.create(cliente=cliente, fuente=corrida.fuente,
        inicio=corrida.inicio, fin=corrida.fin, estado='ok', parametros=dict(corrida.parametros))
    filas = []
    token = pendientes.set(filas)
    libro = None
    completa = es_completa(corrida.original.fuente)
    try:
        if partir_tango(corrida.original.fuente)[0]:
            totales, errores = tango.leer_lista(cliente, corrida.fuente, contenido_bytes)
            _, existentes = seleccionar(cliente, corrida.fuente)
        elif corrida.original.fuente == PLANILLA:
            totales, errores = planilla.leer_recorte(cliente, corrida.fuente, contenido_bytes)
            _, existentes = seleccionar(cliente, corrida.fuente)
        elif corrida.original.fuente == ARCHIVO_PROVEEDORES:
            totales, errores = proveedores.leer_lista(cliente, corrida.fuente, contenido_bytes)
            _, existentes = seleccionar(cliente, corrida.fuente)
        elif corrida.fuente in BANCOS:
            totales, errores = bancos.leer_lista(cliente, corrida.fuente, contenido_bytes)
            _, existentes = seleccionar(cliente, corrida.fuente)
        elif completa:
            libro = load_workbook(BytesIO(contenido_bytes), read_only=True, data_only=True)
            rango = corrida.parametros.get('rango')
            if rango:
                totales, errores = excel.importar_rango(cliente, libro, rango)
            else:
                guardar, formatos = excel.SOLAPAS[corrida.fuente]
                totales, errores = excel.importar_solapa(cliente, libro, corrida.fuente, guardar, formatos)
            modelo, existentes = seleccionar(cliente, fuente_corrida(corrida))
            if rango:
                existentes = existentes.filter(id_externo__in=excel.claves_rango(rango))
        else:
            totales, errores = csv.importar_filas(cliente, ArchivoMemoria(corrida.fuente, contenido_bytes), nueva)
            modelo = CSV_MODELOS[corrida.fuente]
            existentes = modelo.todos.filter(cliente=cliente, **{
                'origen' if modelo is m.Cotizacion else 'fuente': corrida.fuente})
        if totales['rechazadas'] or errores:
            raise ValueError('No se pudo repetir una unidad aprobada.')
        publicar(nueva, filas, existentes, excel=completa,
                 confirmar=corrida.parametros.get('confirmar_bajas', False), omitir_freno=True)
    finally:
        pendientes.reset(token)
        if libro is not None:
            libro.close()


def valor_historial(dato, campo, valor):
    # Postgres devuelve UTC; el original puede haber llegado con hora argentina.
    # Es el mismo instante, aunque el texto guardado tenga otro huso horario.
    if campo != 'productos' and campo in {f.name for f in dato._meta.fields}:
        if isinstance(dato._meta.get_field(campo), DateTimeField) and isinstance(valor, str):
            momento = parse_datetime(valor)
            if momento is not None and momento.tzinfo is not None:
                return serializar(momento.astimezone(zona_utc.utc))
    return serializar(valor)


def revisar_historial(cliente, actuales):
    por_id = {(d._meta.model_name, d.pk): d for d in actuales}
    ultimos, bajas, errores = {}, {}, set()
    # El número sigue el orden en que se guardaron, aunque el reloj de la máquina se haya corregido.
    for cambio in m.Cambio.objects.filter(cliente=cliente).order_by('pk'):
        key = (cambio.tipo, cambio.registro)
        dato = por_id.get(key)
        if dato is None:
            errores.add(key)
            continue
        for campo in cambio.antes.keys() | cambio.despues.keys():
            clave = (*key, campo)
            if clave in ultimos and ultimos[clave] != valor_historial(dato, campo, cambio.antes.get(campo)):
                errores.add(key)
            ultimos[clave] = valor_historial(dato, campo, cambio.despues.get(campo))
        if 'baja_en' in cambio.despues:
            bajas[key] = cambio
        elif cambio.accion != 'cambio':
            errores.add(key)  # Una baja o una vuelta siempre dice la fecha.
    for (tipo, pk, campo), valor in ultimos.items():
        dato = por_id[(tipo, pk)]
        if not hasattr(dato, campo) or valor_historial(dato, campo, serializar(getattr(dato, campo))) != valor:
            errores.add((tipo, pk))
    for key, dato in por_id.items():
        baja = bajas.get(key)
        if dato.baja_en is None:
            if dato.corrida_baja_id is not None:
                errores.add(key)
        elif not (dato.corrida_baja_id and baja and baja.accion == 'baja'
                  and baja.corrida_id == dato.corrida_baja_id
                  and baja.despues.get('baja_en') == serializar(dato.baja_en)):
            errores.add(key)
    return errores


@transaction.atomic
def verificar(cliente, completo=False, anunciar=None):
    # El mismo candado que usan las cargas: nadie publica mientras miramos esta foto.
    cliente = m.Cliente.objects.select_for_update().get(pk=cliente.pk)
    lineas, mal, avisos = [], False, False
    consulta = m.Corrida.objects.filter(cliente=cliente, estado='ok', original__isnull=False,
        es_control=False).exclude(fuente='control.json').select_related('original').defer('original__contenido')
    if not completo:
        # Postgres elige las últimas. Los bytes se leen después, de a un archivo, para no llenar la memoria.
        consulta = consulta.order_by('fuente', '-inicio', '-pk').distinct('fuente')
    corridas = sorted(consulta, key=lambda c: (c.inicio, c.pk))
    lineas.append(f'Reconstrucción: {len(corridas)} unidades a repetir.')
    if anunciar:
        anunciar(lineas[-1])
    originales = m.Original.objects.filter(cliente=cliente)
    if not completo:
        control = m.Original.objects.filter(cliente=cliente, fuente='control.json').order_by('-primera_vez', '-pk').first()
        originales = originales.filter(pk__in=[c.original_id for c in corridas] + ([control.pk] if control else []))
    sanos = True
    fuentes_originales = {}
    for original in originales.iterator():
        fuentes_originales.setdefault(original.fuente, True)
        try:
            bytes_original(original)
        except ValueError:
            lineas.append(f'Original {original.pk}: no coincide.')
            sanos = False
            fuentes_originales[original.fuente] = False
    for nombre, sano in sorted(fuentes_originales.items()):
        lineas.append(f'Originales / {nombre}: ' + ('coinciden.' if sano else 'hay diferencias.'))
    lineas.append('Originales: ' + ('coinciden.' if sanos else 'hay diferencias.'))
    # De qué día es cada foto lo dice el nombre del archivo, no su contenido: se compara con el sello puesto al guardarla.
    corridas_mal = [c for c in corridas if 'sello' in c.parametros and c.parametros['sello'] != tango.sello(c)]
    for c in corridas_mal:
        lineas.append(f'Fecha de la foto / {c.fuente} (corrida {c.pk}): no coincide.')
    actuales = datos(cliente, bajas=True)
    errores = revisar_historial(cliente, actuales)
    lineas.append('Historial: ' + ('hay diferencias.' if errores else 'coincide.'))
    ejemplos = defaultdict(int)
    historial_fuentes = defaultdict(list)
    for d in actuales:
        key = (d._meta.model_name, fuente(d))
        historial_fuentes[key]
        if (d._meta.model_name, d.pk) in errores:
            historial_fuentes[key].append(d.pk)
    for (tipo, origen), ids in sorted(historial_fuentes.items()):
        lineas.append(f'Historial / {tipo} / {origen}: ' + ('hay diferencias.' if ids else 'coincide.'))
        for pk in ids[:max(0, 8 - ejemplos[origen])]:
            ejemplos[origen] += 1
            lineas.append(f'  {tipo} #{pk}: historial no coincide.')
    mal = bool(errores) or not sanos or not corridas or bool(corridas_mal)
    if not corridas:
        lineas.append('Sin unidades de negocio: no se pudo comprobar.')
    reconstruidos = []
    comparable = sanos and bool(corridas)
    if comparable:
        corrida = None
        try:
            # Incluso ante una excepción, no quedan clientes, originales ni datos de prueba.
            with transaction.atomic(), excel.sin_avisos_excel():
                provisorio = m.Cliente.objects.create(codigo='verificacion-' + uuid4().hex, nombre='Verificación')
                for corrida in corridas:
                    repetir(provisorio, corrida, bytes_original(m.Original.objects.get(pk=corrida.original_id)))
                reconstruidos = datos(provisorio)
                transaction.set_rollback(True)
        except excel.FALLAS_BASE:
            raise
        except Exception as error:
            # Decimos cuál y qué clase de error, sin el texto: puede traer datos privados.
            lineas.append(f'No se pudo repetir {corrida.fuente} (corrida {corrida.pk}): {type(error).__name__}.')
            comparable, mal = False, True
    grupos = defaultdict(lambda: [[], []])
    for lado, registros in enumerate(([d for d in actuales if d.baja_en is None], reconstruidos)):
        for d in registros:
            grupos[(d._meta.model_name, fuente(d))][lado].append(d)
    for c in corridas:
        modelo = CSV_MODELOS.get(c.fuente) or seleccionar(cliente, fuente_corrida(c))[0]
        grupos[(modelo._meta.model_name, fuente_corrida(c))]
    for (tipo, origen), (reales, copias) in sorted(grupos.items()):
        cargas = [c for c in corridas if fuente_corrida(c) == origen]
        if not cargas or not comparable:
            lineas.append(f'{tipo} / {origen}: no se pudo comprobar.')
            mal = True
            continue
        por_firma = defaultdict(deque)
        for d in copias:
            por_firma[firma(d)].append(d)
        iguales, fuera, sin_original, diferencias = 0, 0, 0, []
        for d in reales:
            candidatos = por_firma[firma(d)]
            if candidatos:
                candidatos.popleft()
                iguales += 1
            elif any(cubre(c, d) for c in cargas):
                diferencias.append(d)
            elif not completo:
                fuera += 1
            elif d.corrida_alta_id is None:
                sin_original += 1
            else:
                diferencias.append(d)
        faltantes = [d for cola in por_firma.values() for d in cola]
        posteriores_mal = False
        # También en el completo: es la única forma de ver que falta una fila vieja, sin original.
        if not es_completa(cargas[-1].original.fuente):
            ultima = cargas[-1]
            hasta = ultima.parametros.get('hasta')
            if hasta:
                posteriores_mal = sum(fecha(d) > date.fromisoformat(hasta) for d in reales) != ultima.posteriores
        rojo = bool(diferencias or faltantes or posteriores_mal)
        mal |= rojo
        avisos |= bool(fuera or sin_original)
        lineas.append(f'{tipo} / {origen}: {iguales} coinciden; {len(diferencias) + len(faltantes)} no coinciden; '
                      f'{fuera} fuera de lo cubierto; {sin_original} sin original que lo respalde.'
                      + (' Posteriores: no coincide.' if posteriores_mal else ''))
        for d in diferencias[:max(0, 8 - ejemplos[origen])]:
            ejemplos[origen] += 1
            campos = ''
            # Solo ponemos campos si el número del origen identifica una pareja sin dudas.
            externo = getattr(d, 'id_externo', None) or getattr(d, 'publicacion', None)
            if externo and not (isinstance(d, m.Venta) and d.canal == 'mostrador'):
                def mismo(x):
                    return (getattr(x, 'id_externo', None) or getattr(x, 'publicacion', None)) == externo
                parejas = [x for x in copias if mismo(x)]
                if len(parejas) == 1 and sum(mismo(x) for x in reales) == 1:
                    a, b = contenido(d), contenido(parejas[0])
                    campos = ' Campos: ' + ', '.join(k for k in a if a[k] != b[k]) + '.'
            lineas.append(f'  {tipo} #{d.pk}: no coincide.' + campos)
        if faltantes and ejemplos[origen] < 8:
            ejemplos[origen] += 1
            lineas.append(f'  {tipo}: faltan registros en la base (sin número interno real).')
    lineas.append('Hay diferencias' if mal else 'Coincide, con avisos' if avisos else 'Todo coincide')
    return not mal, lineas
