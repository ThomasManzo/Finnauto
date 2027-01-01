"""Las computadoras que pueden mandar archivos de un cliente: habilitarlas y apagarlas. Lo usan la pantalla y el comando."""
import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import models as m
from .auditoria import registrar
from .bajadas import Fallo
from .recepcion import PAQUETES

TIPOS = {'tango': 'Tango', 'bancos': 'Bancos', 'csv': 'Mercado Libre y Mercado Pago', 'planilla': 'Planilla de finauto', 'cargas': 'Cargas a mano', 'cargado': 'Lo cargado en la plataforma'}


def habilitar(cliente, nombre, huella, tipos, cambiar=False, **quien):
    """La llave se crea en esa computadora y no sale de ahí: acá llega solo su huella, que no sirve para entrar."""
    nombre, tipos = ' '.join(nombre.split()), sorted(set(tipos))
    if not nombre or len(nombre) > 60:
        raise Fallo('Falta el nombre de la computadora.' if not nombre else 'El nombre es demasiado largo.')
    if not re.fullmatch('[0-9a-f]{64}', huella):
        raise Fallo('Ese código no es el de la computadora: son 64 letras y números.')
    if not tipos or set(tipos) - set(PAQUETES):
        raise Fallo('Falta elegir qué manda.')
    datos = dict(huella=huella, tipos=tipos, activa=True, contactos={}, con_problemas=[], creada=timezone.now())
    try:
        with transaction.atomic():
            m.Cliente.objects.select_for_update().get(pk=cliente.pk)  # De a una alta por vez.
            anterior = m.LlaveEnvio.objects.filter(cliente=cliente, nombre=nombre).first()
            if anterior and anterior.activa and not cambiar:
                raise Fallo('Ya hay una computadora con ese nombre.')
            # Si la computadora se cambió, su nombre pasa a la llave nueva y la vieja deja de servir.
            m.LlaveEnvio.objects.update_or_create(cliente=cliente, nombre=nombre, defaults=datos)
            registrar('llave_habilitada', cliente_id=cliente.pk, modelo='llaveenvio', filas=1, detalle={'nombre': nombre, 'tipos': tipos}, **quien)
    except IntegrityError:
        raise Fallo('Ese código ya está en uso: cada computadora tiene el suyo.') from None


@transaction.atomic
def apagar(cliente, nombre, **quien):
    if not m.LlaveEnvio.objects.filter(cliente=cliente, nombre=nombre, activa=True).update(activa=False):
        raise Fallo('No hay una computadora habilitada con ese nombre.')
    registrar('llave_apagada', cliente_id=cliente.pk, modelo='llaveenvio', filas=1, detalle={'nombre': nombre}, **quien)
