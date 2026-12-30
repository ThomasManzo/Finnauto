"""Lee las listas de pendientes de Tango: cada Excel es la foto completa de una empresa en un día. La tesorería, en cambio, trae los últimos meses.

Son los mismos archivos que ya baja `ingestas/tango_live.py`. Acá no se decide qué suma y qué no: se guarda todo como vino.
"""
from collections import Counter, defaultdict
from decimal import InvalidOperation
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import unicodedata

from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from datos.adaptadores.cargas_excel import FALLAS_BASE, sin_avisos_excel
from datos.adaptadores.csv_ecommerce import FilaInvalida, guardar_fila
from datos.cargas import DE_TANGO, TODOS, campos, es_completa, interpretar, partir_tango, seleccionar
from datos.integridad import original, pendientes, publicar
from datos.models import Carga, Cliente, Corrida

# Cómo se llama cada lista en el nombre del archivo.
NOMBRES = {'cobranzas': 'Tango_a_cobrar', 'pagos': 'Tango_a_pagar',
           'cheques terceros': 'Tango_cheques_terceros', 'cheques propios': 'Tango_cheques_propios',
           'tesoreria detalle': 'Tango_tesoreria', 'ventas detalle': 'Tango_ventas'}
NOMBRE = re.compile(r'([a-z0-9]+) (' + '|'.join(NOMBRES) + r') (\d{4}-\d{2}-\d{2})')
# En las facturas se frena si desaparece más de este porcentaje de una foto a otra. En los cheques no hay tope: depositar o endosar
# casi toda la cartera en un día es normal, y ahí solo se frena si la lista viene vacía.
FACTURAS, CHEQUES = (15, .40), (0, 1)
LIMITES = {'Tango_a_cobrar': FACTURAS, 'Tango_a_pagar': FACTURAS, 'Tango_cheques_terceros': CHEQUES, 'Tango_cheques_propios': CHEQUES,
           # Tango no borra comprobantes: los anula con otro. Que falten muchos es una bajada incompleta.
           'Tango_tesoreria': (15, .02), 'Tango_ventas': (15, .02)}
COLUMNAS = {
    'Tango_a_cobrar': {'cliente': 'Razón social', 'codigo': 'Cód. cliente', 'tipo': 'Tipo comprobante', 'comprobante': 'Nro. comprobante',
        'emision': 'Fecha de emisión', 'vencimiento': 'Fecha de vencimiento', 'total': 'Importe al Vencimiento (CTE)',
        'pendiente': 'Importe Pendiente (CTE)', 'condicion': 'Descripción condición de venta', 'numero_interno': 'ID_GVA12'},
    'Tango_a_pagar': {'proveedor': 'Razón social', 'codigo': 'Cód. proveedor', 'tipo': 'Tipo de comprobante', 'comprobante': 'Nro. comprobante',
        'emision': 'Fecha de emisión', 'vencimiento': 'Fecha de vencimiento', 'total': 'Total al vencimiento (CTE)',
        'pendiente': 'Total pendiente (CTE)', 'numero_interno': 'ID_CPA04'},
    'Tango_cheques_terceros': {'cliente': 'Cliente', 'codigo': 'Cód. cliente', 'numero': 'Nro. de cheque', 'banco': 'Banco',
        'fecha': 'Fecha del cheque', 'importe': 'Importe (CTE)', 'estado': 'Estado', 'codigo_estado': 'Cód. estado', 'numero_interno': 'ID_SBA14'},
    'Tango_cheques_propios': {'proveedor': 'Razón social', 'codigo': 'Cód. proveedor', 'numero': 'Nro. de cheque', 'banco': 'Banco',
        'emision': 'Fecha de emisión', 'fecha': 'Fecha del cheque', 'importe': 'Importe mon. cta.', 'estado': 'Estado',
        'codigo_estado': 'Cód. estado', 'cuenta_emision': 'Cuenta emisión', 'numero_interno': 'ID_SBA15'},
    'Tango_tesoreria': {'fecha': 'Fecha', 'tipo': 'Cód. comprobante', 'comprobante': 'Comprobante', 'codigo_cuenta': 'Cód. cuenta', 'cuenta': 'Desc. contable',
        'cuenta_banco': 'Desc. cuenta', 'banco': 'Banco', 'debe': 'Debe (cte) (renglón)', 'haber': 'Haber (cte) (renglón)', 'total': 'Total comp. (cte)',
        'cliente': 'Razón social (encab.)', 'proveedor': 'Proveedor (encab.)', 'cuit_cliente': 'CUIT cliente (encab.)', 'cuit_proveedor': 'CUIT proveedor (encab.)',
        'leyenda': 'Leyenda', 'renglon': 'Renglón', 'numero_interno': 'ID_SBA04'},
    'Tango_ventas': {'fecha': 'Fecha de emisión', 'tipo': 'Tipo comprobante', 'comprobante': 'Nro. comprobante', 'codigo_cliente': 'Cód. cliente', 'cliente': 'Razón social',
        'codigo_vendedor': 'Cód. vendedor', 'vendedor': 'Nombre vendedor', 'codigo_articulo': 'Cód. artículo', 'articulo': 'Descripción', 'provincia': 'Nombre provincia (cliente)',
        'cantidad': 'Cantidad', 'total': 'Total', 'bonificado': 'Total bonificado'},
}

