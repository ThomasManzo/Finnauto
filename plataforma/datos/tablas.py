"""Catálogo único de columnas públicas: lo que no figura acá no sale a pantalla ni Excel."""
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from . import models as m
from .buscador import filtrar_texto
from .cargas import BANCOS, DE_TANGO, PROVEEDORES, TANGO, TODOS, campos

ZONA = ZoneInfo('America/Argentina/Buenos_Aires')
NOMBRES = {
    'sku': 'SKU', 'id_externo': 'Número de operación', 'neto_cobrado': 'Neto informado',
    'venta__fecha': 'Fecha', 'venta__canal': 'Canal', 'venta__estado': 'Estado de la venta',
    'cuenta__identificador': 'Cuenta', 'precio_unitario': 'Precio unitario',
    'descripcion': 'Descripción', 'categoria': 'Categoría', 'parametro': 'Parámetro', 'dolar': 'Dólar',
    'credito': 'Crédito', 'debito': 'Débito', 'ubicacion': 'Ubicación', 'periodo': 'Período',
    'publicacion': 'Publicación', 'titulo': 'Título', 'instante': 'Fecha', 'moneda_base': 'Moneda que se cotiza',
    'a_liberar': 'A liberar', 'margen_bruto': 'Margen bruto', 'con_iva': 'Con IVA', 'iva_revision': 'Revisión de IVA',
    'costo_nacionalizado_unitario_usd': 'Costo nacionalizado unitario en dólares', 'saldo_favor_tecnico': 'Saldo técnico a favor',
    'fecha_presentacion': 'Fecha de presentación', 'fecha_acreditacion': 'Fecha de acreditación',
    'Contenedor_productos': 'Productos de los contenedores', 'Contenedor_pagos': 'Pagos de los contenedores',
    'Stock_conteo': 'Conteos de stock', 'Impuestos_parametros': 'Parámetros de impuestos', 'DDJJ': 'Declaraciones juradas (DDJJ)',
    'emision': 'Emisión', 'codigo': 'Código', 'numero': 'Número', 'condicion': 'Condición de venta', 'codigo_estado': 'Código de estado',
    'cuenta_emision': 'Cuenta de emisión', 'numero_interno': 'Número interno de Tango',
    'Tango_a_cobrar': 'Comprobantes a cobrar', 'Tango_a_pagar': 'Comprobantes a pagar',
    'Tango_cheques_terceros': 'Cheques de terceros', 'Tango_cheques_propios': 'Cheques propios',
    'Tango_ventas': 'Ventas de Tango', 'codigo_vendedor': 'Código de vendedor', 'codigo_cliente': 'Código de cliente', 'codigo_articulo': 'Código de artículo', 'articulo': 'Artículo',
    'Tango_tesoreria': 'Comprobantes de Tesorería', 'codigo_cuenta': 'Código de cuenta', 'cuenta_banco': 'Cuenta del banco', 'renglon': 'Renglón',
    'cuit_cliente': 'CUIT del cliente', 'cuit_proveedor': 'CUIT del proveedor',
    'Lista_proveedores': 'Proveedores revisados', 'real': 'Deuda real',
    'Banco_saldos': 'Saldos de los bancos', 'Banco_movimientos': 'Movimientos de los bancos', 'Caja_movimientos': 'Movimientos de las cajas',
    'Cuotas_prestamos': 'Cuotas de préstamos', 'Impuestos_a_pagar': 'Impuestos a pagar', 'linea': 'Línea', 'interes': 'Interés', 'debito_automatico': 'Débito automático',
    'Cierres_caja': 'Cierres de caja', 'Descubiertos': 'Descubiertos acordados', 'cuenta_tango': 'Cuenta de Tango', 'medio': 'Medio de pago',
    'fob_usd': 'FOB en dólares', 'fob_unitario_usd': 'FOB unitario en dólares',
}


def titulo(campo):
    return NOMBRES.get(campo, campo.replace('_', ' ').capitalize())


@dataclass
class Tabla:
    codigo: str
    titulo: str
    grupo: str
    modelo: type
    columnas: list
    fecha: str = ''
    buscar: tuple = ()
    lista: str = ''
    propio: dict = field(default_factory=dict)
    nota: str = ''

    def consulta(self, acceso, codigo, bajas=False):
        q = acceso.consulta_interna(self.modelo, codigo, incluir_bajas=bajas).filter(**self.propio)
        if self.modelo is m.VentaItem:
            q = q.select_related('venta')
        if self.modelo in (m.Movimiento, m.Liberacion, m.SaldoDiario):
            q = q.select_related('cuenta')
        return q


