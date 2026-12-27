import json

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder

from datos.models import Cliente
from datos.resumen import indicadores_mes, limites_mes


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
        limites_mes(mes)
        cliente = Cliente.objects.filter(codigo=cliente, activo=True).first()
        if cliente is None:
            raise CommandError("El cliente no existe o está inactivo.")
        indicadores = indicadores_mes(cliente, mes)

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
