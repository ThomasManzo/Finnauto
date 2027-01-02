"""Copia las cargas del resumen desde una descarga de Excel."""
from collections import Counter
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import warnings
import zipfile
from datos.integridad import original, pendientes, publicar
from datetime import date, datetime
from decimal import InvalidOperation
from functools import partial

from django.core.exceptions import ValidationError
from django.db import (DataError, IntegrityError, InterfaceError, InternalError, OperationalError,
                       ProgrammingError, transaction)
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from openpyxl.worksheet._reader import FORMULA_TAG, VALUE_TAG, WorkSheetParser

from datos.adaptadores.csv_ecommerce import (
    FilaInvalida, clave_con_aparicion, entero, guardar_fila, huella, instante, monto, requerido,
)
from datos.cargas import ESQUEMAS, OPCIONALES, campos as campos_carga, interpretar, normalizar, seleccionar
from datos.models import Carga, Cliente, Corrida, FlexMensual, Moneda, PublicidadMensual, Venta

# Si falla la base, se corta todo y se reintenta. No es un problema del Excel.
FALLAS_BASE = (OperationalError, InterfaceError, InternalError, ProgrammingError)


@contextmanager
def sin_avisos_excel():
    """La biblioteca de Excel escribe el valor de la celda en sus avisos: puede ser un dato privado."""
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore', module='openpyxl')
        yield


PESO_ABIERTO, CELDAS, RENGLONES = 400 * 2**20, 30_000_000, 50_000


def abrir_excel(contenido):
    """Un Excel chico puede ocupar muchísimo al abrirlo, o decir que tiene un millón de renglones: se mira antes de recorrerlo."""
    with zipfile.ZipFile(BytesIO(contenido)) as z:
        if sum(x.file_size for x in z.infolist()) > PESO_ABIERTO:
            raise FilaInvalida('El Excel es demasiado grande.')
    libro = load_workbook(BytesIO(contenido), read_only=True, data_only=True)
    if any((h.max_row or 0) * (h.max_column or 0) > CELDAS for h in libro.worksheets):
        libro.close()
        raise FilaInvalida('El Excel es demasiado grande.')
    return libro


class LectorFormulas(WorkSheetParser):
    """Anota las fórmulas que el archivo trae sin resultado; las que dieron vacío no cuentan."""
    def parse_cell(self, element):
        celda = super().parse_cell(element)
        if element.find(FORMULA_TAG) is not None and celda['value'] is None:
            # Un vacío legítimo viene marcado como texto y con su resultado en blanco.
            if element.get('t') != 'str' or element.find(VALUE_TAG) is None:
                self.sin_resultado.add((celda['row'], celda['column']))
        return celda


def formulas_sin_resultado(hoja):
    with hoja._get_source() as origen:
        lector = LectorFormulas(origen, hoja._shared_strings, data_only=True)
        lector.sin_resultado = set()
        for _ in lector.parse():
            pass
    return lector.sin_resultado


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


def mostrador(cliente, fila, apariciones, numero, *, origen_rango=None):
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
    fuente = "Ventas_mostrador"
    if origen_rango is None:
        clave = clave_con_aparicion(apariciones, origen, texto(fila.get("sku")))
    else:
        # La misma fila puede venir en dos rangos que se superponen.
        fuente = "Mostrador_historico"
        clave = f"historico-{huella(*origen_rango, numero)}"
    return guardar_fila(Venta, dict(
        cliente=cliente, fuente=fuente, tienda="mostrador", id_externo=clave,
    ), dict(
        base_identidad=huella(origen, texto(fila.get("sku"))) if origen_rango is None else clave,
        fecha=fecha, estado=estado, moneda=Moneda.ARS, canal=Venta.Canal.MOSTRADOR,
        bruto=bruto, total=total, neto_cobrado=total, forma_entrega=forma,
    ))[0]


def flex(cliente, fila, apariciones, _numero):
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


def publicidad(cliente, fila, apariciones, _numero):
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