def tabla(codigo, nombre, grupo, modelo, columnas, fecha='', buscar=(), lista='', nota=''):
    # Los tipos son texto, número, fecha, fecha con hora, período y sí/no.
    cols = [(c.split(':')[0], titulo(c.split(':')[0]), c.split(':')[1]) for c in columnas.split()]
    return Tabla(codigo, nombre, grupo, modelo, cols, fecha, buscar, lista, nota=nota)


CATALOGO = [
    tabla('movimientos', 'Movimientos', 'Bancos y cobros', m.Movimiento,
          'fecha:f cuenta__identificador:t descripcion:t referencia:t monto:n saldo:n moneda:t tipo:t',
          'fecha', ('descripcion', 'referencia', 'id_externo'), 'cuenta__identificador'),
    tabla('liberaciones', 'Liberaciones de Mercado Pago', 'Bancos y cobros', m.Liberacion,
          'instante:h cuenta__identificador:t descripcion:t credito:n debito:n saldo:n moneda:t medio:t',
          'instante', ('descripcion', 'id_externo', 'medio')),
    tabla('saldos', 'Saldos por día', 'Bancos y cobros', m.SaldoDiario,
          'fecha:f cuenta__identificador:t saldo:n disponible:n a_liberar:n moneda:t', 'fecha'),
    tabla('ventas', 'Ventas', 'Ventas', m.Venta,
          'fecha:h canal:t id_externo:t estado:t moneda:t bruto:n total:n neto_cobrado:n provincia:t forma_entrega:t',
          'fecha', ('id_externo', 'estado', 'provincia', 'forma_entrega'), 'canal',
          'Incluye anuladas y devueltas; mirá la columna Estado'),
    tabla('productos-vendidos', 'Productos vendidos', 'Ventas', m.VentaItem,
          'venta__fecha:h venta__canal:t venta__estado:t estado:t sku:t titulo:t unidades:n precio_unitario:n moneda:t',
          'venta__fecha', ('sku', 'titulo'), nota='Estado: solo si el producto tiene uno distinto al de su venta, por ejemplo uno cancelado dentro de un paquete'),
    tabla('publicidad-diaria', 'Publicidad por día', 'Ventas', m.PublicidadDiaria,
          'fecha:f tienda:t publicacion:t moneda:t costo:n clics:n ventas_atribuidas:n',
          'fecha', ('tienda', 'publicacion')),
    tabla('publicidad-mensual', 'Publicidad por mes', 'Ventas', m.PublicidadMensual,
          'periodo:p plataforma:t importe:n fuente:t notas:t', 'periodo', ('plataforma', 'fuente', 'notas')),
    tabla('flex', 'Flex', 'Ventas', m.FlexMensual,
          'periodo:p proveedor:t envios:n importe:n fecha_factura:f notas:t', 'periodo', ('proveedor', 'notas')),
    tabla('dolar', 'Cotizaciones del dólar', 'Otros', m.Cotizacion,
          'fecha:f tipo:t moneda_base:t moneda:t compra:n venta:n fuente:t', 'fecha', ('fuente',), 'tipo'),
]
for solapa, esquema in TODOS.items():
    columnas = [('datos__'+c, titulo(c), 't' if t == 'sku' else t) for c, t, _ in campos(solapa)]
    CATALOGO.append(Tabla(solapa.lower().replace('_', '-'), titulo(solapa), 'Tango' if solapa in DE_TANGO or solapa == PROVEEDORES else 'Bancos y cajas' if solapa in BANCOS else 'Cargas a mano', m.Carga,
        columnas, 'fecha' if esquema[3] else '',
        tuple(c for c, _, t in columnas if t == 't'), propio={'solapa': solapa},
        nota='Es lo que se contó, no el stock actual calculado' if solapa == 'Stock_conteo'
        else 'La lista de la administración. El importe es el ajuste, si la deuda es real, o el saldo que informaron, si no lo es' if solapa == PROVEEDORES
        else 'Está tal como vino de Tango: incluye deuda vieja y cheques que «Cuentas» no suma' if solapa in TANGO else ''))
CATALOGO.sort(key=lambda t: ['Bancos y cobros', 'Bancos y cajas', 'Ventas', 'Tango', 'Cargas a mano', 'Otros'].index(t.grupo))
TABLAS = {t.codigo: t for t in CATALOGO}


