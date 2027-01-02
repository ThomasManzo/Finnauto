from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from .conectores import ARCHIVOS


class Moneda(models.TextChoices):
    ARS = "ARS", "Pesos argentinos"
    USD = "USD", "Dólares estadounidenses"


def dinero(**opciones):
    return models.DecimalField(max_digits=18, decimal_places=2, **opciones)


class Cliente(models.Model):
    codigo = models.SlugField(unique=True)
    nombre = models.CharField(max_length=200)
    activo = models.BooleanField(default=True)

    class Meta:
        permissions = [("ver_todos_los_clientes", "Puede ver los datos de todos los clientes"),
                       ("administrar_todos_los_clientes", "Puede guardar en todos los clientes")]


class DatoCliente(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE)
    vinculos_cliente = ()

    class Meta:
        abstract = True

    def validar_vinculos(self):
        # La base comprueba lo mismo incluso para escrituras en bloque.
        for campo in self.vinculos_cliente:
            if getattr(self, f"{campo}_id") is not None:
                relacionado = getattr(self, campo)
                if relacionado.cliente_id != self.cliente_id:
                    raise ValidationError({campo: "El dato relacionado pertenece a otro cliente."})

    def clean(self):
        super().clean()
        self.validar_vinculos()

    def save(self, *args, **kwargs):
        self.validar_vinculos()
        return super().save(*args, **kwargs)


class Membresia(DatoCliente):
    class Rol(models.TextChoices):
        DUENO = "dueno", "Dueño"
        OPERATIVO = "operativo", "Operativo"
        ADMINISTRACION = "admin", "Administración"  # Carga, reclama y propone pagos. No los aprueba ni ve resultados.

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    rol = models.CharField(max_length=12, choices=Rol.choices)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "usuario"), name="membresia_cliente_usuario",
        )]


class Cuenta(DatoCliente):
    class Clase(models.TextChoices):
        BANCO = "banco", "Banco"
        BILLETERA = "billetera", "Billetera"
        CAJA = "caja", "Caja"

    identificador = models.SlugField()
    clase = models.CharField(max_length=12, choices=Clase.choices)
    entidad = models.CharField(max_length=100)
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    descubierto = dinero(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("cliente", "identificador"), name="cuenta_identificador"),
            models.UniqueConstraint(fields=("cliente", "id"), name="cuenta_cliente_id"),
        ]


class Corrida(DatoCliente):
    class Estado(models.TextChoices):
        OK = "ok", "Bien"
        FALLO = "fallo", "Falló"
        PARCIAL = "parcial", "Parcial"

    fuente = models.CharField(max_length=100)
    inicio = models.DateTimeField()
    fin = models.DateTimeField()
    estado = models.CharField(max_length=7, choices=Estado.choices)
    leidas = models.PositiveIntegerField(default=0)
    nuevas = models.PositiveIntegerField(default=0)
    actualizadas = models.PositiveIntegerField(default=0)
    repetidas = models.PositiveIntegerField(default=0)
    rechazadas = models.PositiveIntegerField(default=0)
    mensaje = models.TextField(blank=True)
    es_control = models.BooleanField(default=False)
    detalle_control = models.JSONField(default=dict, blank=True)
    original = models.ForeignKey("Original", null=True, on_delete=models.PROTECT)
    bajas = models.PositiveIntegerField(default=0)
    posteriores = models.PositiveIntegerField(default=0)
    parametros = models.JSONField(default=dict)
    vinculos_cliente = ("original",)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("cliente", "id"), name="corrida_cliente_id"),
            models.UniqueConstraint(
                fields=("cliente", "fuente"), condition=models.Q(es_control=True),
                name="corrida_ultimo_control",
            ),
        ]


class InmutableQuerySet(models.QuerySet):
    def bulk_create(self, objs, batch_size=None, ignore_conflicts=False, update_conflicts=False,
                    update_fields=None, unique_fields=None):
        if update_conflicts:
            raise ValidationError("Este registro se conserva sin cambios.")
        return super().bulk_create(objs, batch_size=batch_size, ignore_conflicts=ignore_conflicts,
                                   update_fields=update_fields, unique_fields=unique_fields)

    def update(self, **kwargs):
        raise ValidationError("Este registro se conserva sin cambios.")

    def delete(self):
        raise ValidationError("Este registro se conserva sin cambios.")

    def bulk_update(self, *args, **kwargs):
        raise ValidationError("Este registro se conserva sin cambios.")


class Inmutable(DatoCliente):
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT)
    objects = InmutableQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding or (self.pk is not None and type(self).objects.filter(pk=self.pk).exists()):
            raise ValidationError("Este registro se conserva sin cambios.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Este registro se conserva sin cambios.")


