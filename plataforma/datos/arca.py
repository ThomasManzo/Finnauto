"""La factura electrónica de ARCA (servicio WSFEv1), SOLO en el ambiente de prueba. Fuentes: «Manual para el desarrollador» 4.8 y «Especificación técnica del WSAA» 1.2.2, las dos de arca.gob.ar.

Hay un solo certificado, el de finauto, guardado cifrado: cada empresa lo autoriza en ARCA para facturar en su nombre y lo puede cortar cuando quiera. La dirección del ambiente
real no está en este archivo a propósito: mientras no se agregue, desde acá no puede salir una factura verdadera."""
import json
import random
import socket
import ssl
from base64 import b64decode, b64encode
from datetime import datetime, timedelta, timezone as husos
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .secretos import ErrorSecreto, borrar_secreto, guardar_secreto, leer_secreto

PRUEBA = 'prueba'
INGRESO = 'https://wsaahomo.afip.gov.ar/ws/services/LoginCms'
FACTURAS = 'https://wswhomo.afip.gov.ar/wsfev1/service.asmx'
ESPACIO = 'http://ar.gov.afip.dif.FEV1/'
CLAVE, CERTIFICADO, PASE = f'arca-{PRUEBA}-clave', f'arca-{PRUEBA}-certificado', f'arca-{PRUEBA}-pase'
SEGUNDOS, TOPE = 30, 2_000_000
NO_EXISTE = 602


class ErrorArca(Exception):
    """ARCA contestó que no, o algo falló ANTES de pedir la autorización. Se puede volver a intentar."""
    def __init__(self, texto, codigos=()):
        super().__init__(texto)
        self.codigos = set(codigos)


class SinRespuesta(ErrorArca):
    """Se mandó algo y no se sabe qué pasó. Antes de reintentar hay que preguntarle a ARCA."""


def cuit_valido(cuit):
    if not (cuit.isascii() and cuit.isdigit() and len(cuit) == 11):
        return False
    resto = 11 - sum(int(a) * b for a, b in zip(cuit, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2))) % 11
    return int(cuit[-1]) == {11: 0, 10: 9}.get(resto, resto)


class Rechazo(ErrorArca):
    """ARCA miró el comprobante y dijo que no: ese número quedó libre."""


# --- El certificado ---------------------------------------------------------------------------

@sensitive_variables()
def pedir_certificado(cuit, nombre='finauto', de_nuevo=False):
    """Arma la clave (queda cifrada acá y no sale nunca) y devuelve el pedido, que es lo único que se sube a ARCA."""
    if not cuit_valido(cuit):
        raise ErrorArca('Ese CUIT no es válido.')
    if not de_nuevo and secreto(CLAVE):
        raise ErrorArca('Ya hay una clave armada. Hacer otra deja sin efecto el certificado que haya.')
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nombres = [(NameOID.COUNTRY_NAME, 'AR'), (NameOID.ORGANIZATION_NAME, nombre), (NameOID.COMMON_NAME, nombre), (NameOID.SERIAL_NUMBER, f'CUIT {cuit}')]
    pedido = x509.CertificateSigningRequestBuilder().subject_name(x509.Name([x509.NameAttribute(k, v) for k, v in nombres])).sign(clave, hashes.SHA256())
    guardar_secreto(None, CLAVE, clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())
    return pedido.public_bytes(serialization.Encoding.PEM)


@sensitive_variables()
def secreto(nombre):
    try:
        return leer_secreto(None, nombre)
    except ErrorSecreto as e:
        if 'No existe' in str(e):
            return None
        raise ErrorArca('No se pudieron leer las claves guardadas.') from None


@sensitive_variables()
def cargar_certificado(contenido):
    clave = secreto(CLAVE)
    if not clave:
        raise ErrorArca('Primero hay que armar el pedido.')
    try:
        certificado = x509.load_pem_x509_certificate(contenido)
    except ValueError:
        raise ErrorArca('Eso no es un certificado de ARCA.') from None
    publica = lambda k: k.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if publica(certificado.public_key()) != publica(serialization.load_pem_private_key(clave.encode(), None).public_key()):
        raise ErrorArca('Ese certificado es de otro pedido.')
    if not certificado.not_valid_before_utc <= timezone.now() <= certificado.not_valid_after_utc:
        raise ErrorArca('Ese certificado está vencido.')
    guardar_secreto(None, CERTIFICADO, contenido.decode())
    return certificado.not_valid_after_utc


def conectado():
    """Si se puede pedir una autorización. No llama a ARCA."""
    try:
        certificado = secreto(CERTIFICADO)
        return bool(certificado) and x509.load_pem_x509_certificate(certificado.encode()).not_valid_after_utc > timezone.now()
    except (ErrorArca, ValueError):
        return False


# --- Hablar con ARCA --------------------------------------------------------------------------

