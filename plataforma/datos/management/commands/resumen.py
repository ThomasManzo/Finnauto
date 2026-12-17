import re
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from datos.models import Cliente, Cotizacion, Cuenta, Moneda, Movimiento, PublicidadDiaria, SaldoDiario, Venta

CERO = Decimal("0.00")


def saldo_texto(valor):
    return "sin dato" if valor is None else f"{valor:.2f}"


def resumen_ventas(escribir, cliente, inicio, fin):
    ventas = Venta.objects.filter(cliente=cliente, fecha__gte=inicio, fecha__lt=fin)
    for canal in (Venta.Canal.ML, Venta.Canal.TN):
        por_moneda = defaultdict(list)
        for venta in ventas.filter(canal=canal):
            por_moneda[venta.moneda].append(venta)
        if not por_moneda:
            escribir(f"{canal.label} | sin ventas")
        for moneda, grupo in sorted(por_moneda.items()):
            total = sum((venta.total for venta in grupo), CERO)
            if canal == Venta.Canal.ML:
                cargos = sum((venta.cargos for venta in grupo), CERO)
                otros = sum((venta.otros_cargos for venta in grupo), CERO)
                ids = {pago for venta in grupo for pago in venta.ids_pago_mp}
                liquidaciones = Movimiento.objects.filter(
                    cliente=cliente, fuente="mp_movimientos.csv", moneda=moneda, id_externo__in=ids,
                )
                por_pago = defaultdict(lambda: CERO)
                for pago, monto in liquidaciones.values_list("id_externo", "monto"):
                    por_pago[pago] += monto
                neto = sum(por_pago.values(), CERO) if por_pago else None
                cobertura = f"{len(por_pago)}/{len(ids)} pagos con liquidación"
                detalle = f"cargos {cargos:.2f} | otros cargos {otros:.2f}"
            else:
                cobros = [venta.neto_cobrado for venta in grupo if venta.neto_cobrado is not None]
                neto = sum(cobros, CERO) if cobros else None
                cobertura = f"{len(cobros)}/{len(grupo)} órdenes con neto"
                detalle = ""
            escribir(
                f"{canal.label} {moneda} | cantidad {len(grupo)} | total {total:.2f} | "
                f"neto {saldo_texto(neto)} ({cobertura})"
            )
            if detalle:
                escribir(f"Mercado Libre {moneda} | {detalle}")


def resumen_publicidad(escribir, cliente, inicio, fin):
    totales = defaultdict(lambda: CERO)
    filas = PublicidadDiaria.objects.filter(cliente=cliente, fecha__gte=inicio, fecha__lt=fin)
    for moneda, costo in filas.values_list("moneda", "costo"):
        totales[moneda] += costo
    for moneda, costo in sorted(totales.items()):
        escribir(f"Publicidad {moneda} | costo {costo:.2f}")
    if not totales:
        escribir("Publicidad | sin datos")


def resumen_cuentas(escribir, cliente, inicio, fin):
    for entidad in ("Galicia", "Mercado Pago"):
        cuentas = Cuenta.objects.filter(cliente=cliente, entidad=entidad).order_by("identificador")
        if not cuentas:
            escribir(f"{entidad} | sin cuenta")
        for cuenta in cuentas:
            movimientos = Movimiento.objects.filter(cliente=cliente, cuenta=cuenta, fecha__gte=inicio, fecha__lt=fin)
            totales = {cuenta.moneda: (CERO, CERO)}
            for moneda, monto in movimientos.values_list("moneda", "monto"):
                entradas, salidas = totales.get(moneda, (CERO, CERO))
                if monto >= 0:
                    entradas += monto
                else:
                    salidas += monto
                totales[moneda] = entradas, salidas
            etiqueta = f"{entidad} ({cuenta.identificador})"
            for moneda, (entradas, salidas) in sorted(totales.items()):
                escribir(
                    f"{etiqueta} {moneda} | entradas {entradas:.2f} | salidas {salidas:.2f} | "
                    f"neto {entradas + salidas:.2f}"
                )
            cierre = SaldoDiario.objects.filter(
                cliente=cliente, cuenta=cuenta, moneda=cuenta.moneda, fecha__gte=inicio, fecha__lt=fin,
            ).order_by("-fecha", "fuente").first()
            if cierre is None:
                escribir(f"{etiqueta} {cuenta.moneda} | cierre sin dato")
                continue
            detalle = ""
            if cuenta.clase == Cuenta.Clase.BILLETERA:
                detalle = f" | disponible {saldo_texto(cierre.disponible)} | a liberar {saldo_texto(cierre.a_liberar)}"
            escribir(
                f"{etiqueta} {cuenta.moneda} | cierre {cierre.fecha} | saldo {saldo_texto(cierre.saldo)}{detalle}"
            )


class Command(BaseCommand):
    help = "Muestra los totales de un mes para cotejarlos con el tablero."

    def add_arguments(self, parser):
        parser.add_argument("--cliente", required=True)
        parser.add_argument("--mes", required=True)

    def handle(self, *, cliente, mes, **opciones):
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
        inicio = timezone.make_aware(datetime.combine(primero, time.min), timezone.get_default_timezone())
        fin = timezone.make_aware(datetime.combine(siguiente, time.min), timezone.get_default_timezone())
        escribir = self.stdout.write
        escribir(f"Resumen de {mes}")
        resumen_ventas(escribir, cliente, inicio, fin)
        resumen_publicidad(escribir, cliente, primero, siguiente)
        resumen_cuentas(escribir, cliente, primero, siguiente)
        dolar = Cotizacion.objects.filter(
            tipo=Cotizacion.Tipo.OFICIAL, moneda_base=Moneda.USD, moneda=Moneda.ARS,
            fecha__gte=primero, fecha__lt=siguiente,
        ).order_by("-fecha", "origen", "pk").first()
        if dolar is None:
            escribir("Dólar oficial comprador | sin dato")
        else:
            escribir(f"Dólar oficial comprador {dolar.fecha} | {dolar.compra:.4f} ARS por USD")
