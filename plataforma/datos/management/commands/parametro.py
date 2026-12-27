from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from datos.adaptadores.csv_ecommerce import monto
from datos.cuentas import CORTE, leer_corte
from datos.models import Cliente, ParametroCliente
from datos.resumen_mes import COMISION_TN
from datos.stock import FACTOR, PLAZO, PLAZO_MAXIMO

# Entre qué valores tiene sentido cada dato, y cómo se explica si está mal.
LIMITES = {
    COMISION_TN: (0, 1, "Ingresá la comisión como una fracción entre 0 y 1, con hasta 8 decimales."),
    PLAZO: (1, PLAZO_MAXIMO, f"Ingresá los días que tarda en reponer: un número entero entre 1 y {PLAZO_MAXIMO}."),
    FACTOR: (1, 5, "Ingresá por cuánto se multiplica el FOB para estimar el costo: un número entre 1 y 5."),
}


def leer_fecha(texto):
    """Un día como AAAA-MM-DD, guardado como número. Una fecha futura escondería deuda que todavía no venció."""
    try:
        dia = date.fromisoformat(texto)
        if dia.isoformat() != texto or not date(2000, 1, 1) <= dia <= timezone.localdate():
            raise ValueError
    except ValueError:
        raise CommandError("Ingresá desde qué vencimiento cuenta una deuda: un día como 2026-01-31, entre 2000 y hoy.") from None
    return Decimal(dia.strftime('%Y%m%d'))


def mostrar(nombre, valor):
    return (leer_corte(valor) or f'{valor}, que no es una fecha posible: no se usa') if nombre == CORTE else valor


class Command(BaseCommand):
    help = "Consulta o carga un parámetro del cliente."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--nombre", required=True, choices=[*LIMITES, CORTE])
        parser.add_argument("--valor")

    def handle(self, *, cliente, nombre, valor, **opciones):
        destino = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if destino is None:
            raise CommandError("El cliente no existe o está inactivo.")
        if valor is None:
            dato = ParametroCliente.objects.filter(cliente=destino, nombre=nombre).first()
        else:
            numero = leer_fecha(valor) if nombre == CORTE else self.leer_numero(nombre, valor)
            dato, _ = ParametroCliente.objects.update_or_create(
                cliente=destino, nombre=nombre, defaults={"valor": numero},
            )
        self.stdout.write(f"{nombre} = {mostrar(nombre, dato.valor) if dato is not None else 'sin dato'}")

    def leer_numero(self, nombre, valor):
        minimo, maximo, explicacion = LIMITES[nombre]
        try:
            numero = monto(valor, 8)
            if not minimo <= numero <= maximo or (nombre == PLAZO and numero != int(numero)):
                raise ValueError
        except (InvalidOperation, ValueError):
            raise CommandError(explicacion) from None
        return numero
