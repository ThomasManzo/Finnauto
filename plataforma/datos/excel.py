"""Descargas completas, sin fórmulas ni redondeos silenciosos de Excel."""
from io import BytesIO
from decimal import Decimal
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from .tablas import valor

MAX_FILAS = 1048576


def exportar(tabla, consulta):
    if consulta.count() >= MAX_FILAS:
        raise ValueError('Hay más filas de las que entran en Excel. Acotá los filtros.')
    def convertir(fila, numero):
        resultado = []
        for campo, titulo, tipo in tabla.columnas:
            dato = valor(fila, campo, tipo)
            donde = f'Fila {numero}, columna {titulo}: '
            if isinstance(dato, bool):
                dato = 'Sí' if dato else 'No'
            if isinstance(dato, str):
                dato = ILLEGAL_CHARACTERS_RE.sub('', dato)
                if len(dato) > 32767:
                    raise ValueError(donde + 'el texto supera los 32.767 caracteres.')
            if isinstance(dato, Decimal):
                if not dato.is_finite() or len(''.join(map(str, dato.as_tuple().digits)).rstrip('0')) > 15 or dato.adjusted() >= 15:
                    raise ValueError(donde + 'el número supera las 15 cifras de Excel.')
            resultado.append(dato)
        return resultado
    libro = Workbook(write_only=True)
    hoja = libro.create_sheet('Datos')
    hoja.freeze_panes = 'A2'
    encabezado = []
    for _, titulo, _ in tabla.columnas:
        celda = WriteOnlyCell(hoja, value=titulo)
        celda.font = Font(bold=True)
        encabezado.append(celda)
    hoja.append(encabezado)
    # De a una, sin juntarlas: la biblioteca las va dejando en el disco. Si una no sirve, no se entrega nada.
    for numero, fila in enumerate(consulta.iterator(), 2):
        if numero > MAX_FILAS:
            raise ValueError('Hay más filas de las que entran en Excel. Acotá los filtros.')
        celdas = []
        for dato, (_, _, tipo) in zip(convertir(fila, numero), tabla.columnas):
            celda = WriteOnlyCell(hoja, value=dato)
            if isinstance(dato, str):
                celda.data_type = 's'
            if tipo in ('f', 'h', 'p'):
                celda.number_format = {'f': 'dd/mm/yyyy', 'h': 'dd/mm/yyyy hh:mm', 'p': 'mm/yyyy'}[tipo]
            celdas.append(celda)
        hoja.append(celdas)
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()
