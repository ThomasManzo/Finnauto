from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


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
        permissions = [("ver_todos_los_clientes", "Puede ver los datos de todos los clientes")]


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

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("cliente", "id"), name="corrida_cliente_id"),
            models.UniqueConstraint(
                fields=("cliente", "fuente"), condition=models.Q(es_control=True),
                name="corrida_ultimo_control",
            ),
        ]


class DatoCuenta(DatoCliente):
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


class Venta(DatoCliente):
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
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="items")
    posicion = models.PositiveIntegerField()
    sku = models.TextField(blank=True)
    titulo = models.TextField(blank=True)
    unidades = models.PositiveIntegerField()
    precio_unitario = dinero()
    moneda = models.CharField(max_length=3, choices=Moneda.choices)
    vinculos_cliente = ("venta",)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("cliente", "venta", "posicion"), name="venta_item_posicion",
        )]


class PublicidadDiaria(DatoCliente):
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


class FlexMensual(DatoCliente):
    clave = models.CharField(max_length=64)
    periodo = models.DateField()
    proveedor = models.TextField()
    envios = models.PositiveIntegerField(null=True, blank=True)
    importe = dinero()
    fecha_factura = models.DateField(null=True, blank=True)
    notas = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "clave"), name="flex_cliente_clave")]


class PublicidadMensual(DatoCliente):
    clave = models.CharField(max_length=64)
    periodo = models.DateField()
    plataforma = models.TextField()
    importe = dinero()
    fuente = models.TextField(blank=True)
    notas = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cliente", "clave"), name="publicidad_mes_cliente_clave")]


class Cotizacion(models.Model):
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
            fields=("origen", "fecha", "tipo", "moneda_base", "moneda"), name="cotizacion_clave",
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