class Original(Inmutable):
    fuente = models.CharField(max_length=100)
    sha256 = models.CharField(max_length=64)
    tamano = models.PositiveBigIntegerField()
    contenido = models.BinaryField()
    primera_vez = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("cliente", "fuente", "sha256"), name="original_contenido"),
            models.UniqueConstraint(fields=("cliente", "id"), name="original_cliente_id"),
        ]


class Cambio(Inmutable):
    corrida = models.ForeignKey(Corrida, on_delete=models.PROTECT)
    tipo = models.CharField(max_length=50)
    registro = models.PositiveBigIntegerField()
    accion = models.CharField(max_length=20)
    antes = models.JSONField()
    despues = models.JSONField()
    momento = models.DateTimeField(auto_now_add=True)
    vinculos_cliente = ("corrida",)

    def validar_vinculos(self):
        super().validar_vinculos()
        from django.apps import apps
        permitidos = {'movimiento', 'saldodiario', 'venta', 'publicidaddiaria',
                      'liberacion', 'flexmensual', 'publicidadmensual', 'cotizacion', 'carga'}
        if self.tipo not in permitidos or not apps.get_model('datos', self.tipo).todos.filter(
                pk=self.registro, cliente_id=self.cliente_id).exists():
            raise ValidationError("El registro del historial no pertenece a este cliente.")


class Vigentes(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(baja_en__isnull=True)


class Importado(DatoCliente):
    baja_en = models.DateTimeField(null=True, blank=True)
    corrida_alta = models.ForeignKey(Corrida, null=True, on_delete=models.PROTECT, related_name="+")
    corrida_cambio = models.ForeignKey(Corrida, null=True, on_delete=models.PROTECT, related_name="+")
    corrida_baja = models.ForeignKey(Corrida, null=True, on_delete=models.PROTECT, related_name="+")
    base_identidad = models.TextField(blank=True)
    objects = Vigentes()
    todos = models.Manager()

    class Meta:
        abstract = True
        base_manager_name = "todos"

    def validar_vinculos(self):
        super().validar_vinculos()
        for campo in ("corrida_alta", "corrida_cambio", "corrida_baja"):
            if getattr(self, campo + "_id") and getattr(self, campo).cliente_id != self.cliente_id:
                raise ValidationError("La corrida pertenece a otro cliente.")


class Carga(Importado):
    solapa = models.CharField(max_length=100)
    clave = models.CharField(max_length=64)
    datos = models.JSONField()
    fecha = models.DateField(null=True, blank=True)

    class Meta:
        base_manager_name = "todos"
        constraints = [models.UniqueConstraint(fields=("cliente", "solapa", "clave"), name="carga_cliente_solapa_clave")]


class ItemsVigentes(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(venta__baja_en__isnull=True)


class DatoCuenta(Importado):
    cuenta = models.ForeignKey(Cuenta, on_delete=models.CASCADE)
    fuente = models.CharField(max_length=100)
    fecha = models.DateField()
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    vinculos_cliente = ("cuenta",)

    class Meta:
        abstract = True


class Movimiento(DatoCuenta):
    class Tipo(models.TextChoices):
        IMPUESTO = "impuesto", "Impuesto"
        COMISION = "comision", "Comisión"
        TRANSFERENCIA = "transferencia", "Transferencia"
        VENTA = "venta", "Venta"
        OTRO = "otro", "Otro"

    clave = models.CharField(max_length=64)
    id_externo = models.TextField(blank=True)
    instante = models.DateTimeField(null=True, blank=True)
    orden_origen = models.PositiveIntegerField(null=True, blank=True)
    fecha_acreditacion = models.DateField(null=True, blank=True)
    liberado_en = models.DateTimeField(null=True, blank=True)
    descripcion = models.TextField()
    referencia = models.TextField(blank=True)
    monto = dinero()
    saldo = dinero(null=True, blank=True)
    tipo = models.CharField(max_length=15, choices=Tipo.choices)
    corrida = models.ForeignKey(Corrida, on_delete=models.PROTECT)
    vinculos_cliente = ("cuenta", "corrida")

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "fuente", "cuenta", "clave"), name="movimiento_clave",
        )]


class SaldoDiario(DatoCuenta):
    saldo = dinero(null=True, blank=True)
    disponible = dinero(null=True, blank=True)
    a_liberar = dinero(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "fuente", "cuenta", "fecha"), name="saldo_fecha",
        )]