@sensitive_variables()  # El permiso viaja adentro: que no quede en un informe de error.
def mandar(direccion, cuerpo, accion=''):
    sobre = f'<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>{cuerpo}</s:Body></s:Envelope>'
    pedido = Request(direccion, sobre.encode(), {'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': f'"{accion}"'})
    try:
        with urlopen(pedido, timeout=SEGUNDOS, context=ssl.create_default_context()) as r:
            return leer_xml(r.read(TOPE))
    except HTTPError as e:
        # Un error de SOAP viaja con código 500 y trae adentro el motivo.
        try:
            raiz = leer_xml(e.read(TOPE))
        except (HTTPException, OSError):
            raise SinRespuesta('ARCA no contesta.') from None
        raise ErrorArca(dato(raiz, 'faultstring') or 'ARCA no aceptó el pedido.') from None
    except (URLError, HTTPException, socket.timeout, OSError):
        raise SinRespuesta('ARCA no contesta.') from None


@sensitive_variables()
def leer_xml(contenido):
    # Una respuesta de ARCA nunca trae definiciones propias: con eso se podría armar un archivo que se infla al leerlo.
    if b'<!DOCTYPE' in contenido or b'<!ENTITY' in contenido:
        raise SinRespuesta('No se entiende lo que contestó ARCA.')
    try:
        return ElementTree.fromstring(contenido)
    except ElementTree.ParseError:
        raise SinRespuesta('No se entiende lo que contestó ARCA.') from None


def todos(raiz, nombre):
    return [x for x in raiz.iter() if x.tag.rsplit('}', 1)[-1] == nombre]


def dato(raiz, nombre):
    return next(((x.text or '').strip() for x in todos(raiz, nombre)), None) if raiz is not None else None


@sensitive_variables()
def pase():
    """El permiso dura unas 12 horas y ARCA no da otro mientras haya uno en uso: se guarda, cifrado, y se reusa."""
    guardado = secreto(PASE)
    if guardado and datetime.fromisoformat((guardado := json.loads(guardado))['hasta']) > timezone.now() + timedelta(minutes=5):
        return guardado
    clave, certificado = secreto(CLAVE), secreto(CERTIFICADO)
    if not clave or not certificado:
        raise ErrorArca('Falta conectar ARCA.')
    ahora = timezone.now().astimezone(husos(timedelta(hours=-3)))
    ticket = (f'<?xml version="1.0" encoding="UTF-8"?><loginTicketRequest version="1.0"><header><uniqueId>{random.randrange(1, 2 ** 32)}</uniqueId>'
              f'<generationTime>{ahora - timedelta(minutes=10):%Y-%m-%dT%H:%M:%S}-03:00</generationTime><expirationTime>{ahora + timedelta(minutes=10):%Y-%m-%dT%H:%M:%S}-03:00</expirationTime>'
              '</header><service>wsfe</service></loginTicketRequest>')
    firmado = pkcs7.PKCS7SignatureBuilder().set_data(ticket.encode()).add_signer(x509.load_pem_x509_certificate(certificado.encode()), serialization.load_pem_private_key(clave.encode(), None),
                                                                                 hashes.SHA256()).sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
    raiz = mandar(INGRESO, f'<loginCms xmlns="http://wsaa.view.sua.dvadac.desein.afip.gov"><in0>{b64encode(firmado).decode()}</in0></loginCms>')
    respuesta = leer_xml((dato(raiz, 'loginCmsReturn') or '').encode())
    nuevo = dict(token=dato(respuesta, 'token'), sign=dato(respuesta, 'sign'), hasta=dato(respuesta, 'expirationTime'))
    if not all(nuevo.values()):
        raise ErrorArca('ARCA no dio el permiso.')
    guardar_secreto(None, PASE, json.dumps(nuevo))
    return nuevo


@sensitive_variables()
def armar(datos):
    """De un diccionario a XML, en el orden en que viene: ARCA lo exige."""
    if isinstance(datos, dict):
        return ''.join(f'<{k}>{armar(x)}</{k}>' for k, v in datos.items() if v is not None for x in (v if isinstance(v, list) else [v]))
    return escape(f'{datos:.2f}' if isinstance(datos, Decimal) else str(datos))


@sensitive_variables()
def llamar(metodo, cuit, **datos):
    try:
        permiso = pase()
    except SinRespuesta as e:
        raise ErrorArca(str(e)) from None  # Todavía no se pidió nada.
    auth = dict(Token=permiso['token'], Sign=permiso['sign'], Cuit=cuit)
    return mandar(FACTURAS, f'<{metodo} xmlns="{ESPACIO}">{armar(dict(Auth=auth, **datos))}</{metodo}>', ESPACIO + metodo)


# Lo que ARCA contesta en jerga y tiene una explicación simple.
EN_CRIOLLO = {600: 'ARCA no reconoció el permiso de finauto. Probá de nuevo.', 601: 'Esta empresa todavía no autorizó a finauto en ARCA.'}


def errores(raiz):
    fallas = [(int(dato(e, 'Code') or 0), dato(e, 'Msg') or '') for e in todos(raiz, 'Err')]
    if any(c == 600 for c, _ in fallas):
        borrar_secreto(None, PASE)  # Así el próximo intento pide uno nuevo.
    return [(c, EN_CRIOLLO.get(c, t)) for c, t in fallas]


