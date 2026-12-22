from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from . import models as m
from .auditoria import registrar

# Cada tabla nueva debe elegir sus roles; la prueba guardiana evita olvidos.
REGLAS = {
    modelo: {'ver': {'dueno', 'operativo'}, 'guardar': set()}
    for modelo in (m.Carga, m.Cliente, m.Corrida, m.Cotizacion, m.Cambio, m.FlexMensual,
                   m.Liberacion, m.Movimiento, m.PublicidadDiaria, m.PublicidadMensual,
                   m.SaldoDiario, m.Venta, m.VentaItem)
}
REGLAS.update({m.Membresia: {'ver': {'dueno'}, 'guardar': set()},
               m.Cuenta: {'ver': {'dueno', 'operativo'}, 'guardar': {'dueno'}},
               m.ParametroCliente: {'ver': {'dueno', 'operativo'}, 'guardar': {'dueno'}}})
SOLO_CONSOLA = {m.Bajada, m.Original, m.Secreto, m.RegistroAcceso}
EDITABLES = tuple(modelo for modelo, reglas in REGLAS.items() if reglas['guardar'])
CONSULTABLES = tuple(REGLAS)


def para_usuario(usuario, request=None):
    return DatosDelUsuario(usuario, request)


class DatosDelUsuario:
    def __init__(self, usuario, request=None):
        self.usuario, self.request = usuario, request

    def _habilitado(self):
        return self.usuario.is_authenticated and self.usuario.is_active

    def _permiso(self, nombre):
        # Ser superusuario no reemplaza una asignación explícita.
        return Permission.objects.filter(
            Q(user=self.usuario) | Q(group__user=self.usuario),
            content_type__app_label='datos', content_type__model='cliente', codename=nombre,
        ).exists()

    def _clientes(self, modelo, accion):
        if modelo not in REGLAS or not self._habilitado():
            return m.Cliente.objects.none()
        roles = REGLAS[modelo][accion]
        clientes = m.Cliente.objects.filter(activo=True)
        permiso = 'ver_todos_los_clientes' if accion == 'ver' else 'administrar_todos_los_clientes'
        if roles and self._permiso(permiso):
            return clientes
        return clientes.filter(membresia__usuario=self.usuario, membresia__rol__in=roles)

    def _registrar(self, accion, modelo, **datos):
        return registrar(accion, usuario=self.usuario, request=self.request,
                         modelo=modelo._meta.model_name, **datos)

    def consultar(self, modelo, *, cliente_id=None, pk=None):
        clientes = self._clientes(modelo, 'ver')
        campo = 'pk' if modelo is m.Cliente else 'cliente_id'
        if modelo not in REGLAS or (cliente_id is not None and not clientes.filter(pk=cliente_id).exists()):
            self._registrar('consulta_rechazada', modelo, independiente=True,
                            detalle={'cliente_solicitado': cliente_id, 'pk': pk})
            return []
        datos = modelo.objects.filter(**{f'{campo}__in': clientes.values('pk')})
        if cliente_id is not None:
            datos = datos.filter(**{campo: cliente_id})
        if pk is not None:
            datos = datos.filter(pk=pk)
        filas = list(datos.values())
        if (pk is not None and not filas) or (cliente_id is None and pk is None and not clientes.exists()):
            self._registrar('consulta_rechazada', modelo, independiente=True, detalle={'pk': pk})
        else:
            # Una consulta conjunta deja una entrada por cliente, incluso sin filas.
            ids = [cliente_id] if cliente_id is not None else list(clientes.values_list('pk', flat=True))
            for cid in ids:
                cantidad = sum((fila['id'] if modelo is m.Cliente else fila['cliente_id']) == cid for fila in filas)
                self._registrar('consulta', modelo, cliente_id=cid, filas=cantidad)
        return filas

    def guardar(self, dato):
        modelo = type(dato)
        try:
            with transaction.atomic():
                cid = getattr(dato, 'cliente_id', None)
                if not self._clientes(modelo, 'guardar').select_for_update().filter(pk=cid).exists():
                    raise PermissionDenied('No tenés acceso de escritura a este cliente.')
                antes = None
                if dato.pk is not None:
                    antes = modelo.objects.select_for_update().filter(pk=dato.pk, cliente_id=cid).values().first()
                    if antes is None:
                        raise PermissionDenied('No tenés acceso de escritura a este cliente.')
                dato.save(force_insert=dato.pk is None, force_update=dato.pk is not None)
                despues = modelo.objects.filter(pk=dato.pk).values().get()
                cambios = {campo: {'anterior': (antes or {}).get(campo), 'nuevo': valor}
                           for campo, valor in despues.items() if (antes or {}).get(campo) != valor}
                self._registrar('guardado', modelo, cliente_id=cid, filas=1, detalle=cambios)
        except (PermissionDenied, ValidationError, IntegrityError):
            self._registrar('guardado_rechazado', modelo, independiente=True,
                            detalle={'cliente_solicitado': getattr(dato, 'cliente_id', None), 'pk': dato.pk})
            raise
        return dato
