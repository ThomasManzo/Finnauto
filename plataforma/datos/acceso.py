from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q

from .models import (
    Cliente, Corrida, Cotizacion, Cuenta, FlexMensual, Liberacion, Membresia, Movimiento,
    ParametroCliente, PublicidadDiaria, PublicidadMensual, SaldoDiario, Venta, VentaItem,
)

EDITABLES = (
    Cuenta, FlexMensual, Liberacion, Movimiento, ParametroCliente, PublicidadDiaria,
    PublicidadMensual, SaldoDiario, Venta, VentaItem,
)
CONSULTABLES = (*EDITABLES, Membresia, Corrida, Cliente, Cotizacion)


def para_usuario(usuario):
    """Entrada para las futuras pantallas con sesión iniciada."""
    return DatosDelUsuario(usuario)


class DatosDelUsuario:
    def __init__(self, usuario):
        self.usuario = usuario

    def _habilitado(self):
        return self.usuario.is_authenticated and self.usuario.is_active

    def _membresias(self):
        return Membresia.objects.filter(usuario=self.usuario, cliente__activo=True)

    def _ve_todos(self):
        # El permiso tiene que estar asignado a la persona o a uno de sus grupos.
        return Permission.objects.filter(
            Q(user=self.usuario) | Q(group__user=self.usuario),
            content_type__app_label="datos",
            content_type__model="cliente",
            codename="ver_todos_los_clientes",
        ).exists()

    def consultar(self, modelo, *, cliente_id=None, pk=None):
        if modelo not in CONSULTABLES or not self._habilitado():
            return []
        datos = modelo.objects.all()
        if modelo is not Cotizacion:
            campo = "pk" if modelo is Cliente else "cliente_id"
            if not self._ve_todos():
                datos = datos.filter(**{f"{campo}__in": self._membresias().values("cliente_id")})
            if cliente_id is not None:
                datos = datos.filter(**{campo: cliente_id})
        if pk is not None:
            datos = datos.filter(pk=pk)
        # Devolvemos los datos, sin objetos con métodos para cambiarlos o recorrer relaciones.
        return list(datos.values())

    @transaction.atomic
    def guardar(self, dato):
        if (
            type(dato) not in EDITABLES
            or not self._habilitado()
            or not self._membresias().select_for_update().filter(cliente_id=dato.cliente_id).exists()
        ):
            raise PermissionDenied("No tenés acceso de escritura a este cliente.")
        if dato.pk is None:
            dato.save(force_insert=True)
        else:
            # Un ID escrito a mano tampoco permite cambiar de dueño una fila existente.
            existe = type(dato).objects.select_for_update().filter(
                pk=dato.pk, cliente_id=dato.cliente_id,
            ).exists()
            if not existe:
                raise PermissionDenied("El dato no pertenece a este cliente.")
            dato.save(force_update=True)
        return dato
