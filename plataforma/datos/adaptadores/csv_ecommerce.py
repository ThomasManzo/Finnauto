"""Traducción de los archivos del piloto al modelo común. El origen solo se abre para leer."""
import csv
import hashlib
import json
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, transaction
from django.utils import timezone

from datos.integridad import ArchivoMemoria, original, pendientes, publicar

from datos.models import (
    Corrida, Cotizacion, Cuenta, Liberacion, Moneda, Movimiento,
    PublicidadDiaria, SaldoDiario, Venta, VentaItem,
)

ARS = Moneda.ARS
ML = Venta.Canal.ML
TN = Venta.Canal.TN
TIENDA_ML = "mercadolibre-principal"
TIENDA_TN = "tiendanube-principal"
ARCHIVOS = (
    "ml_ventas.csv", "ml_publicidad.csv", "mp_movimientos.csv", "mp_liberaciones.csv",
    "mp_saldo.csv", "galicia_movimientos.csv", "galicia_saldo.csv", "tn_ordenes.csv",
    "dolar.csv", "dolar_tipos.csv", "control.json",
)
FUENTES_CONTROL = {
    "mercadolibre", "mercadopago", "mercadolibre_publicidad", "tiendanube",
    "dolar", "galicia", "mercadopago_saldo", "dolar_tipos",
}
IMPORTE_ML = {
    "bruto": "ingresos_productos",
    "cargos": "cargo_venta_impuestos",
    "envio_cobrado": "ingresos_envio",
    "costo_envio": "costos_envio",
    "descuentos": "descuentos_bonificaciones",
    "reembolsos": "anulaciones_reembolsos",
    "otros_cargos": "otros_cargos",
    "total": "total",
}
IMPORTE_TN = {
    "bruto": "subtotal",
    "descuentos": "descuento",
    "envio_cobrado": "costo_envio",
    "total": "total",
}
TIPOS_GALICIA = {
    "impuesto": Movimiento.Tipo.IMPUESTO,
    "comisión": Movimiento.Tipo.COMISION,
    "comision": Movimiento.Tipo.COMISION,
    "transferencia": Movimiento.Tipo.TRANSFERENCIA,
    "tiendanube": Movimiento.Tipo.VENTA,
    "venta": Movimiento.Tipo.VENTA,
}
TIPOS_MP = {
    "SETTLEMENT": Movimiento.Tipo.VENTA,
    "REFUND": Movimiento.Tipo.VENTA,
    "PAYOUT": Movimiento.Tipo.TRANSFERENCIA,
    "FEE": Movimiento.Tipo.COMISION,
    "TAX": Movimiento.Tipo.IMPUESTO,
}


class FilaInvalida(ValueError):
    pass


def requerido(valor):
    if not valor.strip():
        raise FilaInvalida("Falta un valor obligatorio.")
    return valor.strip()


def monto(valor, decimales=2, *, opcional=False):
    if opcional and valor == "":
        return None
    numero = Decimal(valor)
    if not numero.is_finite() or numero.copy_abs() >= Decimal(10) ** (18 - decimales):
        raise FilaInvalida("Importe fuera de rango.")
    redondeado = numero.quantize(Decimal(1).scaleb(-decimales))
    if numero != redondeado:
        raise FilaInvalida("Importe con demasiados decimales.")
    return redondeado


def entero(valor):
    numero = int(valor)
    if not 0 <= numero <= 2_147_483_647:
        raise FilaInvalida("Cantidad fuera de rango.")
    return numero


def instante(valor):
    fecha = datetime.fromisoformat(valor)
    if timezone.is_naive(fecha):
        fecha = timezone.make_aware(fecha, timezone.get_default_timezone())
    return fecha


def huella(*partes):
    return hashlib.sha256(json.dumps(partes, ensure_ascii=False, default=str).encode()).hexdigest()


def guardar_fila(modelo, clave, valores, items=None):
    if pendientes.get() is not None and modelo is not Corrida:
        pendientes.get().append([modelo, clave, valores, items, 1])
        return "nuevas", modelo(**clave, **valores)
    dato, nuevo = modelo.objects.get_or_create(**clave, defaults=valores)
    if nuevo:
        return "nuevas", dato
    if any(getattr(dato, campo) != valor for campo, valor in valores.items()):
        for campo, valor in valores.items():
            setattr(dato, campo, valor)
        dato.save(update_fields=list(valores))
        return "actualizadas", dato
    return "repetidas", dato