# Orden fijo del bloque de Ventas que apila el tablero. El rango lleva solo filas de datos.
CAMPOS_VENTAS_HISTORICAS = (
    "fecha", "estado", "sku", "unidades", "canal", "sku_conocido", "mes", "id_venta",
    "id_grupo", "ingresos_productos", "cargos", "ingresos_envio", "costos_envio",
    "descuentos", "reembolsos", "otros_cargos", "total_neto", "forma_entrega",
    "provincia", "tiene_cuotas", "publicidad", "parte", "descuadrada", "neto_confirmado",
)


def importar_manual(cliente, libro, nombre, detalle):
    filas = enumerate(libro[nombre].iter_rows(), 1)
    definicion = campos_carga(nombre)
    obligatorios = {c.casefold() for c, _, requerido in definicion if requerido}
    conocidos = {c.casefold() for c, _, _ in definicion}
    sin_resultado = formulas_sin_resultado(libro[nombre])
    hay_contenido = bool(sin_resultado)
    for _ in range(2):
        numero, celdas = next(filas, (0, ()))
        hay_contenido |= any(c.value not in (None, '') for c in celdas)
        encabezados = [texto(c.value).casefold() for c in celdas]
        if obligatorios <= set(encabezados):
            if any(encabezados.count(c) > 1 for c in conocidos & set(encabezados)):
                raise FilaInvalida(f'Columnas repetidas en fila {numero}.')
            break
    else:
        if not hay_contenido and not any(c.value not in (None, '') for _, fila in filas for c in fila):
            return Counter(), []
        raise FilaInvalida('Falta un encabezado obligatorio en las filas 1 o 2.')
    # Con un título roto no se sabe qué columna era: seguir borraría ese dato en todas las filas.
    if any(c.data_type == 'e' for c in celdas) or any(f == numero for f, _ in sin_resultado):
        raise FilaInvalida(f'Hay un encabezado con error en fila {numero}.')
    detalle['columnas_desconocidas'] = [texto(c.value) for c in celdas
        if texto(c.value) and texto(c.value).casefold() not in conocidos
        and 'en pesos' not in texto(c.value).casefold()]
    avisos = {}
    claves, totales, errores = {}, Counter(), []
    referencias = {
        'sku': {normalizar(d.datos['sku']) for d in Carga.objects.filter(cliente=cliente, solapa='Productos')},
        'contenedor': {normalizar(d.datos['contenedor']) for d in Carga.objects.filter(cliente=cliente, solapa='Contenedores')},
    }
    for numero, celdas in filas:
        fila = {c: celda for c, celda in zip(encabezados, celdas) if c in conocidos}
        incompleta = any((numero, columna) in sin_resultado
                         for columna, c in enumerate(encabezados, 1) if c in conocidos)
        if not incompleta and not any(c.value not in (None, '') for c in fila.values()):
            continue
        totales['leidas'] += 1
        try:
            if incompleta or any(c.data_type == 'e' for c in fila.values()):
                raise ValueError('Celda con error o fórmula sin resultado.')
            datos, identidad, fecha = interpretar(nombre, {c: celda.value for c, celda in fila.items()})
            if ESQUEMAS[nombre][2] and identidad in claves:
                errores.extend([str(claves[identidad]), str(numero)])
                totales['rechazadas'] += 1
                continue
            claves[identidad] = numero
            for campo, catalogo in referencias.items():
                if campo in datos and nombre not in ('Productos', 'Contenedores') and normalizar(datos[campo]) not in catalogo:
                    avisos.setdefault(campo + '_desconocido', []).append(numero)
            if nombre == 'Deudas' and bool(datos['pagada']) != bool(datos['fecha_pago']):
                avisos.setdefault('pago_sin_coincidencia', []).append(numero)
            guardar_fila(Carga, dict(cliente=cliente, solapa=nombre, clave=''),
                         dict(datos=datos, fecha=fecha, base_identidad=identidad))
        except (ValueError, TypeError, InvalidOperation, OverflowError):
            errores.append(str(numero))
            totales['rechazadas'] += 1
    detalle['avisos'] = {nombre: {'cantidad': len(filas), 'filas': filas} for nombre, filas in avisos.items()}
    return totales, list(dict.fromkeys(errores))


SOLAPAS.update({nombre: (None, None) for nombre in ESQUEMAS})