def valor(fila, campo, tipo):
    if campo == 'id_externo' and getattr(fila, 'canal', None) == m.Venta.Canal.MOSTRADOR:
        return None  # El mostrador no tiene número de operación: es una clave interna nuestra.
    dato = fila
    for parte in campo.split('__'):
        if parte in ('canal', 'tipo') and hasattr(dato, f'get_{parte}_display'):
            dato = getattr(dato, f'get_{parte}_display')()
        else:
            dato = dato.get(parte) if isinstance(dato, dict) else getattr(dato, parte, None)
        if dato is None:
            return None
    if tipo == 'n':
        return Decimal(str(dato))
    if tipo == 'p' and isinstance(dato, str):
        return date.fromisoformat(dato + '-01')
    if tipo == 'f' and isinstance(dato, str):
        return date.fromisoformat(dato)
    if tipo == 'h' and isinstance(dato, str):
        dato = datetime.fromisoformat(dato)
    if tipo == 'h' and isinstance(dato, datetime):
        return dato.astimezone(ZONA).replace(tzinfo=None)
    return dato


def mostrar(dato, tipo='t', moneda=''):
    if dato is None:
        return 'Sin dato'
    if tipo == 'b':
        return 'Sí' if dato else 'No'
    if tipo in ('f', 'h', 'p'):
        return dato.strftime({'f': '%d/%m/%Y', 'h': '%d/%m/%Y %H:%M', 'p': '%m/%Y'}[tipo])
    if tipo == 'n':
        # Se muestran todos los decimales que trae el dato: redondear una tasa la cambiaría.
        # Las cantidades enteras van sin decimales; los importes, con dos como mínimo.
        dato = Decimal(dato)
        texto = f'{abs(dato):,f}'
        entero, _, decimales = texto.partition('.')
        if decimales or moneda:
            decimales = decimales.rstrip('0').ljust(2, '0')
        numero = entero.replace(',', '.') + (',' + decimales if decimales else '')
        return ('-' if dato < 0 else '') + {'ARS': '$ ', 'USD': 'US$ '}.get(moneda, '') + numero
    return str(dato)


def importe(valor, moneda=''):
    """Para los números grandes: corto en millones y, aparte, el exacto. Por debajo del millón ya se lee entero."""
    exacto = mostrar(valor, 'n', moneda)
    if valor is None or abs(valor) < 1_000_000:
        return dict(corto=exacto, exacto=exacto, negativo=bool(valor and valor < 0))
    millones = (Decimal(valor) / 1_000_000).quantize(Decimal('0.1'), ROUND_HALF_UP)
    texto = mostrar(millones, 'n', moneda).removesuffix(',00')
    return dict(corto=(texto[:-1] if ',' in texto else texto) + ' M', exacto=exacto, negativo=valor < 0)


def filtrar(q, tabla, parametros):
    # Primero validamos todo. Un error nunca deja un filtro aplicado a medias.
    if any('\x00' in str(v) for v in parametros.values()):
        raise ValueError('El filtro tiene un carácter que no se puede buscar.')
    desde = hasta = None
    for nombre in ('desde', 'hasta'):
        texto = parametros.get(nombre, '')
        if texto:
            if not tabla.fecha:
                raise ValueError('Esta tabla no tiene filtro por fecha.')
            try:
                dia = date.fromisoformat(texto)
                if dia.isoformat() != texto:
                    raise ValueError
            except ValueError:
                raise ValueError('Revisá las fechas: usá AAAA-MM-DD.') from None
            if nombre == 'desde':
                desde = dia
            else:
                hasta = dia
    if desde and hasta and desde > hasta:
        raise ValueError('Desde no puede ser posterior a Hasta.')
    opcion = parametros.get('opcion', '')
    if opcion:
        if not tabla.lista or not q.filter(**{tabla.lista: opcion}).exists():
            raise ValueError('Elegí una opción de la lista.')
        q = q.filter(**{tabla.lista: opcion})
    if desde or hasta:
        tipo = next((t for c, _, t in tabla.columnas if c == tabla.fecha), 'f')
        campo = tabla.fecha + ('__date' if tipo == 'h' else '')
        if desde:
            q = q.filter(**{campo+'__gte': desde})
        if hasta:
            q = q.filter(**{campo+'__lte': hasta})
    texto = parametros.get('texto', '')
    if texto.strip():
        q = filtrar_texto(q, tabla, texto)
    orden = '-'+tabla.fecha if tabla.fecha else tabla.columnas[0][0]
    return q.order_by(orden, '-pk' if tabla.fecha else 'pk')