COLUMNAS = {
    'ml_ventas.csv': set(IMPORTE_ML.values()) | set('id_venta id_pack fecha_venta estado provincia_comprador forma_entrega id_pago_mp sku titulo unidades precio_unitario id_publicacion'.split()),
    'tn_ordenes.csv': set(IMPORTE_TN.values()) | set('numero_orden fecha estado_pago neto_cobrado fecha_acreditacion sku producto cantidad precio'.split()),
    'ml_publicidad.csv': set('fecha id_publicacion costo clics ventas_por_anuncio'.split()),
    'mp_movimientos.csv': set('id_origen tipo_transaccion monto_neto fecha_transaccion fecha_liquidacion fecha_liberacion id_venta_ml'.split()),
    'mp_liberaciones.csv': set('fecha id descripcion credito debito saldo medio unidad'.split()),
    'mp_saldo.csv': set('fecha disponible a_liberar'.split()),
    'galicia_movimientos.csv': set('fecha concepto referencia importe saldo tipo'.split()),
    'galicia_saldo.csv': {'fecha', 'saldo'},
    'dolar.csv': set('fecha compra venta fuente'.split()),
    'dolar_tipos.csv': set('fecha tipo compra venta fuente'.split()),
}


def leer_csv(archivo):
    with archivo.open(encoding="utf-8-sig", newline="") as entrada:
        lector = csv.DictReader(entrada, strict=True)
        if (not lector.fieldnames or len(set(lector.fieldnames)) != len(lector.fieldnames)
                or not COLUMNAS[archivo.name] <= set(lector.fieldnames)):
            raise csv.Error("Falta un encabezado válido.")
        return list(enumerate(lector, 2))


def grupos_venta(filas, es_ml):
    grupos = {}
    for numero, fila in filas:
        campo = "id_venta" if es_ml else "numero_orden"
        # Sin los espacios de los costados: "001" y " 001 " son la misma venta.
        propio, paquete = (fila.get(campo) or "").strip(), (fila.get("id_pack") or "").strip()
        clave = (paquete or propio) if es_ml else propio
        # Una fila sin ningún identificador recibe su propio rechazo.
        grupos.setdefault(clave or numero, []).append((numero, fila))
    return grupos.values()


def guardar_venta(cliente, fuente, filas):
    es_ml = fuente == "ml_ventas.csv"
    canal, tienda = (ML, TIENDA_ML) if es_ml else (TN, TIENDA_TN)
    primera = filas[0]
    columnas = IMPORTE_ML if es_ml else IMPORTE_TN
    campos_cabecera = tuple(columnas.values())
    if not es_ml:
        campos_cabecera += ("neto_cobrado", "fecha_acreditacion")
    if any(fila[campo] != "" for fila in filas[1:] for campo in campos_cabecera):
        raise FilaInvalida("Hay importes de venta en más de una fila.")
    valores = {campo: monto(primera[columna]) for campo, columna in columnas.items()}
    valores["moneda"] = ARS
    valores["canal"] = canal
    if es_ml:
        id_venta = requerido(primera["id_venta"])
        clave = primera["id_pack"].strip() or id_venta
        valores.update(
            fecha=instante(primera["fecha_venta"]), estado=requerido(primera["estado"]),
            provincia=primera["provincia_comprador"], forma_entrega=primera["forma_entrega"],
            ids_pago_mp=list(dict.fromkeys(p.strip() for p in primera["id_pago_mp"].split("|") if p.strip())),
        )
        sku, titulo, unidades, precio = "sku", "titulo", "unidades", "precio_unitario"
    else:
        clave = requerido(primera["numero_orden"])
        valores.update(
            fecha=instante(primera["fecha"]), estado=requerido(primera["estado_pago"]),
            neto_cobrado=monto(primera["neto_cobrado"], opcional=True),
            acreditado_en=instante(primera["fecha_acreditacion"]) if primera["fecha_acreditacion"] else None,
        )
        sku, titulo, unidades, precio = "sku", "producto", "cantidad", "precio"
    # En ML la cabecera del paquete no es un producto. Validamos los ítems
    # dentro de la misma transacción, incluso si la cabecera ya quedó guardada.
    detalle = filas
    if es_ml and primera["id_pack"].strip() and not any(primera[c] for c in (sku, titulo, unidades, precio, "id_publicacion")):
        detalle = filas[1:]
    if not detalle:
        raise FilaInvalida("La venta no trae productos.")
    items = []
    for posicion, fila in enumerate(detalle, 1):
        if es_ml:
            requerido(fila["id_venta"])
        cantidad = entero(fila[unidades])
        if not cantidad:
            raise FilaInvalida("Un producto trae cero unidades.")
        # El renglón del paquete dice «Paquete de 2 productos»: si se canceló, lo dice cada producto.
        propio = requerido(fila["estado"]) if es_ml else ""
        items.append(VentaItem.comparable(dict(
            posicion=posicion, sku=fila[sku], titulo=fila[titulo], unidades=cantidad,
            precio_unitario=monto(fila[precio]), moneda=ARS, estado=propio if propio != valores["estado"] else "",
        )))
    return guardar_fila(Venta, {
        "cliente": cliente, "fuente": fuente, "tienda": tienda, "id_externo": clave,
    }, valores, items)[0]


