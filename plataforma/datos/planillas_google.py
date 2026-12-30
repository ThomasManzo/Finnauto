"""Trae una planilla de Google como Excel, con un permiso que solo sirve para leer. No escribe nada en Google.

El permiso es un usuario de servicio: el dueño le comparte cada planilla como lector, igual que a una persona, y se lo saca cuando quiere.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from base64 import urlsafe_b64encode
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.views.decorators.debug import sensitive_variables
from openpyxl import load_workbook

from .avisos import SinRedireccion
from .bajadas import Fallo
from .models import Secreto
from .secretos import ErrorSecreto, leer_secreto

SECRETO = 'google_lector'
PERMISO = 'https://www.googleapis.com/auth/drive.readonly'
LLAVES, ARCHIVOS = 'https://oauth2.googleapis.com/token', 'https://www.googleapis.com/drive/v3/files/'
EXCEL = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
MAXIMO, SEGUNDOS = 50 * 2**20, 180


def pedir(url, datos=None, cabeceras=None, maximo=2**20):
    limite = time.monotonic() + SEGUNDOS
    pedido = urllib.request.Request(url, data=datos, headers=cabeceras or {})
    partes, largo = [], 0
    try:
        with urllib.request.build_opener(SinRedireccion()).open(pedido, timeout=30) as respuesta:
            while parte := respuesta.read(2**16):
                partes.append(parte)
                largo += len(parte)
                if largo > maximo:
                    raise Fallo('La planilla es demasiado grande.')
                if time.monotonic() > limite:
                    raise Fallo('Google tardó demasiado.')
    except urllib.error.HTTPError as error:
        # Lo que contesta Google puede traer datos de la cuenta: queda solo de qué se trata.
        raise Fallo({400: 'Google no aceptó el permiso de lectura.', 401: 'Google no aceptó el permiso de lectura.', 403: 'Google no dejó leer la planilla.',
                     404: 'La planilla no está compartida con Finauto.'}.get(error.code, f'Google contestó con un error ({error.code}).')) from None
    except (OSError, HTTPException, ValueError) as error:
        if isinstance(error, Fallo):
            raise
        raise Fallo('No se pudo hablar con Google.') from None
    return b''.join(partes)


@sensitive_variables()
def abrir(texto):
    """El usuario y su clave, desde el archivo que da Google. Las direcciones que trae no se usan."""
    try:
        datos = json.loads(texto)
        usuario, clave = datos['client_email'], serialization.load_pem_private_key(datos['private_key'].encode(), None)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Fallo('Ese archivo no es un permiso de Google.') from None
    if datos.get('type') != 'service_account' or not isinstance(clave, rsa.RSAPrivateKey) or not re.fullmatch(r'[\w.-]+@[\w.-]+\.gserviceaccount\.com', str(usuario)):
        raise Fallo('Ese archivo no es un permiso de Google.')
    return usuario, clave


@sensitive_variables()
def entrar(texto):
    """Un pase de una hora, que alcanza solo para leer."""
    usuario, clave = abrir(texto)
    codificar = lambda b: urlsafe_b64encode(b).rstrip(b'=')
    ahora = int(time.time())
    cuerpo = b'.'.join(codificar(json.dumps(d).encode()) for d in ({'alg': 'RS256', 'typ': 'JWT'}, dict(iss=usuario, scope=PERMISO, aud=LLAVES, iat=ahora, exp=ahora + 3600)))
    firmado = cuerpo + b'.' + codificar(clave.sign(cuerpo, padding.PKCS1v15(), hashes.SHA256()))
    try:
        return json.loads(pedir(LLAVES, urlencode({'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer', 'assertion': firmado.decode()}).encode()))['access_token']
    except (ValueError, KeyError, TypeError) as error:
        if isinstance(error, Fallo):
            raise
        raise Fallo('Google no aceptó el permiso de lectura.') from None


def hay_permiso():
    return Secreto.objects.filter(cliente=None, nombre=SECRETO).exists()


@sensitive_variables()
def pase():
    try:
        return entrar(leer_secreto(None, SECRETO))
    except ErrorSecreto as error:
        raise Fallo(str(error)) from None


def controlar(archivo):
    """Que se pueda leer entero, hoja por hoja. Según cómo esté roto, falla de muchas maneras distintas."""
    try:
        with open(archivo, 'rb') as abierto:
            libro = load_workbook(abierto, read_only=True, data_only=True)
            hay = False
            for hoja in libro.worksheets:
                for fila in hoja.iter_rows(values_only=True):
                    hay = hay or any(v is not None for v in fila)
            libro.close()
            if not hay:  # Vacía tampoco reemplaza a la buena.
                raise ValueError
    except Exception:
        raise Fallo('Google no devolvió un Excel que se pueda leer.') from None


@sensitive_variables('con', 'cabeceras')
def renovar(con, planilla, destino):
    """Deja en `destino` la planilla como está ahora. Devuelve si había cambiado. Un archivo a medias nunca reemplaza al bueno."""
    if not re.fullmatch(r'[\w-]{20,100}', planilla):
        raise Fallo('El número de la planilla está mal.')
    cabeceras, destino = {'Authorization': f'Bearer {con}'}, Path(destino)
    try:
        cambio = datetime.fromisoformat(json.loads(pedir(f'{ARCHIVOS}{planilla}?fields=modifiedTime', cabeceras=cabeceras))['modifiedTime']).timestamp()
    except (ValueError, KeyError, TypeError) as error:
        if isinstance(error, Fallo):
            raise
        raise Fallo('Google contestó algo que no se entiende.') from None
    # La hora del archivo es la del último cambio en Google: así se sabe si hay algo nuevo sin bajarlo.
    if destino.exists() and abs(destino.stat().st_mtime - cambio) < .001:
        return False
    contenido = pedir(f"{ARCHIVOS}{planilla}/export?{urlencode({'mimeType': EXCEL})}", cabeceras=cabeceras, maximo=MAXIMO)
    try:
        with NamedTemporaryFile(dir=destino.parent, prefix='.bajando-', delete=False) as nuevo:
            nuevo.write(contenido)
        try:
            controlar(nuevo.name)
            os.utime(nuevo.name, (cambio, cambio))
            os.replace(nuevo.name, destino)
        finally:
            Path(nuevo.name).unlink(missing_ok=True)
    except OSError:
        raise Fallo('No se pudo guardar la planilla en esta máquina.') from None
    return True
