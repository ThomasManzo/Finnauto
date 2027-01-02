"""Lee en un proceso aparte lo que se baja de ARCA: «Mis Comprobantes» (Excel o CSV) y la declaración de IVA (el PDF del F.2051).

Recibe una carpeta con `archivo.<csv|xlsx|pdf>` y deja `resultado.json`. Un archivo que no cierra se rechaza entero: con un renglón de menos, el IVA da mal.
"""
import csv
import io
import json
import re
import sys
import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

RENGLONES, PAGINAS, MEMORIA = 60000, 20, 1024 ** 3
CENTAVO, CERO = Decimal('0.01'), Decimal(0)
NO_SE_RECONOCE = 'No reconozco este archivo. Subí los comprobantes emitidos o recibidos como los da ARCA, o el PDF de la declaración de IVA.'
NO_CIERRA = 'El renglón {} no cierra: el neto más el IVA no da el total. Bajalo de nuevo de ARCA.'
# El mismo dato se llama distinto en el Excel y en el CSV.
COLUMNAS = dict(fecha=('fecha', 'fecha de emision'), tipo=('tipo', 'tipo de comprobante'), punto=('punto de venta',), numero=('numero desde',), hasta=('numero hasta',),
                cambio=('tipo cambio',), moneda=('moneda',), neto=('neto gravado total', 'imp neto gravado total'), no_gravado=('neto no gravado', 'imp neto no gravado'),
                exento=('op exentas', 'imp op exentas'), otros=('otros tributos',), iva=('total iva', 'iva'), total=('imp total',))
EMISOR = dict(doc=('nro doc emisor',), nombre=('denominacion emisor',))
RECEPTOR = dict(doc=('nro doc receptor',), nombre=('denominacion receptor',))
PESOS = ('$', 'ARS', 'PES')
NOTAS_DE_CREDITO = {3, 8, 13, 21, 38, 43, 44, 48, 53, 90, 110, 112, 113, 114, 119, 203, 208, 213}
# Letras B y C: no dan IVA para descontar, y al que las recibe ARCA le puede pasar solo el total.
SIN_CREDITO = {6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 18, 25, 26, 28, 29, 35, 36, 40, 41, 42, 43, 44, 46, 47, 61, 64, 68, 82, 83, 111, 113, 114, 116, 117, 206, 207, 208, 211, 212, 213}


class Problema(Exception):
    """Algo que se le puede decir tal cual a quien subió el archivo."""


def liso(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9%,]+', ' ', texto).split())


def numero(valor):
    """«1.234,56», «1234.56» y 1234.56 son lo mismo. Vacío es cero."""
    if valor is None or valor == '':
        return CERO
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return Decimal(str(valor))
    texto = re.sub(r'[\s$]', '', str(valor))
    if ',' in texto and '.' in texto:
        miles = '.' if texto.rfind(',') > texto.rfind('.') else ','
        texto = texto.replace(miles, '')
    texto = texto.replace(',', '.')
    if not re.fullmatch(r'-?\d+(\.\d+)?', texto, re.ASCII):
        raise ValueError
    return Decimal(texto)


def entero(valor):
    if isinstance(valor, str) and valor.strip():
        valor = valor.strip()
        if x := re.fullmatch(r'(\d\d)-(\d{8})-(\d)', valor):  # Un CUIT con guiones.
            valor = ''.join(x.groups())
        if not re.fullmatch(r'\d+(\.0+)?', valor, re.ASCII):
            raise ValueError
    n = numero(valor.strip() if isinstance(valor, str) else valor)
    if n != int(n) or n < 0:
        raise ValueError
    return int(n)


def tipo_de(valor):
    """El CSV dice «1» y el Excel «1 - Factura A»."""
    n = entero(re.sub(r'\s*-\s*\D.*', '', valor) if isinstance(valor, str) else valor)
    if not n:
        raise ValueError
    return n


def dia(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    if x := re.fullmatch(r'(\d{4})-(\d\d)-(\d\d)', texto):
        return date(int(x[1]), int(x[2]), int(x[3]))
    x = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{4})', texto)
    if not x:
        raise ValueError
    return date(int(x[3]), int(x[2]), int(x[1]))


