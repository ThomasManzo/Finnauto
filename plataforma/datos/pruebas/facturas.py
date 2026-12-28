"""Facturas inventadas para las pruebas: un QR como el de ARCA y, si hace falta, el texto de un PDF. Los CUIT son de mentira y cumplen la cuenta."""
import base64
import io
import json

import zxingcpp
from PIL import Image, ImageFilter
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

VENDEDOR, NUESTRO, OTRO = '30111111118', '30222222229', '30333333339'
DATOS = dict(ver=1, fecha='2026-12-10', cuit=int(VENDEDOR), ptoVta=3, tipoCmp=1, nroCmp=237, importe=1185800.5, moneda='PES', ctz=1, tipoDocRec=80, nroDocRec=int(NUESTRO), tipoCodAut='E', codAut=86000000000001)


def qr(cortado=None, sitio='https://www.afip.gob.ar/fe/qr/', **cambios):
    crudo = json.dumps(dict(DATOS, **cambios), separators=(',', ':'))[:cortado]
    dibujo = zxingcpp.write_barcode(zxingcpp.BarcodeFormat.QRCode, f"{sitio}?p={base64.b64encode(crudo.encode()).decode()}", width=360, height=360)
    return Image.fromarray(dibujo).convert('L') if not isinstance(dibujo, Image.Image) else dibujo.convert('L')


def foto(movida=False, tipo='PNG', **cambios):
    hoja = Image.new('L', (1240, 1754), 235)
    hoja.paste(qr(**cambios), (90, 1300))
    if movida:
        hoja = hoja.rotate(8, expand=True, fillcolor=120).filter(ImageFilter.GaussianBlur(1.2))
    salida = io.BytesIO()
    hoja.save(salida, tipo)
    return salida.getvalue()


def pdf(texto='', hojas=(None,)):
    """Una hoja por cada juego de cambios del QR. `None`: el de siempre; `False`: sin QR."""
    salida = PdfWriter()
    for cambios in hojas:
        hoja, dibujo = Image.new('L', (595, 842), 255), io.BytesIO()
        if cambios is not False:
            hoja.paste(qr(**(cambios or {})).resize((240, 240)), (40, 560))
        hoja.save(dibujo, 'PDF')
        pagina = PdfReader(io.BytesIO(dibujo.getvalue())).pages[0]
        letra = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica'), NameObject('/Encoding'): NameObject('/WinAnsiEncoding')})
        pagina['/Resources'][NameObject('/Font')] = DictionaryObject({NameObject('/F1'): letra})
        renglones = ''.join(f"({x.replace('(', chr(92) + '(').replace(')', chr(92) + ')')}) Tj T* " for x in texto.split('\n'))
        escrito = DecodedStreamObject()
        escrito.set_data(pagina.get_contents().get_data() + f' BT /F1 9 Tf 12 TL 40 800 Td {renglones}ET'.encode('cp1252'))
        pagina = salida.add_page(pagina)
        pagina[NameObject('/Contents')] = salida._add_object(escrito)
    archivo = io.BytesIO()
    salida.write(archivo)
    return archivo.getvalue()