class Venta(Importado):
    class Canal(models.TextChoices):
        ML = "mercadolibre", "Mercado Libre"
        TN = "tiendanube", "Tiendanube"
        MOSTRADOR = "mostrador", "Mostrador"

    fuente = models.CharField(max_length=100)
    tienda = models.SlugField()
    canal = models.CharField(max_length=15, choices=Canal.choices)
    id_externo = models.CharField(max_length=120)
    fecha = models.DateTimeField()
    estado = models.TextField()
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    bruto = dinero(default=Decimal(0))
    cargos = dinero(default=Decimal(0))
    envio_cobrado = dinero(default=Decimal(0))
    costo_envio = dinero(default=Decimal(0))
    descuentos = dinero(default=Decimal(0))
    reembolsos = dinero(default=Decimal(0))
    otros_cargos = dinero(default=Decimal(0))
    total = dinero()
    neto_cobrado = dinero(null=True, blank=True)
    provincia = models.TextField(blank=True)
    forma_entrega = models.TextField(blank=True)
    ids_pago_mp = models.JSONField(default=list, blank=True)
    acreditado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("cliente", "fuente", "tienda", "id_externo"), name="venta_clave",
            ),
            models.UniqueConstraint(fields=("cliente", "id"), name="venta_cliente_id"),
        ]


class VentaItem(DatoCliente):
    objects = ItemsVigentes()
    todos = models.Manager()
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="items")
    posicion = models.PositiveIntegerField()
    sku = models.TextField(blank=True)
    titulo = models.TextField(blank=True)
    unidades = models.PositiveIntegerField()
    precio_unitario = dinero()
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    # Mercado Libre puede cancelar un producto de un paquete y no los otros. Vacío: el mismo estado de la venta.
    estado = models.TextField(blank=True, default="")
    vinculos_cliente = ("venta",)
    CAMPOS = ("posicion", "sku", "titulo", "unidades", "precio_unitario", "moneda", "estado")

    @staticmethod
    def comparable(fila):
        """Sin estado propio no se nombra: así el historial anterior a esta columna se sigue leyendo igual."""
        return {campo: valor for campo, valor in fila.items() if campo != "estado" or valor}

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "venta", "posicion"), name="venta_item_posicion",
        )]


class PublicidadDiaria(Importado):
    fuente = models.CharField(max_length=100)
    tienda = models.SlugField()
    fecha = models.DateField()
    publicacion = models.CharField(max_length=120)
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    costo = dinero()
    clics = models.PositiveIntegerField()
    ventas_atribuidas = dinero()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "fuente", "tienda", "fecha", "publicacion"),
            name="publicidad_clave",
        )]


class ParametroCliente(DatoCliente):
    nombre = models.SlugField()
    valor = models.DecimalField(max_digits=18, decimal_places=8)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "nombre"), name="parametro_cliente_nombre",
        )]

    def save(self, *args, **kwargs):
        from .cuentas import CORTE, leer_corte  # Esa regla usa los modelos.
        if self.nombre == CORTE and leer_corte(self.valor) is None:
            raise ValidationError('La fecha de corte tiene que ser un día posible, que no sea futuro.')
        super().save(*args, **kwargs)


class FlexMensual(Importado):
    clave = models.CharField(max_length=64)
    periodo = models.DateField()
    proveedor = models.TextField()
    envios = models.PositiveIntegerField(null=True, blank=True)
    importe = dinero()
    fecha_factura = models.DateField(null=True, blank=True)
    notas = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "clave"), name="flex_cliente_clave")]


class PublicidadMensual(Importado):
    clave = models.CharField(max_length=64)
    periodo = models.DateField()
    plataforma = models.TextField()
    importe = dinero()
    fuente = models.TextField(blank=True)
    notas = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "clave"), name="publicidad_mes_cliente_clave")]


class Cotizacion(Importado):
    class Tipo(models.TextChoices):
        OFICIAL = "oficial", "Oficial"
        MEP = "mep", "MEP"
        BLUE = "blue", "Blue"

    origen = models.CharField(max_length=100)
    fecha = models.DateField()
    tipo = models.CharField(max_length=7, choices=Tipo.choices)
    moneda_base = models.CharField(max_length=3, choices=Moneda.choices, default=Moneda.USD)
    moneda = models.CharField(max_length=3, choices=Moneda.choices, default=Moneda.ARS)
    compra = models.DecimalField(max_digits=18, decimal_places=4)
    venta = models.DecimalField(max_digits=18, decimal_places=4)
    fuente = models.TextField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "origen", "fecha", "tipo", "moneda_base", "moneda"), name="cotizacion_clave",
        )]


class Liberacion(DatoCuenta):
    clave = models.CharField(max_length=64)
    id_externo = models.TextField()
    instante = models.DateTimeField()
    descripcion = models.TextField()
    credito = dinero()
    debito = dinero()
    saldo = dinero()
    medio = models.TextField(blank=True)
    unidad = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "fuente", "cuenta", "clave"), name="liberacion_clave",
        )]


