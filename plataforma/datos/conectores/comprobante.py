"""Lee una factura en un proceso aparte: un archivo roto o armado con mala intención no puede frenar ni ensuciar la plataforma.

Recibe una carpeta con `archivo.<pdf|jpg|png>` y `pedido.json`, y deja `resultado.json`. Lo que no se lee con seguridad no se devuelve.
Lo principal sale del código QR que ARCA exige en cada factura (https://www.afip.gob.ar/fe/qr/). El texto del PDF agrega el nombre y el vencimiento.
"""
import base64
import json
import re
import sys
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PAGINAS, PIXELES, MEMORIA = 6, 60_000_000, 1024 ** 3
DIA = r'(\d{1,2})[/-](\d{1,2})[/-](\d{4})'
SIN_MIRAR = DIA.replace('(', '(?:')
NUM = r'(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}|(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}'
CLASES = {1: 'Factura A', 2: 'Nota de débito A', 3: 'Nota de crédito A', 4: 'Recibo A', 6: 'Factura B', 7: 'Nota de débito B', 8: 'Nota de crédito B', 9: 'Recibo B',
          11: 'Factura C', 12: 'Nota de débito C', 13: 'Nota de crédito C', 15: 'Recibo C', 19: 'Factura E', 20: 'Nota de débito E', 21: 'Nota de crédito E',
          51: 'Factura M', 52: 'Nota de débito M', 53: 'Nota de crédito M', 54: 'Recibo M',
          201: 'Factura A', 202: 'Nota de débito A', 203: 'Nota de crédito A', 206: 'Factura B', 207: 'Nota de débito B', 208: 'Nota de crédito B', 211: 'Factura C', 212: 'Nota de débito C', 213: 'Nota de crédito C'}
MONEDAS = {'PES': 'ARS', 'DOL': 'USD'}
SOCIEDAD = re.compile(r"[\w&.,' -]{2,70}?[ ,](S\.? ?A\.?|S\.? ?R\.? ?L\.?|S\.? ?A\.? ?S\.?|S\.? ?A\.? ?U\.?|S\.? ?C\.? ?A\.?|LTDA\.?|COOP\.?)", re.I)


# --- Entender cada dato -----------------------------------------------------------------------

