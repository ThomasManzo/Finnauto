"""Copia las tres cargas del resumen desde una descarga de Excel."""
from collections import Counter
from datetime import date, datetime
from decimal import InvalidOperation
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from django.db import DataError, IntegrityError, transaction
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from datos.adaptadores.csv_ecommerce import (
    FilaInvalida, clave_con_aparicion, entero, guardar_fila, instante, monto, requerido,
)
from datos.models import Cliente, Corrida, FlexMensual, Moneda, PublicidadMensual, Venta


def texto(valor):
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return "" if valor is None else str(valor).strip()


def importe(valor):
    # Excel exporta números como flotantes, con hasta quince cifras útiles.
    return monto(format(valor, ".15g") if isinstance(valor, float) else texto(valor))


def dia(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    return date.fromisoformat(texto(valor))


def periodo(valor):
    if isinstance(valor, str):
        return date.fromisoformat(requerido(valor) + "-01")
    return dia(valor).replace(day=1)


def mostrador(cliente, fila, apariciones):
    valor_fecha = fila["fecha"]
    fecha = instante((valor_fecha if isinstance(valor_fecha, datetime) else dia(valor_fecha)).isoformat())
    if "ingresos_productos" in fila:
        origen = requerido(texto(fila["id_venta"]))
        bruto, total = importe(fila["ingresos_productos"]), importe(fila["total_neto"])
        estado = requerido(texto(fila["estado"]))
        forma = texto(fila.get("forma_entrega"))
    else:
        origen = requerido(texto(fila["comprobante"]))
        total = importe(fila["total"])
        bruto = total
        estado = "registrada"
        forma = ""
    clave = clave_con_aparicion(apariciones, origen, texto(fila.get("sku")))
    return guardar_fila(Venta, dict(
        cliente=cliente, fuente="Ventas_mostrador", tienda="mostrador", id_externo=clave,
    ), dict(
        fecha=fecha, estado=estado, moneda=Moneda.ARS, canal=Venta.Canal.MOSTRADOR,
        bruto=bruto, total=total, neto_cobrado=total, forma_entrega=forma,
    ))[0]


def flex(cliente, fila, apariciones):
    mes = periodo(fila["periodo"])
    proveedor = requerido(texto(fila["proveedor"]))
    factura = dia(fila["fecha_factura"]) if texto(fila.get("fecha_factura")) else None
    envios = entero(texto(fila["envios"])) if texto(fila.get("envios")) else None
    costo = importe(fila["importe"])
    clave = clave_con_aparicion(apariciones, mes, proveedor.casefold(), factura)
    return guardar_fila(FlexMensual, dict(cliente=cliente, clave=clave), dict(
        periodo=mes, proveedor=proveedor, fecha_factura=factura, envios=envios,
        importe=costo, notas=texto(fila.get("notas")),
    ))[0]


def publicidad(cliente, fila, apariciones):
    mes = periodo(fila["periodo"])
    plataforma = requerido(texto(fila["plataforma"]))
    fuente = texto(fila.get("fuente"))
    costo = importe(fila["importe"])
    clave = clave_con_aparicion(apariciones, mes, plataforma.casefold(), fuente.casefold())
    return guardar_fila(PublicidadMensual, dict(cliente=cliente, clave=clave), dict(
        periodo=mes, plataforma=plataforma, fuente=fuente, importe=costo, notas=texto(fila.get("notas")),
    ))[0]


SOLAPAS = {
    "Ventas_mostrador": (mostrador, (
        {"fecha", "comprobante", "total"},
        {"fecha", "id_venta", "estado", "ingresos_productos", "total_neto"},
    )),
    "Logistica_flex": (flex, ({"periodo", "proveedor", "importe"},)),
    "Publicidad": (publicidad, ({"periodo", "plataforma", "importe"},)),
}


def importar_solapa(cliente, hoja, guardar, formatos):
    filas = enumerate(hoja.values, 1)
    for _ in range(2):
        _, fila = next(filas, (None, ()))
        campos = [texto(valor).casefold() for valor in fila]
        nombres = [campo for campo in campos if campo]
        if len(nombres) == len(set(nombres)) and any(formato <= set(nombres) for formato in formatos):
            break
    else:
        raise FilaInvalida("Falta un encabezado válido.")

    apariciones = Counter()
    totales = Counter()
    muestras = []
    for numero, valores in filas:
        if not any(valor not in ("", None) for valor in valores):
            continue
        totales["leidas"] += 1
        try:
            with transaction.atomic():
                datos = {campo: valor for campo, valor in zip(campos, valores) if campo}
                estado = guardar(cliente, datos, apariciones)
        except (ValueError, TypeError, KeyError, InvalidOperation, DataError, IntegrityError, OverflowError):
            totales["rechazadas"] += 1
            if len(muestras) < 8:
                muestras.append(str(numero))
        else:
            totales[estado] += 1
    return totales, muestras


@transaction.atomic
def importar_cargas(cliente, archivo):
    # Como con los CSV, dos cargas del mismo cliente esperan su turno.
    cliente = Cliente.objects.select_for_update().get(pk=cliente.pk)
    inicio = timezone.now()
    try:
        # También se admite una copia con otro nombre. La corrida identifica la solapa, no la ruta.
        libro = load_workbook(archivo, read_only=True, data_only=True)
    except (OSError, BadZipFile, InvalidFileException, ParseError, ValueError, KeyError):
        libro = None

    corridas = []
    try:
        for nombre, (guardar, formatos) in SOLAPAS.items():
            totales = Counter()
            estado = Corrida.Estado.FALLO
            if libro is None:
                mensaje = "No se pudo abrir el Excel."
            elif nombre not in libro:
                mensaje = "Falta la solapa."
            else:
                try:
                    with transaction.atomic():
                        totales, muestras = importar_solapa(cliente, libro[nombre], guardar, formatos)
                except FilaInvalida as error:
                    mensaje = str(error)
                except (OSError, BadZipFile, ParseError):
                    mensaje = "No se pudo leer la solapa completa."
                else:
                    mensaje = ""
                    estado = Corrida.Estado.OK
                    if muestras:
                        mensaje = f"Filas inválidas en el Excel: {', '.join(muestras)} (hasta 8 ejemplos)."
                        estado = (Corrida.Estado.FALLO if totales["leidas"] == totales["rechazadas"]
                                  else Corrida.Estado.PARCIAL)
            corridas.append(Corrida.objects.create(
                cliente=cliente, fuente=nombre, inicio=inicio, fin=timezone.now(),
                estado=estado, mensaje=mensaje, **totales,
            ))
    finally:
        if libro is not None:
            libro.close()
    return corridas
