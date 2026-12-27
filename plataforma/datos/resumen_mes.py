from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

from django.db.models import Count, Sum
from django.utils import timezone

from datos.models import (
    FlexMensual, Moneda, Movimiento, ParametroCliente, PublicidadDiaria, PublicidadMensual, Venta,
)

CERO, CENTAVO = Decimal("0.00"), Decimal("0.01")
COMISION_TN = "comision_tiendanube"


def redondear(importe):
    return importe.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def motivo_estado(estado, canal):
    estado = estado.strip().casefold()
    if "devuelt" in estado:
        return "devueltas"
    if "cancel" in estado or (canal == Venta.Canal.TN and "anulad" in estado):
        return "anuladas"
    if canal == Venta.Canal.TN and estado not in {"pagada", "paga", "paid"}:
        return "sin_pago"
    return None


def motivos_productos(venta):
    """Por qué se excluye cada producto de un paquete de Mercado Libre. Sin estado propio vale el de la venta."""
    return [motivo_estado(i.estado, venta.canal) if i.estado else None for i in venta.items.all()]


def motivo_exclusion(venta):
    motivo = motivo_estado(venta.estado, venta.canal)
    if motivo:
        return motivo
    # Un paquete queda afuera cuando no queda ningún producto en pie.
    motivos = motivos_productos(venta)
    return motivos[0] if motivos and all(motivos) else None


def repartir(total, pesos):
    """En proporción y al centavo. Lo que sobra del redondeo va de a un centavo a los que más perdieron, nunca a uno que vale cero."""
    if not sum(pesos):
        return [total] + [CERO] * (len(pesos) - 1)
    exactas = [total * p / sum(pesos) for p in pesos]
    partes = [e.quantize(CENTAVO, ROUND_DOWN) for e in exactas]
    orden = sorted((n for n, p in enumerate(pesos) if p), key=lambda n: (partes[n] - exactas[n], n))
    sobra = total - sum(partes, CERO)
    for n in orden:
        toma = min(CENTAVO, sobra)
        partes[n] += toma
        sobra -= toma
    partes[orden[0]] += sobra
    return partes


def bruto_caido(venta):
    """De un paquete válido, la parte de los productos cancelados o devueltos: {motivo: importe}.

    El precio del paquete se reparte por precio × unidades, como en el tablero."""
    # Siempre en el mismo orden: si no, el centavo podría caer en uno acá y en otro en «Ventas».
    productos = sorted(zip(venta.items.all(), motivos_productos(venta)), key=lambda x: (x[0].posicion, x[0].pk))
    pesos, motivos = [i.precio_unitario * i.unidades for i, _ in productos], [motivo for _, motivo in productos]
    caido = defaultdict(lambda: CERO)
    if any(motivos) and sum(pesos):
        # Todas las partes suman el paquete: redondeando cada una por su lado, lo caído podía pasarse un centavo del total.
        for parte, motivo in zip(repartir(venta.bruto, pesos), motivos):
            if motivo:
                caido[motivo] += parte
    return caido


def bruto_venta(venta):
    if venta.canal == Venta.Canal.TN and venta.items.all():
        return sum((item.precio_unitario * item.unidades for item in venta.items.all()), CERO)
    return venta.bruto


def bruto_valido(venta):
    """Lo que esta venta suma en «Ventas»: nada si se cayó, y solo los productos en pie si es un paquete."""
    return CERO if motivo_exclusion(venta) else bruto_venta(venta) - sum(bruto_caido(venta).values(), CERO)


def estimar_tiendanube(venta, comision):
    # En el tablero el total se reparte por precio × cantidad, y se redondea la comisión de cada producto.
    pesos = [item.precio_unitario * item.unidades for item in venta.items.all()]
    if not pesos:
        return venta.total - redondear(venta.total * comision)
    peso_total = sum(pesos)
    partes = [redondear(venta.total * (peso / peso_total if peso_total else Decimal(1) / len(pesos)))
              for peso in pesos[:-1]]
    partes.append(venta.total - sum(partes, CERO))
    return venta.total - sum((redondear(parte * comision) for parte in partes), CERO)