def cuenta_origen(cliente, fuente):
    if fuente.startswith("galicia"):
        codigo, entidad, clase = "galicia-principal", "Galicia", Cuenta.Clase.BANCO
    else:
        codigo, entidad, clase = "mercadopago", "Mercado Pago", Cuenta.Clase.BILLETERA
    cuenta, _ = Cuenta.objects.get_or_create(
        cliente=cliente, identificador=codigo, defaults={"entidad": entidad, "clase": clase, "moneda": ARS},
    )
    if cuenta.moneda != ARS:
        raise FilaInvalida("La moneda de la cuenta no coincide con la del archivo.")
    return cuenta


def clave_con_aparicion(apariciones, *partes):
    base = huella(*partes)
    apariciones[base] += 1
    return huella(base, apariciones[base])


def movimiento_galicia(fila, clave, corrida, apariciones, numero):
    importe, saldo = monto(fila["importe"]), monto(fila["saldo"])
    concepto, referencia = requerido(fila["concepto"]), fila["referencia"]
    clave["clave"] = clave_con_aparicion(apariciones, clave["fecha"], importe, saldo, concepto, referencia)
    valores = dict(
        descripcion=concepto, referencia=referencia, monto=importe, saldo=saldo, orden_origen=numero,
        tipo=TIPOS_GALICIA.get(fila["tipo"].strip().lower(), Movimiento.Tipo.OTRO),
    )
    return guardar_movimiento(clave, valores, corrida)


def movimiento_mp(fila, clave, corrida, apariciones):
    externo, tipo = fila["id_origen"].strip(), fila["tipo_transaccion"].strip()
    momento = instante(fila["fecha_transaccion"] or fila["fecha_liquidacion"])
    zona = timezone.get_default_timezone()
    liquidacion = instante(fila["fecha_liquidacion"]) if fila["fecha_liquidacion"] else None
    liberacion = instante(fila["fecha_liberacion"]) if fila["fecha_liberacion"] else None
    valores = dict(
        id_externo=externo, descripcion=tipo, instante=momento, monto=monto(fila["monto_neto"]),
        fecha_acreditacion=timezone.localdate(liquidacion, zona) if liquidacion else None,
        liberado_en=liberacion, tipo=TIPOS_MP.get(tipo, Movimiento.Tipo.OTRO),
        referencia=fila["id_venta_ml"],
    )
    clave["fecha"] = timezone.localdate(momento, zona)
    clave["clave"] = clave_con_aparicion(apariciones, externo, tipo)
    return guardar_movimiento(clave, valores, corrida)


def guardar_movimiento(clave, valores, corrida):
    # La fecha puede corregirse en MP. La corrida cambia solo si cambió el dato.
    valores["fecha"] = clave.pop("fecha")
    return guardar_fila(Movimiento, clave, {**valores, "corrida": corrida})[0]