def importar_solapa(cliente, libro, nombre, guardar, formatos, detalle=None):
    if nombre not in libro:
        raise FilaInvalida("Falta la solapa.")
    if nombre in ESQUEMAS:
        return importar_manual(cliente, libro, nombre, detalle if detalle is not None else {})
    filas = enumerate(libro[nombre].values, 1)
    hay_contenido = False
    for _ in range(2):
        _, fila = next(filas, (None, ()))
        hay_contenido |= any(valor not in (None, "") for valor in fila)
        campos = [texto(valor).casefold() for valor in fila]
        nombres = [campo for campo in campos if campo]
        if len(nombres) == len(set(nombres)) and any(formato <= set(nombres) for formato in formatos):
            break
    else:
        if not hay_contenido and not any(v not in (None, "") for _, fila in filas for v in fila):
            return Counter(), []
        raise FilaInvalida("Falta un encabezado válido.")
    return importar_filas(cliente, filas, campos, guardar)


def importar_rango(cliente, libro, referencia):
    nombre, separador, rango = referencia.rpartition("!")
    if nombre.startswith("'") and nombre.endswith("'"):
        nombre = nombre[1:-1].replace("''", "'")
    if not separador or not nombre:
        raise FilaInvalida("Indicá el rango como Hoja!B5:Y9.")
    try:
        izquierda, arriba, derecha, abajo = range_boundaries(rango)
    except ValueError:
        raise FilaInvalida("El rango de celdas no es válido.") from None
    if (None in (izquierda, arriba, derecha, abajo)
            or derecha - izquierda + 1 != len(CAMPOS_VENTAS_HISTORICAS)
            or not 1 <= arriba <= abajo <= 1048576 or derecha > 16384 or abajo - arriba >= RENGLONES):
        raise FilaInvalida("Indicá un rango de 24 columnas con filas de inicio y fin válidas.")
    if nombre.strip().casefold() == "capital":
        raise FilaInvalida("Capital no se importa, tampoco por rango.")
    if nombre not in {hoja.title for hoja in libro.worksheets}:
        raise FilaInvalida("Falta la solapa del rango.")

    hoja = libro[nombre]
    filas = hoja.iter_rows(min_row=arriba, max_row=abajo, min_col=izquierda, max_col=derecha, values_only=True)
    guardar = partial(mostrador, origen_rango=(nombre, izquierda))
    return importar_filas(cliente, enumerate(filas, arriba), CAMPOS_VENTAS_HISTORICAS, guardar)


def importar_filas(cliente, filas, campos, guardar):
    apariciones = Counter()
    totales = Counter()
    muestras = []
    for numero, valores in filas:
        if not any(valor not in ("", None) for valor in valores):
            continue
        totales["leidas"] += 1
        try:
            # Acá la fila solo se interpreta. La base se toca después, con la unidad completa.
            datos = {campo: valor for campo, valor in zip(campos, valores) if campo}
            estado = guardar(cliente, datos, apariciones, numero)
        except (ValueError, TypeError, KeyError, IndexError, ValidationError, InvalidOperation, DataError, IntegrityError, OverflowError):
            totales["rechazadas"] += 1
            if len(muestras) < 8:
                muestras.append(str(numero))
        else:
            totales[estado] += 1
    return totales, muestras


def identidad_rango(referencia):
    nombre, _, rango = referencia.rpartition('!')
    if nombre.startswith("'") and nombre.endswith("'"):
        nombre = nombre[1:-1].replace("''", "'")
    try:
        return huella(nombre, *range_boundaries(rango))[:24]
    except ValueError:
        return huella(referencia)[:24]


def claves_rango(referencia):
    nombre, _, rango = referencia.rpartition('!')
    if nombre.startswith("'") and nombre.endswith("'"):
        nombre = nombre[1:-1].replace("''", "'")
    izquierda, arriba, derecha, abajo = range_boundaries(rango)
    return [f"historico-{huella(nombre, izquierda, fila)}" for fila in range(arriba, abajo + 1)]