def resumen_ventas(agregar, cliente, inicio, fin, mes, solo=None):
    moneda_ventas = defaultdict(lambda: defaultdict(list))
    ventas = Venta.objects.filter(cliente=cliente, fecha__gte=inicio, fecha__lt=fin).prefetch_related("items")
    if solo is not None:
        ventas = ventas.filter(canal__in=solo)
    for venta in ventas:
        moneda_ventas[venta.moneda][venta.canal].append(venta)
    moneda_ventas.setdefault(Moneda.ARS, defaultdict(list))
    comision = ParametroCliente.objects.filter(
        cliente=cliente, nombre=COMISION_TN,
    ).values_list("valor", flat=True).first()

    for moneda, canales in sorted(moneda_ventas.items()):
        bruta = CERO
        sin_anuladas = CERO
        netos = []
        for canal in Venta.Canal.values:
            grupo = canales[canal]
            excluidas = defaultdict(list)
            validas = []
            for venta in grupo:
                motivo = motivo_exclusion(venta)
                if motivo:
                    excluidas[motivo].append(venta)
                else:
                    validas.append(venta)
            dato = dict(moneda=moneda, canal=canal)
            agregar("ventas_cantidad", len(validas), "Ventas válidas del canal en el mes.", **dato)
            agregar("ventas_total", sum((v.total for v in validas), CERO),
                    "Suma de los totales de las ventas válidas del canal.", **dato)
            caidos = defaultdict(lambda: CERO)
            for venta in validas:
                for motivo, importe in bruto_caido(venta).items():
                    caidos[motivo] += importe
            for motivo in ("anuladas", "devueltas", "sin_pago"):
                filas = excluidas[motivo]
                if motivo == "sin_pago" and canal != Venta.Canal.TN:
                    continue
                agregar("ventas_excluidas_cantidad", len(filas), "Cantidad de ventas excluidas por su estado.",
                        estado=motivo, **dato)
                agregar("ventas_excluidas_importe", sum((v.total for v in filas), CERO),
                        "Suma del total original de las ventas excluidas por su estado.", estado=motivo, **dato)
                agregar("ventas_excluidas_bruto", sum((bruto_venta(v) for v in filas), CERO) + caidos[motivo],
                        "Precio de los productos excluidos por su estado, también los de un paquete que sigue en pie.", estado=motivo, **dato)
            grupo_bruto = validas if canal == Venta.Canal.TN else grupo
            bruto = sum((bruto_venta(v) for v in grupo_bruto), CERO)
            agregar("ventas_brutas_canal", bruto if grupo or canal != Venta.Canal.MOSTRADOR else None,
                    "Precio de los productos, con todos los estados de ML y solo pagadas de Tiendanube.", **dato)
            bruta += bruto
            sin_anuladas += sum((bruto_valido(v) for v in validas), CERO)
            if canal == Venta.Canal.ML:
                neto = resumen_ml(agregar, cliente, moneda, grupo)
            elif canal == Venta.Canal.TN:
                neto = resumen_tn(agregar, moneda, validas, comision)
            else:
                neto = sum((v.neto_cobrado if v.neto_cobrado is not None else v.total for v in grupo), CERO) if grupo else None
                agregar("mostrador_neto", neto, "Neto de los comprobantes de mostrador cargados.", moneda=moneda)
            if neto is not None:
                netos.append(neto)

        cobertura = {"mostrador_con_datos": bool(canales[Venta.Canal.MOSTRADOR])}
        agregar("venta_bruta", bruta, "Ingresos de productos de ML, Tiendanube pagadas y mostrador cargado.",
                moneda=moneda, **cobertura)
        agregar("venta_sin_canceladas_ni_devueltas", sin_anuladas,
                "Ingresos de productos de las ventas válidas de los tres canales.", moneda=moneda, **cobertura)
        agregar("neto_cobrado_total", sum(netos, CERO) if netos else None,
                "Neto del tablero de ML, neto disponible de Tiendanube y neto de mostrador.",
                moneda=moneda, **cobertura)
        agregar("flex", calcular_flex(cliente, mes, moneda, canales[Venta.Canal.ML]),
                "Costo de Flex de la planilla aplicado a los envíos válidos del mes.", moneda=moneda)


def resumen_ml(agregar, cliente, moneda, grupo):
    neto = sum((v.total for v in grupo), CERO)
    agregar("ml_cantidad_todos_los_estados", len(grupo), "Cabeceras de ML de todos los estados.", moneda=moneda)
    agregar("ml_neto_tablero", neto, "Total de ML de todos los estados, con cargos, envíos y reembolsos.",
            moneda=moneda)
    agregar("ml_cargos", sum((v.cargos for v in grupo), CERO), "Cargos de venta e impuestos de ML.",
            moneda=moneda)
    agregar("ml_otros_cargos", sum((v.otros_cargos for v in grupo), CERO), "Otros cargos de ML.", moneda=moneda)
    ids = {pago for venta in grupo for pago in venta.ids_pago_mp}
    liquidaciones = Movimiento.objects.filter(
        cliente=cliente, fuente="mp_movimientos.csv", moneda=moneda, id_externo__in=ids,
    ).aggregate(neto=Sum("monto"), pagos=Count("id_externo", distinct=True))
    agregar("ml_neto_liquidaciones_referencia", liquidaciones["neto"],
            "Liquidaciones por ID de pago de ventas de ML, aunque se registren en otro mes.",
            moneda=moneda, pagos_con_liquidacion=liquidaciones["pagos"], pagos=len(ids))
    return neto