class RegistroAcceso(models.Model):
    momento = models.DateTimeField(auto_now_add=True, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    nombre_usuario = models.TextField()
    origen = models.CharField(max_length=8, choices=[('web', 'Web'), ('consola', 'Consola')])
    accion = models.CharField(max_length=40, db_index=True)
    cliente = models.ForeignKey(Cliente, null=True, on_delete=models.PROTECT)
    modelo = models.CharField(max_length=100, blank=True)
    filas = models.PositiveIntegerField(default=0)
    ip = models.GenericIPAddressField(null=True)
    detalle = models.JSONField(default=dict)
    objects = InmutableQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if not self._state.adding or (self.pk is not None and type(self).objects.filter(pk=self.pk).exists()):
            raise ValidationError('El registro de accesos se conserva sin cambios.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('El registro de accesos se conserva sin cambios.')


class Secreto(models.Model):
    cliente = models.ForeignKey(Cliente, null=True, on_delete=models.PROTECT)
    nombre = models.SlugField()
    valor_cifrado = models.BinaryField()
    version_clave = models.CharField(max_length=64)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'nombre'),
                       nulls_distinct=False, name='secreto_cliente_nombre')]

    def __str__(self):
        return f'Secreto {self.nombre} (valor oculto)'


class Bajada(DatoCliente):
    fuente = models.CharField(max_length=30, choices=[(f, f) for f in ARCHIVOS])
    activa = models.BooleanField(default=False)
    ultimo_intento = models.DateTimeField(null=True)
    ultimo_exito = models.DateTimeField(null=True)
    fallos_seguidos = models.PositiveIntegerField(default=0)
    proximo_intento = models.DateTimeField(null=True)
    motivo = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'fuente'), name='bajada_cliente_fuente')]


class LlaveEnvio(DatoCliente):
    """La llave con la que una computadora manda archivos. Se guarda su huella: la llave queda solo en esa computadora."""
    nombre = models.CharField(max_length=60)
    huella = models.CharField(max_length=64, unique=True)
    tipos = models.JSONField(default=list)
    activa = models.BooleanField(default=True)
    creada = models.DateTimeField(default=timezone.now)
    contactos = models.JSONField(default=dict)  # Cuándo llamó por última vez para cada tipo, aunque fuera para decir que no hay nada nuevo.
    con_problemas = models.JSONField(default=list)  # Los tipos cuyo último paquete no entró bien.

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'nombre'), name='llave_envio_nombre')]

    def __str__(self):
        return f'Llave de {self.nombre}'


class Aviso(models.Model):
    """Un problema abierto y cuándo se avisó. Sin cliente, es del servidor."""
    cliente = models.ForeignKey(Cliente, null=True, on_delete=models.CASCADE)
    clave = models.CharField(max_length=60)
    texto = models.TextField()
    desde = models.DateTimeField()
    avisado_en = models.DateTimeField(null=True)
    cerrado_en = models.DateTimeField(null=True)
    # Quiénes ya tienen este aviso, o el de que se arregló. Si a uno no le llegó, se le insiste solo a ese.
    recibieron = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'clave'),
                       nulls_distinct=False, name='aviso_cliente_clave')]


class Guardado(DatoCliente):
    """Un archivo que la próxima bajada necesita. Se puede volver a pedir, salvo la publicidad vieja."""
    fuente = models.CharField(max_length=30)
    nombre = models.CharField(max_length=80)
    sha256 = models.CharField(max_length=64)
    contenido = models.BinaryField()
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'fuente', 'nombre'), name='guardado_clave')]


class Titulares(models.Model):
    """Los últimos títulos de un canal de noticias. Es público y no pertenece a ningún cliente."""
    canal = models.CharField(max_length=40, unique=True)
    titulares = models.JSONField(default=list)
    intentado = models.DateTimeField(null=True)


class HechoAca(DatoCliente):
    """Lo que carga una persona en la plataforma. Nunca pisa lo que llegó de Tango, de los bancos ni de las planillas."""
    creado = models.DateTimeField(default=timezone.now)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')

    class Meta:
        abstract = True


class Comprobante(HechoAca):
    """Algo para pagar o para cobrar, cargado a mano. No se borra de la base: queda con la fecha en que se quitó."""
    class Tipo(models.TextChoices):
        PAGAR = "pagar", "A pagar"
        COBRAR = "cobrar", "A cobrar"
        CHEQUE = "cheque", "Cheque de un cliente"
        PROPIO = "propio", "Cheque propio"

    tipo = models.CharField(max_length=6, choices=Tipo.choices, default=Tipo.PAGAR)
    quien = models.CharField(max_length=120)
    concepto = models.CharField(max_length=200, blank=True)
    importe = dinero()
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    fecha = models.DateField()
    vence = models.DateField()
    borrado_en = models.DateTimeField(null=True)
    # Cuándo se confirmó que no era nada de lo que ya estaba. Solo puede ser lo mismo que algo que llegue después.
    revisado = models.DateTimeField(default=timezone.now)
    # El número de cada formulario: si llega dos veces, se carga una sola. En un cheque que nació al cobrar o pagar una factura, es el grupo de esa marca.
    envio = models.UUIDField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'envio'), name='comprobante_envio')]