@transaction.atomic
@sin_avisos_excel()
def importar_cargas(cliente, archivo, rangos_mostrador=(), confirmar=(), informes=None):
    cliente = Cliente.objects.select_for_update().get(pk=cliente.pk)
    inicio = timezone.now()
    copia = None
    try:
        contenido = Path(archivo).read_bytes()
        copia = original(cliente, 'cargas.xlsx', contenido)
        libro = abrir_excel(contenido)
    except FALLAS_BASE:
        raise
    except Exception:  # Un Excel roto puede fallar de muchas formas: el original ya quedó guardado.
        libro = None
    cargas = [(nombre, partial(importar_solapa, nombre=nombre, guardar=guardar, formatos=formatos), None)
              for nombre, (guardar, formatos) in SOLAPAS.items()]
    cargas.extend((f'Mostrador_historico {identidad_rango(ref)}', partial(importar_rango, referencia=ref), ref)
                  for ref in rangos_mostrador)
    corridas = []
    if informes is not None and libro is not None:
        informes.extend(f'{nombre}: no está' for nombre in ESQUEMAS if nombre not in libro and nombre not in OPCIONALES)
        if 'Capital' in libro:
            informes.append('Capital: omitida a propósito')
    # Todos los frenos miran la misma foto, aun cuando los rangos se pisan.
    inicial = list(Venta.todos.filter(cliente=cliente, fuente='Mostrador_historico'))
    try:
        for nombre, cargar, referencia in cargas:
            if libro is not None and nombre in ESQUEMAS and nombre not in libro:
                continue
            corrida = Corrida.objects.create(cliente=cliente, fuente=nombre, inicio=inicio, fin=inicio,
                estado='fallo', original=copia, parametros={'rangos_mostrador': list(rangos_mostrador), 'rango': referencia})
            totales, mensaje = Counter(), ''
            filas = []
            token = pendientes.set(filas)
            try:
                with transaction.atomic():
                    if libro is None:
                        raise FilaInvalida('No se pudo abrir el Excel.')
                    anterior = Corrida.objects.filter(cliente=cliente, fuente=nombre, estado='ok').order_by('-pk').first()
                    if anterior and 'foto' in anterior.parametros and nombre not in confirmar:
                        raise FilaInvalida('Esto ya se trae de la planilla del cliente. Confirmar solo si ahora manda el Excel de cargas.')
                    totales, muestras = (cargar(cliente, libro, detalle=corrida.parametros)
                                         if nombre in ESQUEMAS else cargar(cliente, libro))
                    if muestras:
                        limite = "" if nombre in ESQUEMAS else " (hasta 8 ejemplos)"
                        raise FilaInvalida(f"Filas inválidas en el Excel: {', '.join(muestras)}{limite}.")
                    modelo, existentes = seleccionar(cliente, 'Mostrador_historico' if referencia else nombre)
                    if referencia:
                        existentes = existentes.filter(id_externo__in=claves_rango(referencia))
                    if referencia:
                        claves = set(claves_rango(referencia))
                        publicar(corrida, filas, [d for d in inicial if d.id_externo in claves],
                                 excel=True, confirmar=referencia in confirmar, solo_validar=True)
                    resultado = publicar(corrida, filas, existentes, excel=True,
                                         confirmar=bool(referencia) or nombre in confirmar)
                    corrida.parametros['confirmar_bajas'] = (referencia or nombre) in confirmar
                    totales = Counter(leidas=totales['leidas'], **resultado)
                    corrida.estado = 'ok'
            except FALLAS_BASE:
                raise
            except Exception as error:  # Una hoja ilegible queda en fallo y no frena a las otras.
                mensaje = str(error) if isinstance(error, FilaInvalida) or str(error).startswith(('La unidad', 'Las bajas')) else 'No se pudo publicar la unidad completa.'
                for campo in ('nuevas', 'actualizadas', 'repetidas', 'bajas'):
                    totales[campo] = 0
            finally:
                pendientes.reset(token)
            for campo, valor in totales.items():
                setattr(corrida, campo, valor)
            corrida.fin, corrida.mensaje = timezone.now(), mensaje
            corrida.save()
            corridas.append(corrida)
    finally:
        if libro is not None:
            libro.close()
    return corridas