def observaciones(raiz):
    return [(int(dato(x, 'Code') or 0), dato(x, 'Msg') or '') for obs in ('Observaciones', 'Obs') for x in todos(raiz, obs) if dato(x, 'Code') and not any(h.tag.endswith(('}Observaciones', '}Obs')) for h in x)]


def ultimo(cuit, punto, tipo):
    raiz = llamar('FECompUltimoAutorizado', cuit, PtoVta=punto, CbteTipo=tipo)
    if fallas := errores(raiz):
        raise ErrorArca(' '.join(t for _, t in fallas), [c for c, _ in fallas])
    numero = dato(raiz, 'CbteNro')
    if not (numero or '').isdigit():
        raise ErrorArca('ARCA no dijo cuál es el último número.')
    return int(numero)


def autorizar(cuit, punto, tipo, detalle):
    """Pide el CAE de UN comprobante. Solo devuelve algo si ARCA lo aprobó."""
    raiz = llamar('FECAESolicitar', cuit, FeCAEReq=dict(FeCabReq=dict(CantReg=1, PtoVta=punto, CbteTipo=tipo), FeDetReq=dict(FECAEDetRequest=detalle)))
    notas, respuesta = observaciones(raiz), next(iter(todos(raiz, 'FECAEDetResponse') + todos(raiz, 'FEDetResponse')), None)
    cae = dato(respuesta, 'CAE')
    if respuesta is not None and dato(respuesta, 'Resultado') == 'A' and cae:
        return dict(cae=cae, vence=dia(dato(respuesta, 'CAEFchVto')), notas=[t for _, t in notas])
    fallas = errores(raiz) + notas
    if not fallas:
        raise SinRespuesta('No se entiende lo que contestó ARCA.')
    raise Rechazo(' '.join(dict.fromkeys(t for _, t in fallas)), [c for c, _ in fallas])


def cotizacion(cuit, moneda, del_dia):
    """A cuántos pesos toma ARCA esa moneda. Con otro valor rechaza la factura."""
    raiz = llamar('FEParamGetCotizacion', cuit, MonId=moneda, FchCotiz=f'{del_dia:%Y%m%d}')
    if fallas := errores(raiz):
        raise ErrorArca(' '.join(t for _, t in fallas), [c for c, _ in fallas])
    try:
        valor = Decimal(dato(raiz, 'MonCotiz') or '')
    except InvalidOperation:
        valor = Decimal(0)
    if not valor.is_finite() or valor <= 0:
        raise ErrorArca('ARCA no dijo la cotización del dólar.')
    return valor


def consultar(cuit, punto, tipo, numero):
    """Lo que ARCA tiene con ese número, o None si no hay nada."""
    raiz = llamar('FECompConsultar', cuit, FeCompConsReq=dict(CbteTipo=tipo, CbteNro=numero, PtoVta=punto))
    if fallas := errores(raiz):
        if {c for c, _ in fallas} == {NO_EXISTE}:
            return None
        raise ErrorArca(' '.join(t for _, t in fallas), [c for c, _ in fallas])
    r = next(iter(todos(raiz, 'ResultGet')), None)
    try:
        entero, plata = (lambda n: None if dato(r, n) is None else int(dato(r, n))), (lambda n: None if dato(r, n) is None else Decimal(dato(r, n)))
        return dict(moneda=dato(r, 'MonId') or None, cambio=plata('MonCotiz'), documento_tipo=entero('DocTipo'), concepto=entero('Concepto'), neto=plata('ImpNeto'), exento=plata('ImpOpEx'), iva=plata('ImpIVA'), documento=int(dato(r, 'DocNro')), total=Decimal(dato(r, 'ImpTotal')), fecha=dia(dato(r, 'CbteFch')), cae=dato(r, 'CodAutorizacion') or '', vence=dia(dato(r, 'FchVto')), aprobado=dato(r, 'Resultado') == 'A')
    except (TypeError, ValueError, InvalidOperation):
        raise SinRespuesta('No se entiende lo que contestó ARCA.') from None


def dia(texto):
    return datetime.strptime(texto, '%Y%m%d').date() if texto else None


def direccion_qr(f, emisor):
    """El QR que pide ARCA: la dirección con los datos del comprobante adentro."""
    datos = dict(ver=1, fecha=f.fecha.isoformat(), cuit=int(emisor['cuit']), ptoVta=f.punto, tipoCmp=f.tipo, nroCmp=f.numero, importe=float(f.total), moneda='DOL' if f.moneda == 'USD' else 'PES', ctz=float(f.cambio) if f.cambio else 1,
                 **(dict(tipoDocRec=f.documento_tipo, nroDocRec=int(f.documento)) if f.documento else {}), tipoCodAut='E', codAut=int(f.cae))
    return 'https://www.arca.gob.ar/fe/qr/?p=' + b64encode(json.dumps(datos, separators=(',', ':')).encode()).decode()


def leer_qr(direccion):
    return json.loads(b64decode(direccion.split('?p=')[1]))
