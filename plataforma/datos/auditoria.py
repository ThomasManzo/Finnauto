"""El rechazo queda aunque la operación principal se deshaga."""
import getpass
import json
from contextlib import contextmanager

import psycopg
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.utils import timezone

from .models import RegistroAcceso


def abrir_conexion():
    opciones = connection.get_connection_params().copy()
    opciones.pop('cursor_factory', None)
    return psycopg.connect(**opciones, autocommit=True)


@contextmanager
def conexion_independiente():
    with abrir_conexion() as conexion:
        # Django configura UTC al abrir su conexión; esta conexión debe hacer lo mismo.
        conexion.execute("SET TIME ZONE 'UTC'")
        yield conexion


def registrar(accion, *, usuario=None, nombre_usuario=None, cliente_id=None,
              modelo='', filas=0, detalle=None, request=None, independiente=False, conexion=None):
    from .seguridad import ip_del_pedido
    if nombre_usuario is not None:
        nombre = nombre_usuario
    elif usuario is not None and usuario.is_authenticated:
        nombre = usuario.get_username()
    elif usuario is not None or request is not None:
        # Alguien sin sesión en la web: no lo confundimos con el usuario de la computadora.
        nombre = 'sin sesión'
    else:
        nombre = getpass.getuser()
    datos = dict(momento=timezone.now(), usuario_id=(usuario.pk if usuario and usuario.is_authenticated else None),
                 nombre_usuario=nombre, origen='web' if request is not None or usuario is not None else 'consola',
                 accion=accion, cliente_id=cliente_id, modelo=modelo, filas=filas,
                 ip=ip_del_pedido(request), detalle=detalle or {})
    datos['detalle'] = json.loads(json.dumps(datos['detalle'], cls=DjangoJSONEncoder))
    if independiente or conexion is not None:
        # No esperamos por filas que la operación rechazada todavía podría tener bloqueadas.
        # Conservamos sus números como referencia, sin una FK hacia datos sin confirmar.
        datos['detalle'].update(usuario_id=datos.pop('usuario_id'), cliente_id=datos.pop('cliente_id'))
        def insertar(c):
            valores = dict(datos, detalle=json.dumps(datos['detalle']))
            c.execute('INSERT INTO datos_registroacceso (' + ','.join(valores) + ') VALUES (' +
                      ','.join(['%s'] * len(valores)) + ')', list(valores.values()))
        if conexion is not None:
            insertar(conexion)
        else:
            with conexion_independiente() as c:
                insertar(c)
    else:
        return RegistroAcceso.objects.create(**datos)