def filas_csv(contenido):
    try:
        texto = contenido.decode('utf-8-sig')
    except UnicodeDecodeError:
        texto = contenido.decode('cp1252')
    return csv.reader(io.StringIO(texto, newline=''), delimiter=';' if texto.split('\n', 1)[0].count(';') > 5 else ',')


def filas_excel(ruta):
    from openpyxl import load_workbook
    libro = load_workbook(ruta, read_only=True, data_only=True)
    try:
        yield from libro.worksheets[0].iter_rows(values_only=True)
    finally:
        libro.close()


def ubicar(encabezado):
    """De qué lado es y en qué columna está cada dato."""
    nombres = [liso(c) for c in encabezado]
    lado, otro = ('compras', EMISOR) if 'denominacion emisor' in nombres else ('ventas', RECEPTOR)
    lugares = {}
    for campo, posibles in (COLUMNAS | otro).items():
        donde = [n for n, nombre in enumerate(nombres) if nombre in posibles]
        if len(donde) == 1:
            lugares[campo] = donde[0]
        elif donde or campo not in ('hasta', 'cambio', 'otros'):
            return None
    lugares['propio'] = nombres.index('nro doc receptor') if lado == 'compras' and 'nro doc receptor' in nombres else None
    return lado, lugares


def comprobantes(filas):
    lado = lugares = None
    cuit, juntos, propios = '', [], set()
    for n, fila in enumerate(filas, 1):
        if n > RENGLONES:
            raise Problema('El archivo trae demasiados comprobantes. Bajá un período más corto.')
        if not any(c not in (None, '') for c in fila):
            continue
        if lugares is None:
            if x := re.search(r'CUIT\s*:?\s*(\d{11})\b', ' '.join(str(c) for c in fila if c)):
                cuit = x[1]
            if ubicado := ubicar(fila):
                lado, lugares = ubicado
            elif n > 10:
                raise Problema(NO_SE_RECONOCE)
            continue
        dato = lambda campo: fila[lugares[campo]] if campo in lugares and lugares[campo] is not None and lugares[campo] < len(fila) else None
        try:
            if dato('total') in (None, ''):  # Un renglón cortado parecería una factura de cero.
                raise ValueError
            x = {c: numero(dato(c)) for c in ('neto', 'no_gravado', 'exento', 'otros', 'iva', 'total')}
            emitido, tipo, punto, desde = dia(dato('fecha')), tipo_de(dato('tipo')), entero(dato('punto')), entero(dato('numero'))
            hasta, cambio, doc = entero(dato('hasta') or desde), numero(dato('cambio')), str(entero(dato('doc')) or '')
        except (ValueError, InvalidOperation):
            raise Problema(f'No pude leer el renglón {n}. Bajalo de nuevo de ARCA.') from None
        if not desde or hasta < desde:
            raise Problema(f'No pude leer el renglón {n}. Bajalo de nuevo de ARCA.')
        if tipo in NOTAS_DE_CREDITO and x['total'] < 0:  # Ya se sabe que resta: el signo contaría dos veces.
            x = {c: -v for c, v in x.items()}
        if min(x['total'], x['neto'], x['iva']) < 0:
            raise Problema(f'El renglón {n} tiene un importe negativo. Bajalo de nuevo de ARCA.')
        if (tipo not in SIN_CREDITO or any(x[c] for c in ('neto', 'no_gravado', 'exento', 'iva'))) and abs(x['neto'] + x['no_gravado'] + x['exento'] + x['otros'] + x['iva'] - x['total']) > Decimal('0.05'):
            raise Problema(NO_CIERRA.format(n))
        moneda = str(dato('moneda') or '$').strip().upper()
        if not dato('moneda') and cambio not in (0, 1):
            raise Problema(f'El renglón {n} no dice en qué moneda está.')
        if moneda in PESOS:
            cambio = Decimal(1)
        elif cambio <= 0 or cambio == 1:
            raise Problema(f'El renglón {n} está en otra moneda y no dice el tipo de cambio.')
        if lugares['propio'] is not None:
            propios.add(str(entero(dato('propio')) or ''))
        en_pesos = lambda v: str((v * cambio).quantize(CENTAVO, ROUND_HALF_UP))
        juntos.append(dict(fecha=emitido.isoformat(), tipo=tipo, punto=punto, numero=desde, hasta=hasta, doc=doc, nombre=' '.join(str(dato('nombre') or '').split())[:120],
                           neto=en_pesos(x['neto']), iva=en_pesos(x['iva']), otros=en_pesos(x['otros']), total=en_pesos(x['total']), moneda='ARS' if moneda in PESOS else moneda[:3]))
    if lugares is None:
        raise Problema(NO_SE_RECONOCE)
    if not juntos:
        raise Problema('El archivo no tiene comprobantes.')
    propios.discard('')
    if len(propios | ({cuit} if cuit else set())) > 1:
        raise Problema('El archivo trae comprobantes de más de una empresa.')
    return dict(lado=lado, cuit=cuit or next(iter(propios), ''), datos=juntos)