def guardar_otra_fila(cliente, fuente, fila, corrida, cuenta, apariciones, numero):
    clave = dict(cliente=cliente, fuente=fuente)
    if fuente == "ml_publicidad.csv":
        return guardar_fila(PublicidadDiaria, dict(
            **clave, tienda=TIENDA_ML, fecha=date.fromisoformat(fila["fecha"]),
            publicacion=requerido(fila["id_publicacion"]),
        ), dict(
            moneda=ARS, costo=monto(fila["costo"]), clics=entero(fila["clics"]),
            ventas_atribuidas=monto(fila["ventas_por_anuncio"]),
        ))[0]

    if fuente in ("dolar.csv", "dolar_tipos.csv"):
        tipo = fila.get("tipo", Cotizacion.Tipo.OFICIAL)
        if tipo not in Cotizacion.Tipo.values:
            raise FilaInvalida("Tipo de dólar desconocido.")
        return guardar_fila(Cotizacion, dict(
            cliente=cliente, origen=fuente, fecha=date.fromisoformat(fila["fecha"]), tipo=tipo,
            moneda=ARS, moneda_base=Moneda.USD,
        ), dict(
            compra=monto(fila["compra"], 4), venta=monto(fila["venta"], 4), fuente=requerido(fila["fuente"]),
        ))[0]

    clave.update(cuenta=cuenta, moneda=cuenta.moneda)
    if fuente == "mp_movimientos.csv":
        return movimiento_mp(fila, clave, corrida, apariciones)
    if fuente == "mp_liberaciones.csv":
        momento = instante(fila["fecha"])
        externo, descripcion = fila["id"].strip(), requerido(fila["descripcion"])
        valores = dict(
            fecha=timezone.localdate(momento, timezone.get_default_timezone()),
            instante=momento, id_externo=externo,
            descripcion=descripcion, credito=monto(fila["credito"]), debito=monto(fila["debito"]),
            saldo=monto(fila["saldo"]), medio=fila["medio"], unidad=fila["unidad"],
        )
        clave["clave"] = clave_con_aparicion(apariciones, externo, descripcion, momento.isoformat())
        return guardar_fila(Liberacion, clave, valores)[0]

    clave["fecha"] = date.fromisoformat(fila["fecha"])
    if fuente == "galicia_movimientos.csv":
        return movimiento_galicia(fila, clave, corrida, apariciones, numero)
    if fuente == "galicia_saldo.csv":
        return guardar_fila(SaldoDiario, clave, {"saldo": monto(fila["saldo"])})[0]
    disponible, a_liberar = monto(fila["disponible"]), monto(fila["a_liberar"], opcional=True)
    saldo = None if a_liberar is None else monto(str(disponible + a_liberar))
    return guardar_fila(SaldoDiario, clave, {
        "saldo": saldo, "disponible": disponible, "a_liberar": a_liberar,
    })[0]


def importar_control(cliente, archivo, copia=None):
    with archivo.open(encoding="utf-8-sig") as entrada:
        control = json.load(entrada)
    fecha_archivo = instante(control["corrida"])
    if not isinstance(control["fuentes"], dict):
        raise FilaInvalida("Falta el detalle de fuentes.")
    totales = Counter()
    from datos.models import Bajada
    activas = set(Bajada.objects.filter(cliente=cliente, activa=True).values_list("fuente", flat=True))
    for fuente, datos in control["fuentes"].items():
        if fuente in activas:
            continue
        totales["leidas"] += 1
        try:
            if fuente not in FUENTES_CONTROL or type(datos["ok"]) is not bool or type(datos["filas"]) is not int:
                raise FilaInvalida("Fuente o control inválido.")
            for dia in (datos.get("hasta"), *(datos.get("saldos_corregidos") or ())):
                if dia:
                    date.fromisoformat(dia)  # La pantalla los muestra: uno inválido la rompería todos los días.
            fecha = instante(datos["actualizado"]) if datos.get("actualizado") else fecha_archivo
            clave = dict(cliente=cliente, fuente=fuente, es_control=True)
            anterior = Corrida.objects.filter(**clave).first()
            if anterior and anterior.fin > fecha and anterior.detalle_control.get("origen") != "plataforma":
                totales["repetidas"] += 1
                continue
            if anterior and anterior.detalle_control.get("pausada") and fecha <= anterior.fin:
                totales["repetidas"] += 1
                continue
            estado = Corrida.Estado.OK if datos["ok"] else Corrida.Estado.FALLO
            cambio, _ = guardar_fila(Corrida, clave, dict(
                inicio=fecha, fin=fecha, estado=estado, leidas=entero(datos["filas"]),
                mensaje="Estado informado por Conexiones.",
                detalle_control=datos, original=copia,
            ))
            totales[cambio] += 1
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            totales["rechazadas"] += 1
    mensaje = "Hay fuentes de control inválidas." if totales["rechazadas"] else ""
    return totales, mensaje