PUEDE_FALTAR = {'Tango_tesoreria': {'proveedor'}, 'Tango_ventas': {'codigo_articulo', 'articulo', 'provincia'}}  # No todas las consultas de Tango traen esa columna.


def simple(texto):
    """Sin acentos, mayúsculas, guiones bajos ni espacios de más."""
    texto = ''.join(c for c in unicodedata.normalize('NFD', str(texto or '')) if not unicodedata.combining(c))
    return ' '.join(texto.casefold().replace('_', ' ').split())


def ultimas(encontradas):
    """De [(clave, foto, ruta)], la foto más nueva de cada clave. Si ese día hay dos archivos distintos no se adivina: se avisa al importar."""
    por_clave = defaultdict(lambda: defaultdict(list))
    for clave, foto, ruta in encontradas:
        por_clave[clave][foto].append(ruta)
    resultado = {}
    for clave, fotos in sorted(por_clave.items()):
        foto = max(fotos)
        rutas = fotos[foto]
        resultado[clave] = foto, rutas[0] if len(rutas) == 1 else lambda rutas=rutas: leer_iguales(rutas)
    return resultado


def leer_iguales(rutas):
    contenidos = [ruta.read_bytes() for ruta in rutas]
    if len({sha256(c).digest() for c in contenidos}) > 1:
        raise FilaInvalida('Hay dos archivos distintos de la misma lista y el mismo día: dejá uno solo.')
    return contenidos[0]


def buscar_fotos(carpeta):
    """La última foto de cada lista y empresa, en la carpeta o un nivel adentro. Lo que tenga otro nombre se ignora."""
    encontradas = []
    carpeta = Path(carpeta)
    for ruta in sorted([*carpeta.glob('*.xlsx'), *carpeta.glob('*/*.xlsx')]):
        partes = NOMBRE.fullmatch(simple(ruta.stem))
        if not partes:
            continue
        try:
            foto = timezone.datetime.strptime(partes[3], '%Y-%m-%d').date()
        except ValueError:
            continue
        encontradas.append((f'{NOMBRES[partes[2]]} {partes[1].upper()}', foto, ruta))
    return ultimas(encontradas)


@sin_avisos_excel()
def leer_lista(cliente, fuente, contenido):
    lista, empresa = partir_tango(fuente)
    libro = load_workbook(BytesIO(contenido), read_only=True, data_only=True)
    try:
        return leer_hoja(cliente, libro.worksheets[0], lista, COLUMNAS[lista], {'empresa': empresa}, opcionales=PUEDE_FALTAR.get(lista, ()))
    finally:
        libro.close()


def anotar_fila(cliente, lista, valores, vistas):
    datos, identidad, fecha = interpretar(lista, valores)
    if TODOS[lista][2] and identidad in vistas:
        raise ValueError('Está repetida.')
    vistas.add(identidad)
    guardar_fila(Carga, dict(cliente=cliente, solapa=lista, clave=''), dict(datos=datos, fecha=fecha, base_identidad=identidad))


def leer_hoja(cliente, hoja, lista, columnas, fijos=None, revisar=None, opcionales=()):
    """Interpreta una hoja entera. Los errores dicen la fila, nunca el dato: puede ser privado."""
    fijos = fijos or {}
    filas = hoja.iter_rows()
    encabezados = [simple(c.value) for c in next(filas, ())]
    lugar = {}
    for campo, columna in columnas.items():
        if campo in opcionales and simple(columna) not in encabezados:
            continue
        if encabezados.count(simple(columna)) != 1:
            raise FilaInvalida(f'Falta la columna «{columna}» o está repetida.')
        lugar[campo] = encabezados.index(simple(columna))
    totales, errores, vistas = Counter(), [], set()
    obligatorios = [c for c, _, requerido in campos(lista) if requerido and c not in fijos]
    mirar = [c for c in obligatorios if c not in ('pendiente', 'importe', 'total', 'bonificado')] if lista in DE_TANGO else list(columnas)
    for numero, celdas in enumerate(filas, 2):
        fila = {campo: celdas[i] for campo, i in lugar.items() if i < len(celdas)}
        # Tango puede agregar renglones de totales: no tienen número interno, nombre ni fecha. En las demás listas se saltea solo el renglón vacío.
        if all(c not in fila or fila[c].value in (None, '') for c in mirar):
            continue
        totales['leidas'] += 1
        try:
            if any(c.data_type == 'e' for c in fila.values()):
                raise ValueError
            valores = {c: celda.value for c, celda in fila.items()}
            if revisar and not revisar(valores):
                raise ValueError
            anotar_fila(cliente, lista, {**fijos, **valores}, vistas)
        except (ValueError, TypeError, InvalidOperation, OverflowError):
            totales['rechazadas'] += 1
            errores.append(str(numero))
    return totales, errores


