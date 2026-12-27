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
    # Validamos antes de abrir el libro: un error no deja un archivo a medias.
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
    # Una sola lectura: si justo se está importando, lo controlado y lo escrito son las mismas filas.
    filas = [convertir(fila, numero) for numero, fila in enumerate(consulta.iterator(), 2)]
    if len(filas) >= MAX_FILAS:
        raise ValueError('Hay más filas de las que entran en Excel. Acotá los filtros.')
    libro = Workbook(write_only=True)
    hoja = libro.create_sheet('Datos')
    hoja.freeze_panes = 'A2'
    encabezado = []
    for _, titulo, _ in tabla.columnas:
        celda = WriteOnlyCell(hoja, value=titulo)
        celda.font = Font(bold=True)
        encabezado.append(celda)
    hoja.append(encabezado)
    for fila in filas:
        celdas = []
        for dato, (_, _, tipo) in zip(fila, tabla.columnas):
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
