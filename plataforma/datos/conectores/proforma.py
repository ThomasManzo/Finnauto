"""Lee una proforma de compra (Excel) en un proceso aparte, igual que `comprobante.py`.

Se busca por el nombre de cada columna y no por el lugar. Los datos bancarios del proveedor no se leen: ahí se corta. Lo que no cierra no se devuelve.
"""
import json
import re
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

FILAS, COLUMNAS, RENGLONES, MEMORIA = 2000, 100, 200, 1024 ** 3
MESES = ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec')
BANCO = re.compile(r'\s*(bank|banking|beneficiary|swift|datos bancarios)', re.I)
TITULOS = {'modelo': r'(factory|item)?(modelo?|item|description)(no|number)?', 'color': r'colou?r', 'unidades': r'(qty|quantity|unidades|cantidad)(pcs|units|sets)?',
           'fob': r'(fob|unit|exw)(us|usd)?(price|unit|unitario|unitprice)?(us|usd)?|price(us|usd)?', 'total': r'(total)?(amount|total)(us|usd)?'}


def filas(ruta):
    if ruta.suffix == '.xls':
        import xlrd
        libro = xlrd.open_workbook(ruta)
        hoja = libro.sheet_by_index(0)
        for n in range(hoja.nrows):
            if n >= FILAS:
                raise ValueError
            yield [xlrd.xldate_as_datetime(c.value, libro.datemode) if c.ctype == xlrd.XL_CELL_DATE else c.value for c in hoja.row(n)[:COLUMNAS]]
        return
    import openpyxl
    libro = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    for n, f in enumerate(libro.worksheets[0].iter_rows(max_col=COLUMNAS, values_only=True)):
        if n < FILAS:
            yield list(f)
        elif any(v not in (None, '') for v in f):
            raise ValueError  # Cortada, parecería una compra entera.


def numero(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str) and re.fullmatch(r'\D*\d{1,3}(\.\d{3})+\D*', v):
        return None  # «1.000» puede ser mil o uno: se completa a mano.
    limpio = str(v) if isinstance(v, (int, float)) else re.sub(r'(?i)us\$|usd|\$|\s', '', str(v))
    if not re.fullmatch(r'\d+(,\d{3})*(\.\d+)?', limpio):
        return None
    try:
        return Decimal(limpio.replace(',', ''))
    except InvalidOperation:
        return None


def dia(v):
    if isinstance(v, datetime):
        return v.date()
    texto = str(v or '')
    try:
        if x := re.search(r'(\d{4})-(\d\d)-(\d\d)', texto):
            return date(*map(int, x.groups()))
        if (x := re.search(r'(\d{1,2})(?:st|nd|rd|th)?[\s,/.-]+([a-z]{3,9})[\s,/.-]+(\d{4})', texto, re.I)) and x[2][:3].lower() in MESES:
            return date(int(x[3]), MESES.index(x[2][:3].lower()) + 1, int(x[1]))
        if (x := re.search(r'([a-z]{3,9})[\s.-]+(\d{1,2})(?:st|nd|rd|th)?[\s,.-]+(\d{4})', texto, re.I)) and x[1][:3].lower() in MESES:
            return date(int(x[3]), MESES.index(x[1][:3].lower()) + 1, int(x[2]))
    except ValueError:
        pass
    return None  # «05/06/2026» puede ser mayo o junio: se completa a mano.


