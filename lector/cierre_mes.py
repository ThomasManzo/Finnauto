# -*- coding: utf-8 -*-
"""
lector/cierre_mes — el cierre del mes adentro de Hallazgos, con "3 decisiones del mes" (tarea 161).

PARA QUÉ
    El cierre se manda en PDF y queda viejo al día siguiente. Acá quedan sus números en el tablero, al lado de
    cómo viene hoy lo mismo, y tres decisiones para tomar. No recalcula el mes: usa los números del cierre que
    ya se controló (el archivo numeros.json con el que se armó el PDF).

LAS TRES DECISIONES
    Salen de reglas fijas y se ordenan por la plata que mueven. Cada una dice el dato, y lo que hay que decidir:
      cobrar        lo vencido subió o es más de un cuarto de lo pendiente: a quién se le reclama primero
      plazo         se cobra bastante después de lo pactado: cuánta plata queda prestada por esos días
      cheques       cheques de terceros con fecha pasada que siguen en cartera: depositarlos o darlos de baja
      proveedores   lo vencido con proveedores: a quién se le paga primero
    Si una regla no se cumple, no aparece. Puede haber menos de tres; no se completa con relleno.
"""

import json

from dashboard.paneles import millones

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
EMPRESAS = ("A", "AA")
VENCIDO_ALTO = 0.25
DIAS_DE_MAS = 10


def leer(ruta):
    """De numeros.json queda solo lo que se muestra: nada de facturas ni comprobantes."""
    with open(ruta, encoding="utf-8") as f:
        n = json.load(f)
    meses = sorted(n["flujos"])[-2:]
    fotos = sorted(n["deudas"])[-2:]
    junta = lambda d, *campos: sum(_campo(d[e], campos) for e in EMPRESAS)
    return {"mes": meses[-1],
            "flujo": {m: {k: junta(n["flujos"][m], k) for k in ("cobrado", "pagado", "sueldos", "bancos", "resultado")} for m in meses},
            "foto": {f: {"cobrar": junta(n["deudas"][f], "cobrar", "total"), "cobrar_vencido": junta(n["deudas"][f], "cobrar", "vencido"),
                         "pagar": junta(n["deudas"][f], "pagar", "total"), "pagar_vencido": junta(n["deudas"][f], "pagar", "vencido"),
                         "cheques": junta(n["deudas"][f], "cheques_pasados"), "cheques_n": junta(n["deudas"][f], "cantidad_cheques_pasados")} for f in fotos}}


def _campo(d, campos):
    for c in campos:
        d = d[c]
    return d


def decisiones(c, hoy, plazo):
    """hoy: {"cobrar": [(cliente, vencido)], "pagar": [(proveedor, vencido)]}. plazo: el de lo cobrado en el mes, o None."""
    antes, cierre = (c["foto"][f] for f in sorted(c["foto"]))
    lista = []
    if cierre["cobrar_vencido"] > antes["cobrar_vencido"] or cierre["cobrar_vencido"] > VENCIDO_ALTO * cierre["cobrar"]:
        top = hoy["cobrar"][:5]
        total = sum(v for _, v in hoy["cobrar"])
        lista.append({"titulo": "A quién se le reclama primero", "importe": cierre["cobrar_vencido"],
                      "dato": "Lo vencido a cobrar pasó de %s a %s en el mes; hoy son %s. Cinco clientes juntan el %d %%: %s." % (
                          millones(antes["cobrar_vencido"]), millones(cierre["cobrar_vencido"]), millones(total),
                          round(100 * sum(v for _, v in top) / total) if total else 0, ", ".join("%s (%s)" % (n, millones(v)) for n, v in top)),
                      "decidir": "Quién llama a cada uno, para qué día, y si se le sigue entregando mientras debe."})
    if plazo and plazo["real"] - plazo["pactado"] >= DIAS_DE_MAS:
        de_mas = plazo["real"] - plazo["pactado"]
        plata = round(de_mas * plazo["monto"] / 30.0, -7)          # es una estimación: va en decenas de millones
        lista.append({"titulo": "Hasta cuántos días de cheque se acepta", "importe": plata,
                      "dato": "En A se pactó cobrar a %d días y la plata entró a los %d. Esos %d días de más son cerca de %s que la empresa les financia a los clientes." % (
                          round(plazo["pactado"]), round(plazo["real"]), round(plazo["real"]) - round(plazo["pactado"]), millones(plata)),
                      "decidir": "Un tope de días para los cheques, y qué vendedor lo puede pasar y con qué permiso."})
    if cierre["cheques"] > 0:
        lista.append({"titulo": "Qué se hace con los cheques vencidos en cartera", "importe": cierre["cheques"],
                      "dato": "%d cheques de terceros con fecha pasada figuran en cartera por %s." % (cierre["cheques_n"], millones(cierre["cheques"])),
                      "decidir": "Si están, se depositan esta semana. Si ya se usaron, se dan de baja en Tango."})
    if cierre["pagar_vencido"] > 0:
        top = hoy["pagar"][:3]
        lista.append({"titulo": "A qué proveedor se le paga primero", "importe": cierre["pagar_vencido"],
                      "dato": "Lo vencido con proveedores pasó de %s a %s. Hoy los más grandes son %s." % (
                          millones(antes["pagar_vencido"]), millones(cierre["pagar_vencido"]), ", ".join("%s (%s)" % (n, millones(v)) for n, v in top)),
                      "decidir": "Cuáles no pueden esperar porque frenan la producción, y qué fecha se les promete a los demás."})
    return sorted(lista, key=lambda d: -d["importe"])[:3]


def armar(c, hoy, plazo):
    """Lo que dibuja Hallazgos. `hoy` trae además los totales de hoy para poner al lado."""
    anterior, mes = sorted(c["flujo"])
    antes, cierre = (c["foto"][f] for f in sorted(c["foto"]))
    nombre = lambda m: MESES[int(m[5:]) - 1]
    f, g = c["flujo"][mes], c["flujo"][anterior]
    filas = [["Cobrado a clientes", g["cobrado"], f["cobrado"], None], ["Pagado a proveedores", g["pagado"], f["pagado"], None],
             ["Sueldos", g["sueldos"], f["sueldos"], None], ["Quedó, antes de bancos e impuestos", g["resultado"], f["resultado"], None],
             ["Vencido a cobrar, al cierre", antes["cobrar_vencido"], cierre["cobrar_vencido"], hoy["cobrar_vencido"]],
             ["Vencido con proveedores, al cierre", antes["pagar_vencido"], cierre["pagar_vencido"], hoy["pagar_vencido"]]]
    return {"mes": nombre(mes), "anterior": nombre(anterior), "hoy": hoy["fecha"], "filas": filas,
            "decisiones": [{k: (millones(v) if k == "importe" else v) for k, v in d.items()} for d in decisiones(c, hoy, plazo)]}
