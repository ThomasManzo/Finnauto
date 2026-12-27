"""Campos de entrada compartidos por cualquier origen de cargas manuales."""
from datetime import date, datetime
from decimal import Decimal
import json
import unicodedata

# Cada campo indica nombre, tipo y si es obligatorio; lo que no vino queda sin dato.
ESQUEMAS = {
    'Productos': ('sku:sku* producto:t* categoria:t alias:t activo:b notas:t', 'sku', True, None),
    'Contenedores': ('contenedor:t* proveedor:t fecha_pedido:f fecha_salida:f llegada_estimada:f llegada_real:f estado:t* fob_usd:n notas:t', 'contenedor', True, 'fecha_pedido'),
    'Contenedor_productos': ('contenedor:t* sku:sku* unidades:n* fob_unitario_usd:n costo_nacionalizado_unitario_usd:n notas:t', 'contenedor sku', False, None),
    'Contenedor_pagos': ('id:t* fecha:f* contenedor:t* concepto:t* moneda:t* importe:n* dolar:n pagado_por:t estado:t notas:t', 'id', True, 'fecha'),
    'Stock_conteo': ('fecha:f* sku:sku* unidades:n* quien:t ubicacion:t notas:t', 'fecha sku ubicacion', False, 'fecha'),
    'Mermas': ('fecha:f* sku:sku* unidades:n* motivo:t proveedor:t Recuperado:b notas:t', 'fecha sku motivo', False, 'fecha'),
    'Gastos_fijos': ('concepto:t* proveedor:t categoria:t moneda:t* importe_mensual:n* desde:f* hasta:f con_iva:b iva_revision:t notas:t', 'concepto proveedor desde', False, 'desde'),
    'Deudas': ('fecha:f* acreedor:t* concepto:t* moneda:t* importe:n* vencimiento:f pagada:b* fecha_pago:f notas:t', 'fecha acreedor concepto moneda', False, 'fecha'),
    'Saldos_a_favor': ('fecha:f* concepto:t* importe:n* fuente:t notas:t', 'fecha concepto', True, 'fecha'),
    'Impuestos_parametros': ('parametro:t* tasa:n* nota:t', 'parametro', True, None),
    'DDJJ': ('periodo:p* impuesto:t* debito:n credito:n a_pagar:n saldo_favor_tecnico:n saldo_libre_disponibilidad:n fecha_presentacion:f', 'periodo impuesto', True, 'periodo'),
    'Historia_mensual': ('mes:p* venta:n margen_bruto:n publicidad:n gastos_fijos:n resultado:n fuente:t notas:t', 'mes', True, 'mes'),
    'Cierres_caja': ('cuenta:t* fecha:f* saldo:n* notas:t', 'cuenta fecha', True, 'fecha'),
    # Un banco puede tener más de un acuerdo, cada uno con su vencimiento.
    'Descubiertos': ('cuenta:t* linea:t importe:n* vence:f notas:t', 'cuenta linea', True, None),
}

# Las listas de pendientes de Tango. No se cargan a mano: cada archivo es la foto completa de una empresa en un día, sin comprobantes repetidos.
TANGO = {
    'Tango_a_cobrar': ('empresa:t* cliente:t* codigo:t tipo:t comprobante:t emision:f vencimiento:f* total:n pendiente:n* condicion:t numero_interno:t*', 'empresa numero_interno vencimiento', True, 'vencimiento'),
    'Tango_a_pagar': ('empresa:t* proveedor:t* codigo:t tipo:t comprobante:t emision:f vencimiento:f* total:n pendiente:n* numero_interno:t*', 'empresa numero_interno vencimiento', True, 'vencimiento'),
    'Tango_cheques_terceros': ('empresa:t* cliente:t codigo:t numero:t banco:t fecha:f* importe:n* estado:t codigo_estado:t numero_interno:t*', 'empresa numero_interno', True, 'fecha'),
    'Tango_cheques_propios': ('empresa:t* proveedor:t codigo:t numero:t banco:t emision:f fecha:f* importe:n* estado:t codigo_estado:t cuenta_emision:t numero_interno:t*', 'empresa numero_interno', True, 'fecha'),
}
# Lo que Tango registró en cada cuenta de bancos y cajas, un renglón por cuenta que toca el comprobante. Trae los últimos meses, no todo.
TESORERIA = {
    'Tango_tesoreria': ('empresa:t* fecha:f* tipo:t* comprobante:t codigo_cuenta:t cuenta:t cuenta_banco:t banco:t debe:n haber:n total:n cliente:t proveedor:t '
                        'cuit_cliente:t cuit_proveedor:t leyenda:t renglon:t* numero_interno:t*', 'empresa numero_interno renglon codigo_cuenta', True, 'fecha'),
}
# Lo facturado: un renglón por comprobante y artículo, con el vendedor de ese comprobante. También trae los últimos meses, no todo.
VENTAS_TANGO = {
    'Tango_ventas': ('empresa:t* fecha:f* tipo:t* comprobante:t* codigo_cliente:t cliente:t codigo_vendedor:t vendedor:t codigo_articulo:t articulo:t '
                     'provincia:t cantidad:n total:n* bonificado:n*', 'empresa tipo comprobante codigo_articulo', False, 'fecha'),
}
DE_TANGO = {**TANGO, **TESORERIA, **VENTAS_TANGO}
# Bancos, cajas, cuotas e impuestos como los deja ordenados el sistema actual. Cada solapa viene entera.
BANCOS = {
    'Banco_saldos': ('fecha:f* banco:t* cuenta:t* empresa:t saldo:n* notas:t', 'fecha banco cuenta', True, 'fecha'),
    'Banco_movimientos': ('fecha:f* cuenta:t* empresa:t tipo:t categoria:t concepto:t importe:n* medio:t referencia:t notas:t', 'fecha cuenta importe concepto referencia', False, 'fecha'),
    'Cuotas_prestamos': ('banco:t* empresa:t linea:t* cuota:t vencimiento:f* capital:n interes:n estado:t* debito_automatico:t notas:t', 'banco empresa linea cuota vencimiento', False, 'vencimiento'),
    'Impuestos_a_pagar': ('impuesto:t* empresa:t periodo:t vencimiento:f* importe:n* estado:t* cuota:t debito_automatico:t notas:t', 'impuesto empresa periodo vencimiento cuota', False, 'vencimiento'),
    'Caja_movimientos': ('fecha:f* cuenta:t* empresa:t tipo:t categoria:t concepto:t importe:n* referencia:t cuenta_tango:t leyenda:t', 'fecha cuenta importe referencia', False, 'fecha'),
}
# Qué deuda de Tango es real según la administración. En `importe` va el ajuste (si es real) o el saldo que dieron (si no).
PROVEEDORES, ARCHIVO_PROVEEDORES = 'Lista_proveedores', 'proveedores.json'
REVISADAS = {PROVEEDORES: ('empresa:t* codigo:t* proveedor:t* real:b* importe:n* hasta:f*', 'empresa codigo', True, 'hasta')}
TODOS = {**ESQUEMAS, **DE_TANGO, **BANCOS, **REVISADAS}
# Lo que no todos los clientes usan: se ofrece solo si hay algo cargado.
# De la planilla del cliente se guarda solo un recorte, con este nombre.
PLANILLA = 'planilla.json'
OPCIONALES = {*DE_TANGO, *BANCOS, *REVISADAS, 'Cierres_caja', 'Descubiertos'}


