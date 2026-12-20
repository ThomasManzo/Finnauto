import json
import re
from datetime import date, datetime, time

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from datos.models import Cliente, Cotizacion, Moneda
from datos.resumen_caja import resumen_caja
from datos.resumen_mes import resumen_publicidad, resumen_ventas


def texto(valor):
    if isinstance(valor, list):
        return ", ".join(map(str, valor))
    return "sin dato" if valor is None else str(valor)


class Command(BaseCommand):
    help = "Muestra los totales de un mes para cotejarlos con el tablero."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--mes", required=True)
        parser.add_argument("--formato", choices=("texto", "json"), default="texto")

    def handle(self, *, cliente, mes, formato, **opciones):
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", mes):
                raise ValueError
            primero = date.fromisoformat(f"{mes}-01")
            siguiente = date(primero.year + (primero.month == 12), primero.month % 12 + 1, 1)
        except ValueError:
            raise CommandError("Indicá un mes válido con el formato AAAA-MM.") from None
        cliente = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if cliente is None:
            raise CommandError("El cliente no existe o está inactivo.")
        zona = timezone.get_default_timezone()
        inicio = timezone.make_aware(datetime.combine(primero, time.min), zona)
        fin = timezone.make_aware(datetime.combine(siguiente, time.min), zona)
        indicadores = []

        def agregar(nombre, valor, criterio, **detalle):
            indicadores.append(dict(nombre=nombre, valor=valor, criterio=criterio, **detalle))

        resumen_ventas(agregar, cliente, inicio, fin, primero)
        resumen_publicidad(agregar, cliente, primero, siguiente)
        resumen_caja(agregar, cliente, primero, siguiente)
        dolar = Cotizacion.objects.filter(cliente=cliente,
            tipo=Cotizacion.Tipo.OFICIAL, moneda_base=Moneda.USD, moneda=Moneda.ARS,
            fecha__gte=primero, fecha__lt=siguiente,
        ).order_by("-fecha", "origen", "pk").first()
        agregar("dolar_oficial_comprador", dolar.compra if dolar else None,
                "Compra del último oficial del mes, priorizando dolar.csv.",
                fecha=dolar.fecha if dolar else None, unidad="ARS por USD")

        if formato == "json":
            self.stdout.write(json.dumps(dict(mes=mes, indicadores=indicadores),
                                         cls=DjangoJSONEncoder, ensure_ascii=False, indent=2))
        else:
            self.stdout.write(f"Resumen de {mes}")
            for indicador in indicadores:
                nombre, valor, criterio = (indicador[campo] for campo in ("nombre", "valor", "criterio"))
                detalles = " | ".join(f"{campo} {texto(dato)}" for campo, dato in indicador.items()
                                      if campo not in ("nombre", "valor", "criterio"))
                self.stdout.write(f"{nombre} | {texto(valor)} | {detalles + ' | ' if detalles else ''}{criterio}")