class Compra(HechoAca):
    """Una compra de mercadería cargada a mano, casi siempre desde una proforma. Lo que falta pagar son comprobantes: acá quedan sus números.
    Si después aparece el mismo contenedor en la planilla, manda la planilla."""
    nombre = models.CharField(max_length=80)
    proveedor = models.CharField(max_length=120)
    fecha = models.DateField()
    llega = models.DateField()
    llego = models.DateField(null=True)
    total = dinero()  # Siempre en dólares.
    productos = models.JSONField()  # Uno por renglón: sku, unidades y fob, como texto.
    pagos = models.JSONField(default=list)
    borrado_en = models.DateTimeField(null=True)
    envio = models.UUIDField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'envio'), name='compra_envio')]


class Vencimiento(HechoAca):
    """Hasta cuándo vale un descubierto acordado con un banco. No se pisa: vale el último, mientras el origen siga diciendo lo que decía al cargarlo."""
    cuenta = models.TextField()
    linea = models.TextField(blank=True)
    dia = models.DateField()
    figuraba = models.DateField(null=True)

    class Meta:
        indexes = [models.Index(fields=('cliente', 'cuenta', 'linea'), name='vencimiento_acuerdo')]


class Gasto(HechoAca):
    """Un gasto, un ingreso o un pase entre cuentas propias cargado a mano, y cada vez que se cuenta la caja en efectivo. No se borra de la base."""
    class Tipo(models.TextChoices):
        GASTO = "gasto", "Gasto"
        INGRESO = "ingreso", "Ingreso"
        PASE = "pase", "Pase entre cuentas"
        CONTEO = "conteo", "Conteo de caja"

    tipo = models.CharField(max_length=7, choices=Tipo.choices)
    concepto = models.CharField(max_length=200)
    categoria = models.CharField(max_length=40, blank=True)
    importe = dinero()  # Siempre positivo: el tipo dice de qué lado va.
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    dia = models.DateField()
    cuenta = models.CharField(max_length=160)  # La misma clave que usa `Marca`.
    hacia = models.CharField(max_length=160, blank=True)  # Solo en un pase: a dónde fue.
    borrado_en = models.DateTimeField(null=True)
    envio = models.UUIDField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'envio'), name='gasto_envio')]
        indexes = [models.Index(fields=('cliente', 'dia'), name='gasto_dia')]


class Emisor(HechoAca):
    """Con qué datos factura el cliente desde acá. Si no hay, el cliente factura en su sistema y «Facturas» no aparece."""
    class Condicion(models.TextChoices):
        INSCRIPTO = "inscripto", "Responsable inscripto"
        MONOTRIBUTO = "monotributo", "Monotributo"
        EXENTO = "exento", "IVA exento"

    cuit = models.CharField(max_length=11)
    nombre = models.CharField(max_length=120)
    condicion = models.CharField(max_length=11, choices=Condicion.choices)
    domicilio = models.CharField(max_length=200)
    ingresos_brutos = models.CharField(max_length=30, blank=True)
    inicio = models.DateField()
    punto = models.PositiveIntegerField()
    cbu = models.CharField(max_length=22, blank=True)  # Dónde cobra las facturas de crédito MiPyME.

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente",), name="emisor_unico")]