def partir_tango(fuente):
    """«Tango_a_cobrar AA» es la lista y la empresa. Devuelve (None, '') si no es de Tango."""
    lista, _, empresa = fuente.partition(' ')
    return (lista, empresa) if lista in DE_TANGO and empresa else (None, '')


def es_completa(fuente_original):
    """El archivo trae la unidad entera, sin un tramo de fechas: lo que no está, se dio de baja."""
    return fuente_original in ('cargas.xlsx', 'bancos.xlsx', 'cajas.xlsx', 'deuda.xlsx', 'impuestos.xlsx', PLANILLA, ARCHIVO_PROVEEDORES) or partir_tango(fuente_original)[0] in TANGO


def campos(nombre):
    return [(n, t.rstrip('*'), t.endswith('*')) for n, t in
            (campo.split(':') for campo in TODOS[nombre][0].split())]


def normalizar(valor):
    return ' '.join(str(valor).upper().split()) if valor is not None else ''


def convertir(valor, tipo):
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    if tipo in ('t', 'sku'):
        texto = str(int(valor)) if isinstance(valor, float) and valor.is_integer() else str(valor).strip()
        return texto.upper() if tipo == 'sku' else texto
    if tipo == 'b':
        texto = ''.join(c for c in unicodedata.normalize('NFD', str(valor).strip().lower()) if not unicodedata.combining(c))
        if texto in ('si', 'true'):
            return True
        if texto in ('no', 'false'):
            return False
        raise ValueError('Usá sí o no.')
    if tipo == 'n':
        numero = Decimal(format(valor, '.15g') if isinstance(valor, float) else str(valor).strip())
        # Se cuentan sobre el número tal como vino: normalizarlo antes lo redondearía.
        # El tope de tamaño evita que un texto como «1e999999» se escriba con un millón de ceros.
        if (not numero.is_finite() or abs(numero.adjusted()) > 30
                or len(''.join(map(str, numero.as_tuple().digits)).strip('0')) > 15):
            raise ValueError('Número fuera de rango.')
        return format(numero, 'f')
    if isinstance(valor, datetime):
        valor = valor.date()
    if tipo == 'p':
        if isinstance(valor, date):
            return valor.strftime('%Y-%m')
        return date.fromisoformat(str(valor).strip() + '-01').strftime('%Y-%m')
    return (valor if isinstance(valor, date) else date.fromisoformat(str(valor).strip())).isoformat()


def interpretar(nombre, fila):
    datos = {}
    for campo, tipo, obligatorio in campos(nombre):
        datos[campo] = convertir(fila.get(campo.casefold()), tipo)
        if obligatorio and datos[campo] is None:
            raise ValueError('Falta un dato obligatorio.')
    _, clave, _, campo_fecha = TODOS[nombre]
    identidad = json.dumps([normalizar(datos[c]) for c in clave.split()], ensure_ascii=False)
    fecha = datos.get(campo_fecha)
    if fecha and campo_fecha in ('mes', 'periodo'):
        fecha += '-01'
    return datos, identidad, date.fromisoformat(fecha) if fecha else None


def seleccionar(cliente, nombre):
    from datos import models as m
    lista, empresa = partir_tango(nombre)
    if lista:
        return m.Carga, m.Carga.todos.filter(cliente=cliente, solapa=lista, datos__empresa=empresa)
    if nombre in ESQUEMAS or nombre in BANCOS or nombre in REVISADAS:
        return m.Carga, m.Carga.todos.filter(cliente=cliente, solapa=nombre)
    modelo = {'Logistica_flex': m.FlexMensual, 'Publicidad': m.PublicidadMensual}.get(nombre, m.Venta)
    consulta = modelo.todos.filter(cliente=cliente)
    if modelo is m.Venta:
        consulta = consulta.filter(fuente=nombre)
    return modelo, consulta
