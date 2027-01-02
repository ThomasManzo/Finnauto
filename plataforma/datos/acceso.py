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
# Lo que se hace en «Por pagar», «Por cobrar», «Extractos», «Compras», «Gastos», «Impuestos» y «Conexiones». Por ahora, solo el dueño y el equipo.
REGLAS.update({modelo: {'ver': {'dueno', 'operativo'}, 'guardar': {'dueno'}} for modelo in (m.Adjunto, m.Bajada, m.Clasificacion, m.Compra, m.Comprobante, m.CuentaContable, m.Emisor, m.Extracto, m.Factura, m.Gasto, m.Marca, m.Vencimiento)})
REGLAS.update({modelo: {'ver': {'dueno'}, 'guardar': {'dueno'}} for modelo in (m.FechaImpuesto, m.IngresosBrutosMes, m.IvaMes, m.LibroArca, m.Presupuesto, m.Revisado)})
REGLAS.update({m.Contacto: {'ver': {'dueno'}, 'guardar': {'dueno'}}, m.Reclamo: {'ver': {'dueno'}, 'guardar': {'dueno'}}, m.Propuesta: {'ver': {'dueno'}, 'guardar': {'dueno'}}, m.FotoCaja: {'ver': {'dueno'}, 'guardar': set()},
               m.Asistente: {'ver': {'dueno'}, 'guardar': {'dueno'}}, m.Buzon: {'ver': {'dueno'}, 'guardar': {'dueno'}}, m.Recibida: {'ver': {'dueno'}, 'guardar': {'dueno'}}})
# Administración: lo del día a día, sin ver resultados, impuestos ni conexiones. Lo que no está en estas dos listas no lo ve ni lo toca.
ADMINISTRA = {m.Adjunto, m.Comprobante, m.Contacto, m.Gasto, m.Marca, m.Propuesta, m.Recibida, m.Reclamo}
SOLO_MIRA = {m.Buzon, m.Cambio, m.Carga, m.Cliente, m.Compra, m.Corrida, m.Cotizacion, m.Cuenta, m.Movimiento, m.ParametroCliente, m.SaldoDiario, m.Vencimiento, m.Venta, m.VentaItem}
for modelo, reglas in REGLAS.items():
    if modelo in ADMINISTRA:
        reglas['guardar'] = reglas['guardar'] | {'admin'}
    if modelo in ADMINISTRA | SOLO_MIRA:
        reglas['ver'] = reglas['ver'] | {'admin'}
# Qué pantallas ve cada persona de un cliente. Tablas, Historial y Buscar son del equipo de finauto.
PANTALLAS = {'admin': {'pagos', 'cobros', 'gastos', 'cuentas', 'cruce', 'stock'}, 'dueno': {'inicio', 'caja', 'pagos', 'cobros', 'gastos', 'facturas', 'extractos', 'cuentas', 'cruce', 'stock', 'mes', 'iva', 'ventas', 'conexiones'}, 'operativo': {'cuentas', 'cruce', 'stock', 'conexiones'}}
# Titulares no es de ningún cliente: son noticias públicas. Las llaves de las computadoras tienen su pantalla, solo para el equipo (vistas_conexiones.py).
SOLO_CONSOLA = {m.Aviso, m.Guardado, m.LlaveEnvio, m.Original, m.Secreto, m.RegistroAcceso, m.Titulares}
EDITABLES = tuple(modelo for modelo, reglas in REGLAS.items() if reglas['guardar'])
CONSULTABLES = tuple(REGLAS)


def para_usuario(usuario, request=None):
    return DatosDelUsuario(usuario, request)


def es_del_equipo(usuario):
    """Alguien de finauto: ve a todos los clientes o entra a la administración. Su contraseña nunca se cambia con un link."""
    acceso = para_usuario(usuario)
    return usuario.is_staff or usuario.is_superuser or acceso.es_interno() or acceso._permiso('administrar_todos_los_clientes')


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

    def es_interno(self):
        return self._habilitado() and self._permiso('ver_todos_los_clientes')

    def pantallas(self):
        """Los clientes activos que puede ver esta persona, con las pantallas que le tocan en cada uno."""
        if self.es_interno():
            return [(c, PANTALLAS['dueno']) for c in m.Cliente.objects.filter(activo=True).order_by('nombre', 'pk')]
        if not self._habilitado():
            return []
        return [(x.cliente, PANTALLAS[x.rol]) for x in m.Membresia.objects.filter(usuario=self.usuario, cliente__activo=True)
                .select_related('cliente').order_by('cliente__nombre', 'cliente_id')]

    def cliente_en_pantalla(self, codigo, pantalla):
        from django.http import Http404
        for cliente, permitidas in self.pantallas():
            if cliente.codigo == codigo and pantalla in permitidas:
                return cliente
        self._registrar('consulta_rechazada', m.Cliente, independiente=True, detalle={'pantalla': pantalla})
        raise Http404

    def _clientes(self, modelo, accion):
        if modelo not in REGLAS or not self._habilitado():
            return m.Cliente.objects.none()
        roles = REGLAS[modelo][accion]
        clientes = m.Cliente.objects.filter(activo=True)
        permiso = 'ver_todos_los_clientes' if accion == 'ver' else 'administrar_todos_los_clientes'
        if roles and self._permiso(permiso):
            return clientes
        return clientes.filter(membresia__usuario=self.usuario, membresia__rol__in=roles)

    def puede_guardar(self, modelo, cliente):
        return self._clientes(modelo, 'guardar').filter(pk=cliente.pk).exists()

    def puede_aprobar(self, cliente):
        """Decidir qué se paga es del dueño y del equipo, no de quien lo propone."""
        return self._habilitado() and (self._permiso('administrar_todos_los_clientes') or m.Membresia.objects.filter(usuario=self.usuario, cliente=cliente, cliente__activo=True, rol='dueno').exists())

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

    def consulta_interna(self, modelo, codigo, *, incluir_bajas=False):
        # Devolvemos la consulta sin leer filas: la base puede contar y paginar.
        from django.http import Http404
        cliente = m.Cliente.objects.filter(codigo=codigo, activo=True).first()
        if (modelo not in REGLAS or not self._habilitado()
                or not self._permiso('ver_todos_los_clientes') or cliente is None):
            self._registrar('consulta_rechazada', modelo, independiente=True)
            raise Http404
        gestor = modelo.todos if incluir_bajas and hasattr(modelo, 'todos') else modelo.objects
        campo = 'pk' if modelo is m.Cliente else 'cliente_id'
        return gestor.filter(**{campo: cliente.pk})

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
                           for campo, valor in despues.items() if (antes or {}).get(campo) != valor and not isinstance(valor, (bytes, memoryview))}
                self._registrar('guardado', modelo, cliente_id=cid, filas=1, detalle=cambios)
        except (PermissionDenied, ValidationError, IntegrityError):
            self._registrar('guardado_rechazado', modelo, independiente=True,
                            detalle={'cliente_solicitado': getattr(dato, 'cliente_id', None), 'pk': dato.pk})
            raise
        return dato