class Factura(HechoAca):
    """Una factura o nota hecha acá. Autorizada no se toca más: se corrige con una nota de crédito."""
    class Estado(models.TextChoices):
        BORRADOR = "borrador", "Borrador"
        ENVIANDO = "enviando", "Falta confirmar"
        AUTORIZADA = "autorizada", "Autorizada"

    ambiente = models.CharField(max_length=6, default="prueba")
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.BORRADOR)
    tipo = models.PositiveSmallIntegerField()  # El código de ARCA: 1 es factura A, 6 es B, 11 es C.
    punto = models.PositiveIntegerField()
    numero = models.PositiveIntegerField(null=True)
    fecha = models.DateField()
    concepto = models.PositiveSmallIntegerField()  # 1 productos, 2 servicios, 3 las dos cosas.
    desde = models.DateField(null=True)
    hasta = models.DateField(null=True)
    vence = models.DateField(null=True)
    receptor = models.CharField(max_length=120, blank=True)
    receptor_condicion = models.PositiveSmallIntegerField()
    receptor_domicilio = models.CharField(max_length=200, blank=True)
    documento_tipo = models.PositiveSmallIntegerField()
    documento = models.CharField(max_length=11, blank=True)
    con_iva = models.BooleanField()  # Si los precios se cargaron con el IVA adentro.
    renglones = models.JSONField()
    neto = dinero()
    exento = dinero()
    iva = dinero()
    total = dinero()
    alicuotas = models.JSONField(default=list)
    moneda = models.CharField(max_length=3, choices=Moneda.choices, default=Moneda.ARS)
    cambio = models.DecimalField(max_digits=18, decimal_places=6, null=True)  # A cuántos pesos tomó ARCA cada dólar. Admite seis decimales.
    misma_moneda = models.BooleanField(default=False)  # Una en dólares, si además se cobra en dólares.
    circuito = models.CharField(max_length=3, blank=True)  # Solo en las de crédito MiPyME: cómo se puede negociar.
    anula = models.BooleanField(default=False)  # Una nota MiPyME de una factura que el cliente rechazó.
    asociada = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="notas")
    emisor = models.JSONField(default=dict)  # Con qué datos salió, aunque después cambien.
    cae = models.CharField(max_length=14, blank=True)
    cae_vence = models.DateField(null=True)
    enviada_en = models.DateTimeField(null=True)
    motivo = models.TextField(blank=True)  # Lo último que dijo ARCA.
    borrado_en = models.DateTimeField(null=True)
    envio = models.UUIDField()

    vinculos_cliente = ("asociada",)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("cliente", "envio"), name="factura_envio"),
            # Dos comprobantes nunca llevan el mismo número, aunque algo falle en el medio.
            models.UniqueConstraint(fields=("cliente", "ambiente", "tipo", "punto", "numero"), name="factura_numero"),
            models.CheckConstraint(condition=~models.Q(estado="autorizada") | (models.Q(numero__isnull=False, borrado_en__isnull=True) & ~models.Q(cae="")), name="factura_autorizada_completa"),
        ]


class CuentaContable(HechoAca):
    """El número que le pone el contador a cada cuenta de los asientos."""
    nombre = models.CharField(max_length=200)
    codigo = models.CharField(max_length=40, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'nombre'), name='cuenta_contable_nombre')]


class Clasificacion(HechoAca):
    """De qué es un movimiento que el banco no explica. Vale para todos los que tengan la misma clave (ver `clasificar.py`). Sin cuenta, se olvidó."""
    clave = models.CharField(max_length=200)
    entra = models.BooleanField()
    texto = models.CharField(max_length=200)
    cuenta = models.CharField(max_length=80, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('cliente', 'clave', 'entra'), name='clasificacion_clave')]


class SobrePago(HechoAca):
    """Dice de qué pago pendiente se trata: de dónde viene y su clave, que es la misma de una bajada a otra."""
    origen = models.CharField(max_length=100, blank=True)
    clave = models.CharField(max_length=64, blank=True)

    class Meta:
        abstract = True


class Adjunto(SobrePago):
    """El archivo de un comprobante. Sin clave es un borrador: se subió y todavía no se confirmó de qué pago es."""
    nombre = models.CharField(max_length=150)
    tipo = models.CharField(max_length=40)
    sha256 = models.CharField(max_length=64)
    contenido = models.BinaryField()
    borrado_en = models.DateTimeField(null=True)
    leido = models.JSONField(default=dict)  # Lo que dice la factura, si se pudo leer: CUIT, número, importe y fechas.

    class Meta:
        indexes = [models.Index(fields=('cliente', 'origen', 'clave'), name='adjunto_pago')]


class Buzon(HechoAca):
    """La dirección de mail de un cliente para mandar facturas. Al cambiarla, la anterior queda apagada."""
    codigo = models.CharField(max_length=20, unique=True)
    activo = models.BooleanField(default=True)
    # El número que manda Gmail para permitir el reenvío automático.
    codigo_gmail = models.CharField(max_length=12, blank=True)
    codigo_llego = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente",), condition=models.Q(activo=True), name="buzon_activo")]


class Recibida(DatoCliente):
    """Una factura que llegó por mail. No cuenta en ningún número: espera a que una persona la cargue o la descarte."""
    class Estado(models.TextChoices):
        ESPERA = "espera", "Para cargar"
        CARGADA = "cargada", "Cargada"
        DESCARTADA = "descartada", "Descartada"

    llego = models.DateTimeField()
    de = models.CharField(max_length=200, blank=True)  # Lo que dice el mail: no está comprobado.
    asunto = models.CharField(max_length=200, blank=True)
    nombre = models.CharField(max_length=150)
    tipo = models.CharField(max_length=40)
    sha256 = models.CharField(max_length=64)
    contenido = models.BinaryField()
    leido = models.JSONField(default=dict)
    leido_en = models.DateTimeField(null=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ESPERA)
    resuelto_en = models.DateTimeField(null=True)
    resuelto_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "sha256"), name="recibida_archivo")]
        indexes = [models.Index(fields=("cliente", "estado"), name="recibida_estado")]