def resumen_tn(agregar, moneda, validas, comision):
    cobros = [v.neto_cobrado for v in validas if v.neto_cobrado is not None]
    faltantes = [v for v in validas if v.neto_cobrado is None]
    estimados = [estimar_tiendanube(v, comision) for v in faltantes] if comision is not None else []
    neto = sum(cobros + estimados, CERO) if cobros or estimados else None
    agregar("tiendanube_neto", neto,
            "Neto informado o estimado con la comisión del cliente cuando falta el valor.",
            moneda=moneda, ordenes_informadas=len(cobros), ordenes_estimadas=len(estimados),
            ordenes_sin_neto=len(faltantes) - len(estimados), comision=comision)
    return neto


def calcular_flex(cliente, mes, moneda, ventas):
    if moneda != Moneda.ARS:
        return None
    costo = FlexMensual.objects.filter(cliente=cliente, periodo=mes).aggregate(total=Sum("importe"))["total"]
    if costo is None:
        return None
    tiene_envios = any(v.forma_entrega.casefold() == "flex" and not motivo_exclusion(v) for v in ventas)
    return -costo if tiene_envios else CERO


def resumen_publicidad(agregar, cliente, inicio, fin):
    # Hoy todavía puede estar incompleto. Para los meses cerrados se pide todo el mes.
    hoy = timezone.localdate(timezone=timezone.get_default_timezone())
    corte = min(fin, hoy)
    api = PublicidadDiaria.objects.filter(cliente=cliente, fecha__gte=inicio, fecha__lt=corte)
    por_moneda = defaultdict(lambda: CERO)
    dias_con_api = set()
    for fila in api.values("fecha", "moneda").annotate(total=Sum("costo")):
        dias_con_api.add(fila["fecha"])
        por_moneda[fila["moneda"]] += fila["total"]
    dias_esperados = (inicio + timedelta(days=d) for d in range((corte - inicio).days))
    dias_faltantes = [dia.isoformat() for dia in dias_esperados if dia not in dias_con_api]
    usar_api = bool(dias_con_api) and not dias_faltantes
    cobertura = {"dias_faltantes_api": dias_faltantes} if dias_faltantes else {}

    planilla = defaultdict(lambda: CERO)
    for plataforma, importe in PublicidadMensual.objects.filter(cliente=cliente, periodo=inicio).values_list(
        "plataforma", "importe",
    ):
        planilla[plataforma.casefold()] += importe
    for plataforma, importe in sorted(planilla.items()):
        agregar("publicidad_planilla_plataforma", importe, "Importe mensual de la planilla por plataforma.",
                moneda=Moneda.ARS, plataforma=plataforma)
    otras_plataformas = [importe for plataforma, importe in planilla.items() if plataforma != "mercado libre"]
    for moneda in sorted({Moneda.ARS, *por_moneda}):
        costo_api = por_moneda.get(moneda)
        costo_planilla = planilla.get("mercado libre") if moneda == Moneda.ARS else None
        diferencia = costo_api - costo_planilla if costo_api is not None and costo_planilla is not None else None
        agregar("publicidad_api", costo_api, "Suma diaria del costo de Mercado Ads.", moneda=moneda)
        agregar("publicidad_planilla_ml", costo_planilla, "Suma mensual de Mercado Libre en la planilla.", moneda=moneda)
        agregar("publicidad_diferencia_api_menos_planilla_ml", diferencia,
                "Diferencia entre la API de Mercado Ads y la planilla de Mercado Libre.", moneda=moneda)

        costo_ml = costo_api if usar_api else costo_planilla
        fuente = None if costo_ml is None else ("api" if usar_api else "planilla")
        agregar("publicidad_ml_elegida", costo_ml,
                "Mercado Libre usa la API si cubre el período y la planilla si falta cobertura.",
                moneda=moneda, fuente=fuente, **cobertura)
        # La planilla está en pesos. Las otras monedas se muestran por separado.
        costos = otras_plataformas.copy() if moneda == Moneda.ARS else []
        if costo_ml is not None:
            costos.append(costo_ml)
        # Si Mercado Libre no tiene dato, el total queda marcado como incompleto para que no pase por completo.
        incompleto = {"incompleto": "falta Mercado Libre"} if costo_ml is None and costos else {}
        agregar("publicidad_mes", sum(costos, CERO) if costos else None,
                "Suma de Mercado Libre según la fuente elegida y las demás plataformas cargadas en la planilla.",
                moneda=moneda, **incompleto)
    agregar("publicidad_planilla_total", sum(planilla.values(), CERO) if planilla else None,
            "Suma de Mercado Libre y otras plataformas en la planilla mensual.", moneda=Moneda.ARS)
