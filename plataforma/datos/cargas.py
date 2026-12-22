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
}


def campos(nombre):
    return [(n, t.rstrip('*'), t.endswith('*')) for n, t in
            (campo.split(':') for campo in ESQUEMAS[nombre][0].split())]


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
    _, clave, _, campo_fecha = ESQUEMAS[nombre]
    identidad = json.dumps([normalizar(datos[c]) for c in clave.split()], ensure_ascii=False)
    fecha = datos.get(campo_fecha)
    if fecha and campo_fecha in ('mes', 'periodo'):
        fecha += '-01'
    return datos, identidad, date.fromisoformat(fecha) if fecha else None


def seleccionar(cliente, nombre):
    from datos import models as m
    if nombre in ESQUEMAS:
        return m.Carga, m.Carga.todos.filter(cliente=cliente, solapa=nombre)
    modelo = {'Logistica_flex': m.FlexMensual, 'Publicidad': m.PublicidadMensual}.get(nombre, m.Venta)
    consulta = modelo.todos.filter(cliente=cliente)
    if modelo is m.Venta:
        consulta = consulta.filter(fuente=nombre)
    return modelo, consulta