class Asistente(HechoAca):
    """El permiso que dio una persona para que su Claude o su ChatGPT consulte los números. De las llaves se guarda la huella, no la llave."""
    programa = models.CharField(max_length=200)  # Cómo se presenta: ver PROGRAMAS en asistentes.py.
    sello = models.CharField(max_length=64)      # Cambia con la contraseña de la persona.
    desafio = models.CharField(max_length=43)    # Con esto se comprueba que quien canjea el código es quien lo pidió.
    codigo = models.CharField(max_length=64, unique=True)
    llave = models.CharField(max_length=64, blank=True, db_index=True)
    llave_vence = models.DateTimeField(null=True)
    renueva = models.CharField(max_length=64, blank=True, db_index=True)
    renueva_antes = models.CharField(max_length=64, blank=True, db_index=True)
    renueva_vence = models.DateTimeField()
    renovado_en = models.DateTimeField(null=True)
    cortado_en = models.DateTimeField(null=True)


class Extracto(HechoAca):
    """Un extracto del banco subido a mano. Sin `cargado_en` es una vista previa: se leyó y todavía no se sumó a nada."""
    nombre = models.CharField(max_length=150)
    sha256 = models.CharField(max_length=64)
    contenido = models.BinaryField()
    banco = models.CharField(max_length=40)
    cuenta = models.CharField(max_length=60, blank=True)
    con_numero = models.BooleanField(default=True)  # Si no se sabe de qué cuenta es, la elige la persona.
    desde = models.DateField()
    hasta = models.DateField()
    saldo = dinero()
    # Con los mismos campos que las listas `Banco_movimientos` y `Banco_saldos`.
    movimientos = models.JSONField()
    saldos = models.JSONField()
    acuerdo = models.JSONField(null=True)  # El descubierto acordado, si el resumen lo dice: importe y vence.
    agrego = models.PositiveIntegerField(default=0)  # Cuántos no estaban al cargarlo.
    cargado_en = models.DateTimeField(null=True)
    borrado_en = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=("cliente", "cargado_en"), name="extracto_cliente")]


class LibroArca(HechoAca):
    """Un archivo de ARCA subido a mano: los comprobantes que se hicieron, los que se recibieron o la declaración de IVA de un mes.
    Dos archivos pueden pisarse: el mismo comprobante cuenta una sola vez (ver `iva.py`)."""
    class Lado(models.TextChoices):
        VENTAS = "ventas", "Ventas"
        COMPRAS = "compras", "Compras"
        DECLARACION = "declaracion", "Declaración de IVA"

    lado = models.CharField(max_length=11, choices=Lado.choices)
    nombre = models.CharField(max_length=150)
    sha256 = models.CharField(max_length=64)
    contenido = models.BinaryField()
    cuit = models.CharField(max_length=11, blank=True)  # El CSV de emitidos no lo dice.
    desde = models.DateField()
    hasta = models.DateField()
    datos = models.JSONField()  # Una lista de comprobantes, en pesos; o los importes de la declaración.
    borrado_en = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=("cliente", "lado", "desde"), name="libro_arca_cliente")]


class IvaMes(HechoAca):
    """Lo que entra en el IVA de un mes y no está en los comprobantes: lo pagado en la aduana y lo que ya retuvieron o percibieron."""
    mes = models.DateField()
    importacion = dinero(default=Decimal(0))
    a_cuenta = dinero(default=Decimal(0))

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "mes"), name="iva_mes")]


class Contacto(HechoAca):
    """Lo que hace falta para reclamarle a un cliente y saber si paga. Se reconoce por el nombre simple (ver `compromisos.nombre_simple`)."""
    class Paga(models.TextChoices):
        SEGURO = "seguro", "Paga en fecha"
        TARDE = "tarde", "Paga tarde"
        DUDOSO = "dudoso", "Dudoso"

    clave = models.CharField(max_length=250)
    nombre = models.CharField(max_length=250)
    telefono = models.CharField(max_length=20, blank=True)  # Solo números, con el código de país.
    mail = models.EmailField(blank=True)
    cuit = models.CharField(max_length=11, blank=True)
    paga = models.CharField(max_length=6, choices=Paga.choices, blank=True)
    situacion = models.JSONField(null=True)  # Lo último que dijo la Central de Deudores del Banco Central.
    situacion_en = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "clave"), name="contacto_clave")]


