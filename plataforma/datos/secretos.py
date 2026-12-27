"""Sólo los conectores y la consola reciben el valor descifrado."""
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.core.exceptions import ValidationError
from django.core.validators import validate_slug
from django.db import connection, transaction
from django.views.decorators.debug import sensitive_variables

from .auditoria import registrar
from .models import Secreto


class ErrorSecreto(Exception):
    pass


@sensitive_variables()
def claves():
    valores = os.environ.get('FINAUTO_CLAVES_CIFRADO', '')
    if not valores:
        raise ErrorSecreto('Definí FINAUTO_CLAVES_CIFRADO para operar con secretos.')
    try:
        llaves = [valor.strip().encode('ascii') for valor in valores.split(',')]
        return MultiFernet([Fernet(valor) for valor in llaves]), hashlib.sha256(llaves[0]).hexdigest()
    except (ValueError, UnicodeError):
        raise ErrorSecreto('FINAUTO_CLAVES_CIFRADO contiene una clave inválida.') from None


def bloquear_secretos():
    # Guardar y rotar esperan entre sí: no queda un token con la clave vieja a mitad de una rotación.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended('finauto:secretos', 0))")


@sensitive_variables()
@transaction.atomic
def guardar_secreto(cliente, nombre, valor):
    cifrador, version = claves()
    try:
        validate_slug(nombre)
        if not nombre or len(nombre) > 50:
            raise ValidationError('Nombre inválido')
    except ValidationError:
        raise ErrorSecreto('El nombre del secreto debe ser un slug de hasta 50 caracteres.') from None
    if not valor or not valor.strip():
        # Un stdin vacío o un Enter de más no deben pisar un token bueno con nada.
        raise ErrorSecreto('El valor del secreto está vacío: no se guardó nada.')
    bloquear_secretos()
    secreto, _ = Secreto.objects.update_or_create(cliente=cliente, nombre=nombre,
        defaults={'valor_cifrado': cifrador.encrypt(valor.encode()), 'version_clave': version})
    registrar('secreto_guardado', cliente_id=secreto.cliente_id, modelo='secreto', filas=1,
              detalle={'nombre': nombre})
    return secreto


@sensitive_variables()
def descifrar(secreto, cifrador):
    try:
        return cifrador.decrypt(bytes(secreto.valor_cifrado)).decode()
    except (InvalidToken, UnicodeError):
        raise ErrorSecreto(f'No se pudo descifrar el secreto {secreto.nombre}.') from None


@sensitive_variables()
def descifrar_texto(cifrado):
    try:
        return claves()[0].decrypt(cifrado).decode()
    except (InvalidToken, UnicodeError):
        raise ErrorSecreto('No se pudo descifrar lo guardado.') from None


@sensitive_variables()
def leer_secreto(cliente, nombre):
    cifrador, _ = claves()
    try:
        secreto = Secreto.objects.get(cliente=cliente, nombre=nombre)
    except Secreto.DoesNotExist:
        raise ErrorSecreto(f'No existe el secreto {nombre}.') from None
    return descifrar(secreto, cifrador)


@sensitive_variables()
@transaction.atomic
def rotar_secretos():
    cifrador, version = claves()
    bloquear_secretos()
    cantidad = 0
    for secreto in Secreto.objects.select_for_update().order_by('pk'):
        # Incluso los que ya tienen la versión se comprueban antes de dar por buena la rotación.
        descifrar(secreto, cifrador)
        if secreto.version_clave == version:
            continue
        secreto.valor_cifrado = cifrador.rotate(bytes(secreto.valor_cifrado))
        secreto.version_clave = version
        secreto.save()
        registrar('secreto_rotado', cliente_id=secreto.cliente_id, modelo='secreto', filas=1,
                  detalle={'nombre': secreto.nombre})
        cantidad += 1
    return cantidad


@transaction.atomic
def borrar_secreto(cliente, nombre):
    claves()
    bloquear_secretos()
    cantidad, _ = Secreto.objects.filter(cliente=cliente, nombre=nombre).delete()
    if cantidad:
        registrar('secreto_borrado', cliente_id=cliente.pk if cliente else None, modelo='secreto',
                  filas=cantidad, detalle={'nombre': nombre})
    return cantidad
