from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import F, Sum
from django.utils import timezone

from datos.models import Cuenta, Liberacion, Movimiento, SaldoDiario
from datos.resumen_mes import CERO

DIAS_PASE = 3


def totales(montos):
    entradas, salidas = CERO, CERO
    for monto in montos:
        if monto > 0:
            entradas += monto
        else:
            salidas += monto
    return entradas, salidas, entradas + salidas


def agregar_totales(agregar, prefijo, montos, criterio, **detalle):
    for nombre, importe in zip(("entradas", "salidas", "neto"), totales(montos)):
        agregar(f"{prefijo}_{nombre}", importe, criterio, **detalle)


def sin_reservas(liberaciones):
    """Los importes de Mercado Pago, con lo que aparta y devuelve ya compensado: apartar plata para un retiro y soltarla no es que entró ni que salió. El neto es el mismo."""
    importes, reservas = [], defaultdict(lambda: CERO)
    for lib in liberaciones:
        if lib.descripcion.startswith("reserve_"):
            reservas[lib.cuenta_id, lib.descripcion] += lib.credito - lib.debito
        else:
            importes.append(lib.credito - lib.debito)
    return importes + [r for r in reservas.values() if r]


def pases_propios(galicia, mercado_pago):
    creditos = defaultdict(list)
    for mov in galicia:
        if mov.monto > 0:
            creditos[mov.moneda, mov.monto, mov.fecha].append(mov)
    candidatos_mp, candidatos_galicia = defaultdict(list), defaultdict(list)
    for lib in mercado_pago:
        if lib.descripcion != "payout" or lib.debito <= lib.credito:
            continue
        for dias in range(-DIAS_PASE, DIAS_PASE + 1):
            for credito in creditos.get((lib.moneda, lib.debito - lib.credito, lib.fecha + timedelta(days=dias)), ()):
                candidatos_mp[lib].append(credito)
                candidatos_galicia[credito].append(lib)
    # Si cualquiera de las dos puntas tiene más de una opción, el orden no decide el pase.
    return {lib: opciones[0] for lib, opciones in candidatos_mp.items()
            if len(opciones) == 1 and len(candidatos_galicia[opciones[0]]) == 1}


def saldos_galicia(agregar, cuenta, movimientos, inicio, fin, detalle):
    informado = SaldoDiario.objects.filter(
        cliente=cuenta.cliente, cuenta=cuenta, moneda=cuenta.moneda,
        fuente="galicia_saldo.csv", fecha__gte=inicio, fecha__lt=fin,
    ).order_by("-fecha").first()
    ultimo = movimientos[-1] if movimientos else None
    agregar("galicia_saldo_csv", informado.saldo if informado else None,
            "Último saldo del CSV de saldos dentro del mes.", fecha=informado.fecha if informado else None, **detalle)
    # Si el CSV de saldos llega a un día sin movimientos, la comparación queda sin dato.
    mismo_dia = [mov for mov in movimientos if informado and mov.fecha == informado.fecha]
    comparable = mismo_dia[-1] if mismo_dia else None
    diferencia = comparable.saldo - informado.saldo if (
        comparable and comparable.saldo is not None and informado.saldo is not None
    ) else None
    agregar("galicia_saldo_extracto", ultimo.saldo if ultimo else None,
            "Saldo del último movimiento del extracto dentro del mes.", fecha=ultimo.fecha if ultimo else None, **detalle)
    agregar("galicia_saldo_diferencia_extracto_menos_csv", diferencia,
            "Diferencia entre el último movimiento del día del CSV y el saldo informado.",
            fecha=informado.fecha if informado else None, **detalle)


