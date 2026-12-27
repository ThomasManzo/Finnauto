"""De cada reporte de Mercado Pago, solo las columnas que usan las cuentas. Lo demás puede traer datos de quien pagó."""
import csv
import hashlib
import io

LIBERACIONES = ('DATE', 'DESCRIPTION', 'SOURCE_ID', 'NET_CREDIT_AMOUNT', 'NET_DEBIT_AMOUNT', 'BALANCE_AMOUNT', 'PAYMENT_METHOD', 'BUSINESS_UNIT')
LIQUIDACIONES = ('SOURCE_ID', 'TRANSACTION_TYPE', 'PAYMENT_METHOD_TYPE', 'TRANSACTION_AMOUNT', 'FEE_AMOUNT', 'TAXES_AMOUNT', 'REAL_AMOUNT',
                 'TRANSACTION_DATE', 'SETTLEMENT_DATE', 'MONEY_RELEASE_DATE', 'BUSINESS_UNIT', 'SUB_UNIT')
# Dos movimientos que solo difieren en una columna que no guardamos siguen siendo dos. Esta huella del renglón entero los distingue.
HUELLA = 'HUELLA_RENGLON'


def huella(registro):
    return hashlib.sha256(repr(sorted((str(k), str(v)) for k, v in registro.items())).encode()).hexdigest()


def filas_cortas(encabezados, registros, columnas):
    if not {'SOURCE_ID', 'REAL_AMOUNT'} <= set(encabezados) and not {'DATE', 'BALANCE_AMOUNT'} <= set(encabezados):
        raise ValueError('Formato inesperado al guardar lo bajado.')
    if set(encabezados) <= {*columnas, HUELLA}:
        return None  # No sobra ninguna columna, o ya estaba recortado.
    quedan = [c for c in columnas if c in encabezados]
    con_huella = columnas is LIQUIDACIONES
    filas = [[r.get(c) for c in quedan] + [huella(r)] * con_huella
             for r in registros if any(v not in (None, '') for v in r.values())]
    return quedan + [HUELLA] * con_huella, filas


def reporte(contenido, columnas, excel=False):
    if excel:
        import openpyxl
        hoja = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True).active.iter_rows(values_only=True)
        encabezados = [str(c) for c in next(hoja, ())]
        cortas = filas_cortas(encabezados, (dict(zip(encabezados, r)) for r in hoja), columnas)
        if cortas is None:
            return contenido
        libro, salida = openpyxl.Workbook(), io.BytesIO()
        for fila in [cortas[0], *cortas[1]]:
            libro.active.append(fila)
        libro.save(salida)
        return salida.getvalue()
    texto = contenido.decode('utf-8-sig')
    primero = texto.split('\n', 1)[0]
    separador = max(';,\t', key=primero.count)
    lector = csv.DictReader(io.StringIO(texto, newline=''), delimiter=separador)
    encabezados = lector.fieldnames or []
    cortas = filas_cortas(encabezados, lector, columnas)
    if cortas is None:
        return contenido
    salida = io.StringIO(newline='')
    escritor = csv.writer(salida, delimiter=separador, lineterminator='\n')
    escritor.writerows([cortas[0], *cortas[1]])
    return salida.getvalue().encode('utf-8')