def importar_filas(cliente, archivo, corrida, cuenta=None):
    fuente = archivo.name
    filas = leer_csv(archivo)
    es_venta = fuente in ("ml_ventas.csv", "tn_ordenes.csv")
    grupos = grupos_venta(filas, fuente == "ml_ventas.csv") if es_venta else ([par] for par in filas)
    cuenta = cuenta or (cuenta_origen(cliente, fuente) if fuente.startswith(("mp_", "galicia_")) else None)
    apariciones = Counter()
    totales = Counter(leidas=len(filas))
    muestras = []
    claves_vistas = set()
    duplicadas = []
    for grupo in grupos:
        inicio_grupo = len(pendientes.get())
        try:
            registros = [fila for _, fila in grupo]
            if any(None in fila or None in fila.values() for fila in registros):
                raise FilaInvalida("Cantidad de columnas incorrecta.")
            if es_venta:
                estado = guardar_venta(cliente, fuente, registros)
            else:
                estado = guardar_otra_fila(cliente, fuente, registros[0], corrida, cuenta, apariciones, grupo[0][0])
            modelo, clave, *_ = pendientes.get()[-1]
            # Donde la clave la arma la plataforma, dos filas iguales son dos filas. En el resto, es un error.
            if 'clave' not in clave:
                identidad = tuple(clave.items())
                if identidad in claves_vistas:
                    duplicadas.append(str(grupo[0][0]))
                    raise FilaInvalida('Clave única duplicada.')
                claves_vistas.add(identidad)
        except (ValueError, KeyError, InvalidOperation, ValidationError, DataError, IntegrityError, OverflowError):
            del pendientes.get()[inicio_grupo:]
            totales["rechazadas"] += len(grupo)
            if len(muestras) < 8:
                muestras.append(str(grupo[0][0]))
        else:
            pendientes.get()[-1][-1] = len(grupo)
            totales[estado] += len(grupo)
    mensaje = ""
    if muestras:
        mensaje = f"Filas o grupos inválidos desde el registro {', '.join(muestras)} (hasta 8 ejemplos)."
    if duplicadas:
        mensaje = f"Claves únicas duplicadas: {len(duplicadas)}; registros {', '.join(duplicadas[:8])}."
    return totales, mensaje


@transaction.atomic
def importar_archivo(cliente, archivo, confirmar=False):
    # Dos cargas del mismo cliente esperan su turno para no pisarse la venta y sus productos.
    cliente = type(cliente).objects.select_for_update().get(pk=cliente.pk)
    inicio = timezone.now()
    corrida = Corrida.objects.create(cliente=cliente, fuente=archivo.name, inicio=inicio, fin=inicio, estado="fallo")
    totales, mensaje = Counter(), ""
    token = None
    try:
        contenido = archivo.read_bytes()
        corrida.original = original(cliente, archivo.name, contenido)
        memoria = ArchivoMemoria(archivo.name, contenido)
        with transaction.atomic():
            if archivo.name == "control.json":
                totales, mensaje = importar_control(cliente, memoria, corrida.original)
            else:
                filas = []
                token = pendientes.set(filas)
                totales, mensaje = importar_filas(cliente, memoria, corrida)
                if totales['rechazadas']:
                    raise FilaInvalida(mensaje)
                modelo = {
                    'ml_ventas.csv': Venta, 'tn_ordenes.csv': Venta,
                    'ml_publicidad.csv': PublicidadDiaria,
                    'mp_movimientos.csv': Movimiento, 'galicia_movimientos.csv': Movimiento,
                    'mp_liberaciones.csv': Liberacion, 'mp_saldo.csv': SaldoDiario,
                    'galicia_saldo.csv': SaldoDiario, 'dolar.csv': Cotizacion, 'dolar_tipos.csv': Cotizacion,
                }[archivo.name]
                campo = 'origen' if modelo is Cotizacion else 'fuente'
                resultado = publicar(corrida, filas, modelo.todos.filter(cliente=cliente, **{campo: archivo.name}), confirmar=confirmar)
                totales = Counter(leidas=totales['leidas'], **resultado)
    except FileNotFoundError:
        mensaje = "Falta el archivo."
        estado = Corrida.Estado.FALLO
    except (OSError, UnicodeError, csv.Error, ValueError, KeyError, TypeError, AttributeError, OverflowError,
            ValidationError, DataError, IntegrityError) as error:
        mensaje = str(error) if isinstance(error, ValueError) and not isinstance(error, (UnicodeError, json.JSONDecodeError)) else "No se pudo leer o publicar la unidad completa."
        # Los mensajes de los parsers pueden contener valores privados.
        if not mensaje.startswith(('Claves únicas duplicadas', 'Filas o grupos', 'La unidad', 'El archivo empieza', 'Las bajas')):
            mensaje = "No se pudo leer o publicar la unidad completa."
        estado = Corrida.Estado.FALLO
    else:
        estado = Corrida.Estado.FALLO if totales['rechazadas'] else Corrida.Estado.OK
    finally:
        if token is not None:
            pendientes.reset(token)
    if estado == Corrida.Estado.OK and corrida.posteriores:
        mensaje = f"Se conservan {corrida.posteriores} filas posteriores: falta el tramo final del archivo."
    if estado == Corrida.Estado.FALLO and archivo.name != 'control.json':
        for campo in ('nuevas', 'actualizadas', 'repetidas', 'bajas'):
            totales[campo] = 0
    for campo, valor in totales.items():
        setattr(corrida, campo, valor)
    corrida.fin = timezone.now()
    corrida.estado = estado
    corrida.mensaje = mensaje
    corrida.save()
    return corrida
