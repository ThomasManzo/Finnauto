from decimal import InvalidOperation

from django.core.management.base import BaseCommand, CommandError

from datos.adaptadores.csv_ecommerce import monto
from datos.models import Cliente, ParametroCliente
from datos.resumen_mes import COMISION_TN


class Command(BaseCommand):
    help = "Consulta o carga un parámetro del cliente."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--nombre", required=True, choices=[COMISION_TN])
        parser.add_argument("--valor")

    def handle(self, *, cliente, nombre, valor, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError("El cliente no existe o está inactivo.")
        if valor is None:
            dato = ParametroCliente.objects.filter(cliente=destino, nombre=nombre).first()
        else:
            try:
                numero = monto(valor, 8)
                if not 0 <= numero <= 1:
                    raise ValueError
            except (InvalidOperation, ValueError):
                raise CommandError("Ingresá la comisión como una fracción entre 0 y 1, con hasta 8 decimales.") from None
            dato, _ = ParametroCliente.objects.update_or_create(
                cliente=destino, nombre=nombre, defaults={"valor": numero},
            )
        self.stdout.write(f"{nombre} = {dato.valor if dato is not None else 'sin dato'}")
