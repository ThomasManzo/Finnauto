"""Cambios legibles, buscando las referencias en bloque incluso si se dieron de baja."""
from collections import defaultdict
from django.utils.html import format_html
from . import models as m
from .cargas import BANCOS, DE_TANGO
from .tablas import CATALOGO, TABLAS, ZONA, titulo, mostrar, valor


def consulta_historial(acceso, codigo, parametros):
    q = acceso.consulta_interna(m.Cambio, codigo)
    tabla = parametros.get('tabla', '')
    registro = parametros.get('registro', '')
    if registro and not tabla:
        raise ValueError('Para buscar un registro, elegí también su tabla.')
    if tabla:
        if tabla not in TABLAS:
            raise ValueError('Elegí una tabla de la lista.')
        t = TABLAS[tabla]
        if t.modelo is m.VentaItem:
            t = TABLAS['ventas']
        registros = t.consulta(acceso, codigo, bajas=True)
        if registro:
            try:
                numero = int(registro)
                if not 0 < numero <= 9223372036854775807:
                    raise ValueError
            except ValueError:
                raise ValueError('El número de registro no es válido.') from None
            registros = registros.filter(pk=numero)
        q = q.filter(tipo=t.modelo._meta.model_name, registro__in=registros.values('pk'))
    return q.select_related('corrida')


def legible(datos, campo, tipo):
    dato = datos.get(campo)
    if dato is not None and tipo in ('f', 'h', 'n', 'p'):
        # El historial guarda fechas y números como texto: se muestran igual que en las tablas.
        return mostrar(valor(datos, campo, tipo), tipo)
    if isinstance(dato, list):
        return '; '.join(', '.join(f'{titulo(k)}: {v}' for k, v in item.items()
                         if k in {'sku', 'titulo', 'unidades', 'precio_unitario', 'moneda', 'estado'})
                         if isinstance(item, dict) else str(item) for item in dato) or 'Sin productos'
    return mostrar(dato, 'b' if isinstance(dato, bool) else 't')


def ubicar(fila, t):
    """De qué cuenta y de qué día es la fila: sin eso, un saldo corregido no dice cuál fue."""
    partes = []
    cuenta = getattr(fila, 'cuenta', None)
    if cuenta:
        # El identificador se suma solo si dice algo más que el nombre del banco.
        repetido = cuenta.identificador.replace('-', '') == cuenta.entidad.lower().replace(' ', '')
        partes.append(cuenta.entidad if repetido else f'{cuenta.entidad} ({cuenta.identificador})')
    if t.fecha:
        tipo = next((tipo for c, _, tipo in t.columnas if c == t.fecha), 'f')
        dia = valor(fila, t.fecha, tipo)
        if dia:
            partes.append(mostrar(dia, 'f' if tipo == 'h' else tipo))
    return partes


def presentar(cambios, acceso, codigo):
    ids = defaultdict(set)
    for cambio in cambios:
        ids[cambio.tipo].add(cambio.registro)
    referencias = {}
    modelos = {t.modelo._meta.model_name: t.modelo for t in CATALOGO}
    for tipo, numeros in ids.items():
        if tipo in modelos:
            q = acceso.consulta_interna(modelos[tipo], codigo, incluir_bajas=True).filter(pk__in=numeros)
            if issubclass(modelos[tipo], m.DatoCuenta):
                q = q.select_related('cuenta')
            referencias[tipo] = {r.pk: r for r in q}
    resultado = []
    for cambio in cambios:
        fila = referencias.get(cambio.tipo, {}).get(cambio.registro)
        t = next((t for t in CATALOGO if t.modelo._meta.model_name == cambio.tipo
                  and all(getattr(fila, k, None) == v for k, v in t.propio.items())), None)
        if fila is None or t is None:
            continue
        datos = fila.datos if isinstance(fila, m.Carga) else vars(fila)
        identificacion = next((datos.get(c) for c in ('sku', 'concepto', 'contenedor', 'id_externo',
            'descripcion', 'producto', 'proveedor', 'plataforma', 'parametro', 'publicacion') if datos.get(c)), '')
        if isinstance(fila, m.Venta) and fila.canal == m.Venta.Canal.MOSTRADOR:
            identificacion = format_html('{} · <span class="plata">{}</span>', f'{fila.fecha.astimezone(ZONA):%d/%m/%Y}', mostrar(fila.total, 'n', fila.moneda))
        else:
            if isinstance(fila, m.Cotizacion):
                identificacion = f'Dólar {fila.get_tipo_display()}'
            if isinstance(fila, m.Carga) and fila.solapa in DE_TANGO:
                quien = datos.get('cliente') or datos.get('proveedor')
                numero = datos.get('comprobante') or datos.get('numero') and f"Cheque {datos['numero']}"
                identificacion = ' · '.join(str(p) for p in (quien, numero, f"Empresa {datos['empresa']}") if p)
            if isinstance(fila, m.Carga) and (fila.solapa in BANCOS or fila.solapa in ('Cierres_caja', 'Descubiertos')):
                identificacion = ' · '.join(str(p) for p in (datos.get('banco'), datos.get('cuenta'), datos.get('concepto'), datos.get('linea'), datos.get('impuesto'), datos.get('periodo'),
                                             datos.get('cuota') and f"Cuota {datos['cuota']}") if p)
            identificacion = ' · '.join([str(identificacion)] * bool(identificacion) + ubicar(fila, t)) or 'Registro'
        antes, despues = cambio.antes, cambio.despues
        # Se muestran también campos de negocio que no entran en la tabla resumida.
        ocultos = {'id', 'clave', 'base_identidad', 'baja_en', 'orden_origen'}
        columnas = {c.name: titulo(c.name) for c in t.modelo._meta.fields
                    if not c.is_relation and c.name not in ocultos}
        if isinstance(fila, m.Venta) and fila.canal == m.Venta.Canal.MOSTRADOR:
            columnas.pop('id_externo', None)
        if isinstance(fila, m.Carga):
            antes, despues = antes.get('datos') or {}, despues.get('datos') or {}
            columnas = {c.removeprefix('datos__'): etiqueta for c, etiqueta, _ in t.columnas}
        if isinstance(fila, m.Venta):
            columnas['productos'] = 'Productos'
        tipos = {f.name: {'DecimalField': 'n', 'PositiveIntegerField': 'n', 'DateField': 'f', 'DateTimeField': 'h'}.get(
            f.get_internal_type(), 't') for f in t.modelo._meta.fields}
        tipos.update({campo.removeprefix('datos__'): tipo for campo, _, tipo in t.columnas})
        diferencias = [(etiqueta, legible(antes, c, tipos.get(c, 't')), legible(despues, c, tipos.get(c, 't')))
                       for c, etiqueta in columnas.items() if antes.get(c) != despues.get(c)]
        resultado.append(dict(momento=cambio.momento, tabla=t.titulo, registro=identificacion,
            accion={'cambio': 'Se corrigió', 'baja': 'Se dio de baja', 'reactivacion': 'Volvió'}.get(
                cambio.accion, 'Se actualizó'), fuente=cambio.corrida.fuente, diferencias=diferencias))
    return resultado