# --- La declaración ---------------------------------------------------------------------------

PLATA = r'\s*\$?\s*(-?[\d.]+,\d\d)'
RENGLONES_DJ = dict(debito='Total del débito fiscal del período', credito='Total del crédito fiscal del período', tecnico_anterior='Saldo técnico a favor del contribuyente del período anterior',
                    arca='Saldo técnico a favor de ARCA', tecnico=r'Saldo técnico a favor del contribuyente(?! del)', libre_anterior='Saldo a favor de libre disponibilidad del período anterior neto de usos',
                    a_cuenta='Total de retenciones, percepciones y pagos a cuenta neto de restituciones')


def declaracion(texto):
    texto = ' '.join(texto.split())
    periodo, cuit = re.search(r'Período (20\d\d)(0[1-9]|1[0-2])\b', texto), re.search(r'CUIT (\d\d)-(\d{8})-(\d)\b', texto)
    if 'IMPUESTO AL VALOR AGREGADO' not in texto.upper() or not periodo or not cuit:
        raise Problema(NO_SE_RECONOCE)
    x = {}
    for campo, rotulo in RENGLONES_DJ.items():
        # Un mismo renglón puede estar en las dos partes de la hoja: tiene que decir lo mismo.
        vistos = {numero(v) for v in re.findall(rotulo + PLATA, texto)}
        if len(vistos) != 1:
            raise Problema('No pude leer todos los importes de la declaración de IVA.')
        x[campo] = vistos.pop()
    if x['debito'] - x['credito'] - x['tecnico_anterior'] != x['arca'] - x['tecnico']:
        raise Problema('Los importes de la declaración de IVA no cierran entre sí.')
    queda = x['arca'] - x['libre_anterior'] - x['a_cuenta']
    x.update(pagar=max(queda, CERO), libre=max(-queda, CERO))
    mes = f'{periodo[1]}-{periodo[2]}-01'
    return dict(lado='declaracion', cuit=''.join(cuit.groups()), mes=mes, datos={k: str(v) for k, v in x.items()})


def leer(carpeta):
    ruta = next(carpeta.glob('archivo.*'))
    if ruta.suffix == '.pdf':
        from pypdf import PdfReader
        hojas = PdfReader(ruta).pages
        if len(hojas) > PAGINAS:
            raise Problema(NO_SE_RECONOCE)
        return declaracion('\n'.join(p.extract_text() or '' for p in hojas))
    return comprobantes(filas_excel(ruta) if ruta.suffix == '.xlsx' else filas_csv(ruta.read_bytes()))


def main():
    carpeta = Path(sys.argv[1])
    try:  # Un archivo chico puede ocupar muchísimo al abrirlo. En la Mac este tope no existe.
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORIA, MEMORIA))
    except (ImportError, ValueError, OSError):
        pass
    try:
        resultado = leer(carpeta)
    except Problema as error:
        resultado = dict(error=str(error))
    except Exception:  # Lo que tenga adentro el archivo no se muestra ni se anota.
        resultado = dict(error=NO_SE_RECONOCE)
    (carpeta / 'resultado.json').write_text(json.dumps(resultado))


if __name__ == '__main__':
    main()