def es_cuit(texto):
    """El último número sale de los otros diez: si no da, está mal leído."""
    if not re.fullmatch(r'\d{11}', texto):
        return False
    resto = 11 - sum(int(n) * p for n, p in zip(texto, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return int(texto[10]) == {11: 0, 10: 9}.get(resto, resto)


def importe(texto):
    """«1.185.800,00», «1,185,800.00» y «1185800.00» son lo mismo."""
    texto = str(texto).strip()
    entero, centavos = (texto[:-3], texto[-2:]) if re.search(r'[.,]\d\d$', texto) else (texto, '00')
    try:
        return Decimal(f"{re.sub(r'[.,]', '', entero)}.{centavos}")
    except InvalidOperation:
        return None


def importe_qr(texto):
    """En el QR el punto separa los centavos: «1185800.5» son 1.185.800,50. Tres decimales no se sabe qué son."""
    if re.fullmatch(r'\d+(\.\d{1,2})?', texto):
        return Decimal(texto).quantize(Decimal('0.01'))
    return importe(texto) if re.fullmatch(NUM, texto) else None


def dia(partes):
    try:
        return date(int(partes[2]), int(partes[1]), int(partes[0]))
    except ValueError:
        return None


def simple(texto):
    sin_acentos = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode()
    return ' '.join(re.sub(r'[^A-Z0-9]+', ' ', re.sub(r'\.', '', sin_acentos.upper())).split())


# --- El código QR -------------------------------------------------------------------------------

def abrir_qr(texto):
    """Lo que dice el QR de ARCA, o None si es otro código. Hay programas que lo escriben cortado: ahí vale solo lo que quedó entero."""
    p = parse_qs(urlparse(texto).query.replace('+', '%2B')).get('p') if re.match(r'https?://([\w-]+\.)*(afip|arca)\.gob\.ar/', texto) else None
    if not p:
        return None
    limpio = re.sub(r'[^A-Za-z0-9+/]', '', p[0].replace('-', '+').replace('_', '/'))
    try:
        crudo = base64.b64decode(limpio + '=' * (-len(limpio) % 4)).decode('utf-8', 'ignore')
    except ValueError:
        return None
    try:
        datos = json.loads(crudo, parse_float=str)
    except ValueError:
        datos = dict(re.findall(r'"(\w+)"\s*:\s*"?([^",{}]*)"?\s*,', crudo))
    return {k.lower(): str(v).strip() for k, v in datos.items()} if isinstance(datos, dict) else None


def del_qr(q):
    r, numero = {}, lambda k: int(q[k]) if re.fullmatch(r'\d{1,11}', q.get(k, '')) else 0
    if es_cuit(q.get('cuit', '')):
        r['emisor'] = q['cuit']
    if numero('tipocmp') in CLASES:
        r['tipo'] = numero('tipocmp')
    if numero('ptovta') and numero('nrocmp'):
        r.update(punto=numero('ptovta'), numero=numero('nrocmp'))
    if numero('nrodocrec'):
        r['receptor'] = q['nrodocrec']
    if (total := importe_qr(q.get('importe', ''))) and q.get('moneda') in MONEDAS:
        r.update(importe=str(total), moneda=MONEDAS[q['moneda']])
    if q.get('moneda') and q['moneda'] not in MONEDAS:
        r['otra_moneda'] = True
    if (x := re.fullmatch(r'(\d{4})-(\d\d)-(\d\d)', q.get('fecha', ''))) and (d := dia(x.groups()[::-1])):
        r['fecha'] = d.isoformat()
    return r


def imagenes(ruta):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = PIXELES
    if ruta.suffix != '.pdf':
        with Image.open(ruta) as foto:
            if foto.width * foto.height > PIXELES:
                raise ValueError('La imagen es demasiado grande.')
            foto = foto.convert('L')
            yield 0, foto
            # Una foto movida o con ruido a veces se lee mejor achicada.
            for lado in (1600, 1000):
                if max(foto.size) > lado:
                    chica = foto.copy()
                    chica.thumbnail((lado, lado))
                    yield 0, chica
        return
    import pypdfium2
    pdf = pypdfium2.PdfDocument(ruta)
    for n in range(min(len(pdf), PAGINAS)):
        ancho, alto = pdf[n].get_size()
        for escala in (3, 5):
            yield n, pdf[n].render(scale=min(escala, (12_000_000 / max(ancho * alto, 1)) ** .5), grayscale=True).to_pil()


def codigos(ruta):
    """El QR de cada hoja. Se prueba con otro tamaño solo si no apareció."""
    import zxingcpp
    por_hoja = {}
    for hoja, imagen in imagenes(ruta):
        if hoja not in por_hoja:
            leidos = [q for c in zxingcpp.read_barcodes(imagen, formats=zxingcpp.BarcodeFormat.QRCode) if (q := abrir_qr(c.text))]
            if leidos:
                por_hoja[hoja] = leidos
    return [q for leidos in por_hoja.values() for q in leidos]


# --- El texto del PDF -----------------------------------------------------------------------------

def texto_de(ruta):
    from pypdf import PdfReader
    return '\n'.join(p.extract_text() or '' for p in PdfReader(ruta).pages[:PAGINAS])


def uno(valores):
    """Si el texto dice dos cosas distintas, no se elige."""
    distintos = {v for v in valores if v}
    return distintos.pop() if len(distintos) == 1 else None


def total(texto):
    renglones, hallados = [x.strip() for x in texto.split('\n')], []
    for i, x in enumerate(renglones):
        if m := re.fullmatch(rf'(?:importe )?total(?: factura)?:?\s*\$?\s*({NUM})', x, re.I):
            hallados.append(importe(m[1]))
        if x.lower() == 'total:':
            # Primero todos los números y después todos los títulos: el total es el último.
            desde = i
            while desde and renglones[desde - 1].endswith(':'):
                desde -= 1
            cuantos = i - desde + 1
            numeros = renglones[max(0, desde - cuantos):desde]
            if len(numeros) == cuantos > 1 and all(re.fullmatch(NUM, n) for n in numeros):
                hallados.append(importe(numeros[-1]))
    return uno(hallados)


def vencimiento(texto, fecha):
    """Cuándo hay que pagarla. El vencimiento del CAE es otra cosa."""
    dias = [dia(x) for x in re.findall(rf'(?:vto\.?|vencimiento)\s*(?:para el|del?)\s*pago:?[ \t]*{DIA}', texto, re.I)]
    if not dias and re.search(r'vto\. para el pago:', texto, re.I):
        # El modelo de ARCA: desde, hasta y vencimiento van juntos en un renglón.
        dias = [dia(x) for x in re.findall(rf'^{SIN_MIRAR}\s+{SIN_MIRAR}\s+{DIA}\s*$', texto, re.M)]
    if not dias:
        # Uno suelto pegado al número de CAE puede ser el del CAE, salvo que ese renglón ya tenga su fecha. En el mismo renglón que el CAE, siempre lo es.
        renglones = [x for x in texto.split('\n') if x.strip()]
        del_cae = lambda x: re.search(r'\bC\.?A\.?E\.?\b', x, re.I) and not re.search(DIA, x)
        dias = [dia(v.groups()) for i, x in enumerate(renglones) if (v := re.search(rf'(?<![\w.] )(?<!\w)vencimiento:?\s*{DIA}', x, re.I)) and not re.search(r'\bC\.?A\.?E\.?\b', x[:v.start()], re.I) and not any(del_cae(y) for y in renglones[max(0, i - 1):i + 2])]
    d = uno(dias)
    if d is None and not dias and re.search(r'(?:c\.? ?vta|condici[oó]n de venta)\.?\s*:?\s*contado\s*$|^contado$', texto, re.I | re.M):
        d = fecha
    return d if d and fecha and 0 <= (d - fecha).days <= 730 else None


def numero_en(texto):
    """El número de la factura, no el de un remito o un pedido: tiene que decir de qué es en ese renglón o en los tres de arriba."""
    renglones, hallados = [x for x in texto.split('\n') if x.strip()], []
    for i, x in enumerate(renglones):
        cerca = ' '.join(renglones[max(0, i - 3):i + 1])
        if (n := re.search(r'n[°ºr]o?\.?:?\s*(\d{4,5})\s*-\s*(\d{8})(?!\d)', x, re.I)) and re.search(r'factura|nota de|recibo', cerca, re.I) and not re.search(r'remito|pedido|orden|presupuesto|cotizaci|asociad|referencia', cerca, re.I):
            hallados.append(n.groups())
    return uno(hallados)


def moneda_en(texto):
    """Pesos, salvo que diga dólares. Si nombra otra moneda sin decir que es la de la factura, no se sabe."""
    if re.search(r'moneda:?\s*(?:d[oó]lar|usd|u\$s|us\$)', texto, re.I):
        return 'USD'
    if re.search(r'moneda:?\s*(?:pesos|ars\b|\$)', texto, re.I):
        return 'ARS'
    if re.search(r'moneda:?\s*(?:eur|brl|r\$|real|gbp|libra|cny|yuan|uyu|clp|pyg|chf)', texto, re.I):
        return None
    return None if re.search(r'd[oó]lar|u\$s|us\$|\busd\b|\beuros?\b|€|\breales\b', texto, re.I) else 'ARS'


def limpio(nombre):
    nombre = ' '.join((nombre or '').split()).strip(' :-,')
    return nombre[:120] if len(re.findall(r'[^\W\d_]', nombre)) > 2 else ''


def mismo_nombre(uno, otro):
    """«Ejemplo» y «EJEMPLO S.A.» son el mismo; «Ejemplo» y «Ejemplos SA», no."""
    uno, otro = f' {simple(uno)} ', f' {simple(otro)} '
    return bool(uno.strip() and otro.strip()) and (uno in otro or otro in uno)


def nombres_de_empresas(texto):
    """Primero lo que está al lado de «Razón social» y después los renglones que son una sociedad."""
    rotulo = [limpio(n) for n in re.findall(r'^raz[oó]n social:[ \t]*\n?[ \t]*([^\n:]{3,80})$', texto, re.I | re.M)]
    sociedades = [limpio(x) for x in texto.split('\n') if SOCIEDAD.fullmatch(x.strip())]
    return rotulo, sociedades


def nombre_emisor(texto, ajenos):
    for lista in nombres_de_empresas(texto):
        lista = {simple(n): n for n in lista if n and not any(mismo_nombre(n, a) for a in ajenos)}
        if len(lista) == 1:
            return next(iter(lista.values()))
    return ''


def nombre_receptor(texto, doc):
    if m := re.search(r'^(?:sr/es|se[ñn]or(?:/?es|\(es\))?)\.?\s*:\s*([^\n:]{3,80}?)\s*(?::|$)', texto, re.I | re.M):
        return limpio(m[1])
    if doc and len(doc) > 6 and (m := re.search(rf'(?<!\d){doc}[ \t]+([^\W\d][^\n:]{{2,80}})$', texto, re.M)):
        return limpio(m[1])
    return ''


def del_texto(texto, r, propio):
    """Completa lo que el QR no dice y controla lo que dice."""
    numeros = {importe(n) for n in re.findall(rf'(?<![\d.,])(?:{NUM})(?![\d])', texto)}
    escrito = total(texto)
    if 'importe' in r and (numeros and Decimal(r['importe']) not in numeros or escrito and escrito != Decimal(r['importe'])):
        del r['importe']
    if 'tipo' not in r and (t := uno(int(x) for x in re.findall(r'^(?:c[oó]d\.?(?:igo)?\s*(?:n[°º])?\s*)?([012]\d\d)$', texto, re.I | re.M) if int(x) in CLASES)):
        r['tipo'] = t
    if 'numero' not in r and (n := numero_en(texto)):
        r.update(punto=int(n[0]), numero=int(n[1]))
    if 'fecha' not in r and (d := uno(dia(x) for x in re.findall(rf'^fecha(?: de emisi[oó]n)?\s*:\s*{DIA}', texto, re.I | re.M))):
        r['fecha'] = d.isoformat()
    if escrito and not {'importe', 'moneda', 'otra_moneda'} & set(r) and (moneda := moneda_en(texto)):
        r.update(importe=str(escrito), moneda=moneda)
    if 'receptor' not in r and (m := re.search(r'^(?:sr/es|se[ñn]or(?:/?es|\(es\))?)\.?\s*:[^\n:]+:\s*(\d{2}-?\d{8}-?\d|\d{7,8})(?!\d)', texto, re.I | re.M)):
        r['receptor'] = re.sub(r'\D', '', m[1])
    if v := vencimiento(texto, date.fromisoformat(r['fecha']) if 'fecha' in r else None):
        r['vence'] = v.isoformat()
    receptor = nombre_receptor(texto, r.get('receptor'))
    emisor = nombre_emisor(texto, [receptor, propio]) if receptor else ''  # Sin saber cuál es el que compra, no se elige.
    if receptor:
        r['nombre_receptor'] = receptor
    if emisor:
        r['nombre_emisor'] = emisor
    if mismo_nombre(receptor, propio):
        r['propio'] = 'receptor'
    elif receptor and any(mismo_nombre(n, propio) for lista in nombres_de_empresas(texto) for n in lista):
        r['propio'] = 'emisor'
    return r


# --- Todo junto -------------------------------------------------------------------------------------

def leer(carpeta):
    propio = json.loads((carpeta / 'pedido.json').read_text()).get('propio') or ''
    ruta = next(carpeta.glob('archivo.*'))
    leidos = [del_qr(q) for q in codigos(ruta)]
    if len({(x.get('emisor'), x.get('tipo'), x.get('punto'), x.get('numero')) for x in leidos}) > 1:
        return dict(varias=True)
    # Dos códigos de la misma factura que no dicen lo mismo: lo que no coincide se completa a mano.
    r = {k: v for k, v in leidos[0].items() if all(x.get(k, v) == v for x in leidos)} if leidos else {}
    try:
        texto = texto_de(ruta) if ruta.suffix == '.pdf' else ''
    except Exception:  # Con el QR alcanza para casi todo.
        texto = ''
    if texto.strip() and (r or re.search(r'\bC\.?A\.?E\.?\b', texto)):
        r = del_texto(texto, r, propio)
    return r


def main():
    carpeta = Path(sys.argv[1])
    try:  # Un archivo chico puede ocupar muchísimo al abrirlo. En la Mac este tope no existe.
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORIA, MEMORIA))
    except (ImportError, ValueError, OSError):
        pass
    try:
        resultado = leer(carpeta)
    except Exception:  # Lo que tenga adentro el archivo no se muestra ni se anota.
        resultado = {}
    (carpeta / 'resultado.json').write_text(json.dumps(resultado))


if __name__ == '__main__':
    main()