def leer(matriz):
    r, productos, columnas, modelo, total, dudosa, parte = {}, [], None, '', None, False, Decimal(0)
    toda = lambda: sum((Decimal(p['unidades']) * Decimal(p['fob']) for p in productos), Decimal(0))
    for fila in matriz:
        textos = [v.strip() for v in fila if isinstance(v, str) and v.strip()]
        if any(BANCO.match(t) for t in textos):
            break
        junto = ' '.join(textos)
        if textos and 'proveedor' not in r and not re.search(r'invoice', textos[0], re.I):
            r['proveedor'] = textos[0][:120]
        for n, v in enumerate(fila):
            if 'fecha' not in r and re.search(r'\b(pi\s*date|date)\b', str(v or ''), re.I):
                fecha = next((d for x in [v, *fila[n + 1:]] if (d := dia(x))), None)
                if fecha:
                    r['fecha'] = fecha.isoformat()
        if x := re.search(r'lead\s*time\D{0,40}(\d{1,3})\s*(working|business)?', junto, re.I):
            r['demora'], r['habiles'] = int(x[1]), bool(x[2])
        titulos = {}
        for n, v in enumerate(fila):
            limpio = re.sub(r'[^a-z]', '', str(v or '').lower())
            for campo, patron in TITULOS.items():
                if campo not in titulos and limpio and re.fullmatch(patron, limpio):
                    titulos[campo] = n
                    break
        if {'modelo', 'unidades', 'fob'} <= titulos.keys():
            columnas = titulos
            continue
        celda = lambda campo: fila[columnas[campo]] if columnas and campo in columnas and columnas[campo] < len(fila) else None
        for palabra, campo in (('deposit', 'anticipo'), ('balance', 'saldo')):
            if re.search(rf'\d\s*%\s*{palabra}', junto, re.I):
                numeros = [x for v in fila if not (isinstance(v, str) and '%' in v) and (x := numero(v)) is not None]
                if numeros:
                    r[campo] = str(numeros[-1].quantize(Decimal('0.01')))
        if re.search(r'\b(sub)?\s*-?\s*total\b', junto, re.I):
            este = numero(celda('total'))
            if este is not None and productos:
                # Puede ser el total de todo o el de un bloque. Si no es ninguno de los dos, algún renglón no se entendió.
                if abs(este - toda()) > 1 and not (re.search(r'\bsub\s*-?\s*total', junto, re.I) and abs(este - (toda() - parte)) <= 1):
                    return {}
                total, parte = este, toda()
            continue
        unidades, fob = numero(celda('unidades')), numero(celda('fob'))
        escrito = [c for c in (celda('unidades'), celda('fob')) if re.search(r'\d', str(c or ''))]
        if isinstance(celda('fob'), str) and re.fullmatch(r'\D*\d{1,3},\d{3}\D*', celda('fob')):
            fob = None  # «2,500» puede ser dos y medio.
        dudosa = dudosa or bool(escrito) and not (unidades and fob)
        if columnas and unidades and fob:
            modelo = str(celda('modelo') or modelo).strip()  # Un modelo con varios colores se escribe una sola vez.
            suma = numero(celda('total'))
            if unidades != int(unidades) or suma is not None and abs(unidades * fob - suma) > 1:
                return {}
            productos.append(dict(modelo=modelo[:60], color=str(celda('color') or '').strip()[:30], unidades=str(int(unidades)), fob=str(fob)))
    suma = toda()
    # Si un renglón no se entendió, el total no da: es mejor que lo complete una persona. Lo último que se leyó tiene que ser un total.
    if not productos or len(productos) > RENGLONES or total is None and dudosa or total is not None and suma != parte:
        return {}
    if 'anticipo' in r and 'saldo' in r and abs(Decimal(r['anticipo']) + Decimal(r['saldo']) - suma) > 1:
        del r['anticipo'], r['saldo']
    return dict(r, productos=productos)


def main():
    carpeta = Path(sys.argv[1])
    try:  # Un archivo chico puede ocupar muchísimo al abrirlo. En la Mac este tope no existe.
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORIA, MEMORIA))
    except (ImportError, ValueError, OSError):
        pass
    try:
        resultado = leer(filas(next(carpeta.glob('archivo.*'))))
    except Exception:  # Lo que tenga adentro el archivo no se muestra ni se anota.
        resultado = {}
    (carpeta / 'resultado.json').write_text(json.dumps(resultado))


if __name__ == '__main__':
    main()