def saldos_mp(agregar, cuenta, movimientos, inicio, fin, detalle):
    saldos = SaldoDiario.objects.filter(
        cliente=cuenta.cliente, cuenta=cuenta, moneda=cuenta.moneda, fuente="mp_saldo.csv",
    )
    anterior = saldos.filter(fecha=inicio - timedelta(days=1)).first()
    cierre = saldos.filter(fecha__gte=inicio, fecha__lt=fin).order_by("-fecha").first()
    inicial = anterior.disponible if anterior else None
    disponible = cierre.disponible if cierre else None
    fecha_cierre = cierre.fecha if cierre else None
    agregar("mp_disponible_inicial", inicial, "Disponible informado el día anterior al comienzo del mes.",
            fecha=inicio - timedelta(days=1), **detalle)
    agregar("mp_disponible_cierre", disponible, "Último disponible informado dentro del mes.",
            fecha=fecha_cierre, **detalle)
    agregar("mp_saldo_csv", cierre.saldo if cierre else None, "Saldo total informado por el CSV de Mercado Pago.",
            fecha=fecha_cierre, **detalle)
    agregar("mp_a_liberar_csv_referencia", cierre.a_liberar if cierre else None,
            "A liberar informado por el CSV de saldos cuando la fuente lo trae.", fecha=fecha_cierre, **detalle)
    neto = sum((lib.credito - lib.debito for lib in movimientos), CERO)
    calculado = inicial + neto if inicial is not None else None
    diferencia = calculado - disponible if (
        calculado is not None and disponible is not None and fecha_cierre == fin - timedelta(days=1)
    ) else None
    agregar("mp_disponible_calculado", calculado, "Disponible inicial más el neto de liberaciones del mes.", **detalle)
    agregar("mp_control_diferencia_calculado_menos_informado", diferencia,
            "Disponible calculado menos el informado para el último día calendario del mes.",
            estado="sin dato comparable" if diferencia is None else "cierra" if diferencia == 0 else "no cierra",
            **detalle)

    liquidados = Movimiento.objects.filter(
        cliente=cuenta.cliente, cuenta=cuenta, moneda=cuenta.moneda, fuente="mp_movimientos.csv",
        fecha_acreditacion__lt=fin,
    )
    desde = fecha_cierre + timedelta(days=1) if fecha_cierre else fin
    desde_local = timezone.make_aware(datetime.combine(desde, time.min), timezone.get_default_timezone())
    pendientes = liquidados.filter(liberado_en__gte=desde_local).aggregate(total=Sum("monto"))["total"]
    if pendientes is None and liquidados.exists():
        pendientes = CERO
    agregar("mp_a_liberar", pendientes,
            "Neto liquidado hasta fin de mes con liberación desde el día posterior al saldo disponible.",
            desde=desde, **detalle)


def resumen_caja(agregar, cliente, inicio, fin):
    galicia = list(Movimiento.objects.filter(
        cliente=cliente, cuenta__entidad="Galicia", fuente="galicia_movimientos.csv",
    ).select_related("cuenta").order_by("fecha", F("orden_origen").asc(nulls_first=True), "pk"))
    mercado_pago = list(Liberacion.objects.filter(
        cliente=cliente, cuenta__entidad="Mercado Pago", fuente="mp_liberaciones.csv",
    ).select_related("cuenta").order_by("instante", "pk"))
    pares = pases_propios(galicia, mercado_pago)
    creditos_pases = set(pares.values())
    consolidada = defaultdict(list)
    neto_pases = defaultdict(lambda: CERO)

    for lib, credito in pares.items():
        mp_en_mes = inicio <= lib.fecha < fin
        galicia_en_mes = inicio <= credito.fecha < fin
        if mp_en_mes or galicia_en_mes:
            importe = credito.monto
            neto_pases[credito.moneda] += importe * (int(galicia_en_mes) - int(mp_en_mes))
            agregar("pase_mp_galicia", importe, "Retiro y crédito únicos por el mismo importe dentro de tres días.",
                    moneda=credito.moneda, cuenta_mp=lib.cuenta.identificador,
                    cuenta_galicia=credito.cuenta.identificador,
                    fecha_mp=lib.fecha, fecha_galicia=credito.fecha)
    por_cuenta_galicia, por_cuenta_mp, sin_pases = defaultdict(list), defaultdict(list), defaultdict(list)
    for mov in galicia:
        if inicio <= mov.fecha < fin:
            por_cuenta_galicia[mov.cuenta_id].append(mov)
            if mov not in creditos_pases:
                consolidada[mov.moneda].append(mov.monto)
    for lib in mercado_pago:
        if inicio <= lib.fecha < fin:
            por_cuenta_mp[lib.cuenta_id].append(lib)
            if lib not in pares:
                sin_pases[lib.moneda].append(lib)
    for moneda, liberaciones in sin_pases.items():
        consolidada[moneda] += sin_reservas(liberaciones)

    for cuenta in Cuenta.objects.filter(cliente=cliente, entidad__in=("Galicia", "Mercado Pago")).order_by(
        "entidad", "identificador",
    ):
        detalle = dict(moneda=cuenta.moneda, cuenta=cuenta.identificador)
        consolidada.setdefault(cuenta.moneda, [])
        if cuenta.entidad == "Galicia":
            movimientos = por_cuenta_galicia[cuenta.pk]
            agregar_totales(agregar, "galicia", (mov.monto for mov in movimientos),
                            "Movimientos del extracto de Galicia en el mes, incluidos pases.", **detalle)
            saldos_galicia(agregar, cuenta, movimientos, inicio, fin, detalle)
        else:
            movimientos = por_cuenta_mp[cuenta.pk]
            agregar_totales(agregar, "mp", sin_reservas(movimientos),
                            "Crédito menos débito por fecha de liberación en Buenos Aires, incluidos retiros. Lo que aparta y devuelve va compensado.", **detalle)
            saldos_mp(agregar, cuenta, movimientos, inicio, fin, detalle)
    for moneda, montos in sorted(consolidada.items()):
        agregar_totales(agregar, "caja_consolidada", montos,
                        "Galicia más liberaciones de Mercado Pago con los pases separados.", moneda=moneda)
        agregar("pases_neto_mes", neto_pases[moneda],
                "Suma con signo de las puntas de los pases que caen en el mes.", moneda=moneda)