def importar_foto(cliente, fuente, foto, ruta, confirmar=False):
    return publicar_foto(cliente, fuente, foto, ruta, leer_lista, LIMITES[partir_tango(fuente)[0]], fuente, confirmar)


def sello(corrida):
    """Ata la fecha de la foto a su archivo: la fecha viene del nombre, y sin esto nadie notaría que cambió."""
    p = corrida.parametros
    return sha256('|'.join((corrida.fuente, p.get('foto', ''), p.get('hora', ''), corrida.original.sha256)).encode()).hexdigest()


@transaction.atomic
def publicar_foto(cliente, fuente, foto, ruta, leer, limites, archivo, confirmar=False, hora=''):
    """Publica una foto entera o deja todo como estaba, con el motivo. «archivo» es con qué nombre se guarda el original.

    `ruta` también puede ser una función que devuelve el contenido, cuando no se guarda el archivo entero.
    Si ese archivo sale más de una vez por día, `hora` dice cuál es el último.
    """
    cliente = Cliente.objects.select_for_update().get(pk=cliente.pk)
    inicio = timezone.now()
    corrida = Corrida.objects.create(cliente=cliente, fuente=fuente, inicio=inicio, fin=inicio, estado='fallo', parametros={'foto': str(foto), **({'hora': hora} if hora else {})})
    anterior = Corrida.objects.filter(cliente=cliente, fuente=fuente, estado='ok').order_by('-pk').first()
    totales, mensaje, filas = Counter(), '', []
    token = pendientes.set(filas)
    try:
        contenido = ruta() if callable(ruta) else Path(ruta).read_bytes()
        corrida.original = original(cliente, archivo, contenido)
        corrida.parametros['sello'] = sello(corrida)
        with transaction.atomic():
            if foto > timezone.localdate():
                raise FilaInvalida('La foto tiene una fecha futura.')
            if anterior and 'foto' not in anterior.parametros and not confirmar:
                raise FilaInvalida('Esto ya se carga a mano en el Excel de cargas. Confirmar solo si ahora manda la planilla.')
            if anterior and (str(foto), hora) < (anterior.parametros.get('foto', ''), anterior.parametros.get('hora', '')):
                raise FilaInvalida('La foto es más vieja que la última guardada.')
            totales, errores = leer(cliente, fuente, contenido)
            if errores:
                raise FilaInvalida(f"Filas inválidas en el Excel: {', '.join(errores[:8])}{' y más' if len(errores) > 8 else ''}.")
            if not filas and (not es_completa(archivo) or not anterior and not confirmar):
                # Un tramo vacío no dice nada de lo anterior. Y una primera lista vacía suele ser una bajada mal hecha.
                raise FilaInvalida('La lista vino vacía.' + (' Confirmar solo si de verdad no hay nada.' if es_completa(archivo) else ''))
            _, existentes = seleccionar(cliente, fuente)
            # Lo que trae un tramo de fechas no da de baja lo anterior al tramo.
            resultado = publicar(corrida, filas, existentes, excel=es_completa(archivo), confirmar=confirmar, limites=limites)
            totales = Counter(leidas=totales['leidas'], **resultado)
            corrida.estado = 'ok'
    except FALLAS_BASE:
        raise
    except Exception as error:  # Un Excel roto puede fallar de muchas formas. El mensaje de la biblioteca puede traer datos: no se copia.
        conocido = isinstance(error, FilaInvalida) or str(error).startswith(('La unidad', 'Las bajas'))
        mensaje = str(error) if conocido else 'No se pudo leer el Excel.'
        for campo in ('nuevas', 'actualizadas', 'repetidas', 'bajas'):
            totales[campo] = 0
    finally:
        pendientes.reset(token)
    for campo, valor in totales.items():
        setattr(corrida, campo, valor)
    corrida.fin, corrida.mensaje = timezone.now(), mensaje
    corrida.save()
    return corrida