class Reclamo(HechoAca):
    """Cada vez que se le reclamó a alguien y qué contestó."""
    clave = models.CharField(max_length=250)
    dia = models.DateField()
    nota = models.CharField(max_length=300, blank=True)
    promesa = models.DateField(null=True)
    borrado_en = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=("cliente", "clave"), name="reclamo_clave")]


class Propuesta(SobrePago):
    """Un pago que se propone hacer. Quien decide lo aprueba o no; el pago se hace afuera y después se marca en «Por pagar»."""
    class Estado(models.TextChoices):
        PROPUESTO = "propuesto", "Falta decidir"
        APROBADO = "aprobado", "Aprobado"
        RECHAZADO = "rechazado", "No se paga"

    importe = dinero()
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    quien = models.CharField(max_length=250)
    dia = models.DateField()
    estado = models.CharField(max_length=9, choices=Estado.choices, default=Estado.PROPUESTO)
    resuelto_en = models.DateTimeField(null=True)
    resuelto_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    borrado_en = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "origen", "clave"), condition=models.Q(borrado_en=None), name="propuesta_vigente")]


class FotoCaja(DatoCliente):
    """Lo que se esperaba de la caja un día. Se guarda sola, una por día, y no se corrige: sirve para comparar con lo que pasó."""
    dia = models.DateField()
    datos = models.JSONField()
    creado = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "dia"), name="foto_caja_dia")]


class Presupuesto(HechoAca):
    """Cuánto se piensa gastar por mes en una categoría. Vale desde ese mes hasta que otro lo cambie."""
    categoria = models.CharField(max_length=120)
    desde = models.DateField()
    importe = dinero(null=True)  # Vacío: desde ese mes no hay presupuesto.

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "categoria", "desde"), name="presupuesto_desde")]


class FechaImpuesto(HechoAca):
    """Qué día del mes vence cada impuesto de este cliente. El importe sale de «IVA» e «Ingresos Brutos», o se escribe."""
    impuesto = models.CharField(max_length=60)
    dia = models.PositiveSmallIntegerField()
    importe = dinero(null=True)
    borrado_en = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "impuesto"), condition=models.Q(borrado_en=None), name="fecha_impuesto_vigente")]


class Revisado(HechoAca):
    """Algo que la plataforma marcó y una persona ya miró: no se vuelve a mostrar. También, un paso del cierre de mes."""
    que = models.CharField(max_length=30)
    clave = models.CharField(max_length=120)
    nota = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "que", "clave"), name="revisado_clave")]


class IngresosBrutosMes(HechoAca):
    """Ingresos Brutos de un mes. Los porcentajes valen desde ese mes hasta que otro traiga nuevos (ver `iibb.py`)."""
    mes = models.DateField()
    provincias = models.JSONField(default=list)  # Una por renglón: provincia, reparto y alicuota, como texto. Vacío: siguen los de antes.
    ventas = dinero(null=True)  # Sin IVA. Vacío: salen de ARCA o de Tango.
    cargado = models.JSONField(default=dict)  # Por provincia: lo retenido y lo que había a favor, si alguien lo escribió.

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "mes"), name="ingresos_brutos_mes")]


class Marca(SobrePago):
    class Tipo(models.TextChoices):
        PAGO = "pago", "Pagado"
        FECHA = "fecha", "Otra fecha"

    # Las que se hicieron juntas se deshacen juntas.
    grupo = models.UUIDField(default=uuid4)
    tipo = models.CharField(max_length=5, choices=Tipo.choices)
    dia = models.DateField()
    importe = dinero(null=True)
    # Cuántos pesos se movieron, si no es lo mismo que `importe`: estaba en dólares, o una parte fue retención o descuento.
    pesos = dinero(null=True)
    cuenta = models.CharField(max_length=160, blank=True)
    # Si se cobró o se pagó con un cheque que ya estaba en la lista: «origen clave». Así el mismo cheque no paga dos facturas.
    cheque = models.CharField(max_length=250, blank=True)
    # El mismo pago cargado por dos caminos: se marca en los dos y se resta de la caja una sola vez.
    repetida = models.BooleanField(default=False)
    figuraba = dinero()  # Lo pendiente según el origen en ese momento.
    quedaba = dinero()   # Lo pendiente según la plataforma, con lo ya marcado.
    # Cómo se veía: el renglón de origen puede desaparecer cuando el pago se carga en Tango.
    quien = models.CharField(max_length=250)
    concepto = models.TextField(blank=True)
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    vencia = models.DateField(null=True)
    deshecha_en = models.DateTimeField(null=True)
    deshecha_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')

    class Meta:
        indexes = [models.Index(fields=('cliente', 'origen', 'clave'), name='marca_pago')]
