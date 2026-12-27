# -*- coding: utf-8 -*-
"""
lector/gastos_banco — los gastos de cada banco: ¿ya están en Tango? (tarea 160, lo usa también la 161)

EL ERROR QUE CORRIGE
    El cruce compara movimiento por movimiento, y un gasto del banco (IVA, comisión, impuesto a los débitos)
    nunca tiene su par: la administración los carga JUNTOS, a principio del mes siguiente, en una línea por
    banco ("INT Y COMISIONES") más otra de ingresos brutos ("SIRCREB"). Por eso el mail decía "sin cargar"
    cientos de renglones que ya estaban cargados. Acá se compara el total del mes contra esas líneas.

QUÉ DEVUELVE, por banco y mes
    cargado          coincide (diferencia de hasta 1 % o $ 5.000)
    falta            pasó el día 10 del mes siguiente y en Tango hay menos que en el banco
    de mas           en Tango hay más que en el banco
    pendiente        el mes no terminó o recién termina: se cargan juntos, todavía no falta nada
    sin carga        en Tango no hay ninguna línea, aunque en el banco los gastos se compensen y den cero
    sin extracto     el extracto no llega a fin de mes: no se puede comparar
"""

import calendar
import datetime
import re
from collections import defaultdict

from lector.cruce import _norm

GASTO = "En el banco, falta en Tango (gasto/impuesto bancario)"
EN_TANGO = "En Tango, no aparece en el banco"
TOLERANCIA = 0.01
MINIMO = 5000
DIA_DE_CARGA = 10            # hasta este día del mes siguiente se espera la carga

# Cómo se llama cada banco en Tango cuando no es igual al del extracto.
EN_TANGO_SE_LLAMA = {"BBVA": "FRANCES"}
# Lo que se carga de los bancos y NO son los gastos del mes: cuotas de préstamos e intereses de cada venta de cheques.
APARTE = re.compile(r"PRESTAMO|CUOTA|\bVTA\b|\bVENTA\b")
MENSUAL = re.compile(r"\bINT|\bCOM|IMP\.? ?LEY|SIRC|IIB|BRUTOS")


def _mes_que_paga(fecha):
    """La carga del 1 al 10 es por el mes anterior; después, por el mismo mes."""
    return (fecha.replace(day=1) - datetime.timedelta(days=1) if fecha.day <= DIA_DE_CARGA else fecha).strftime("%Y-%m")


def comparar(detalle, hoy, hasta):
    """detalle: el de cruce_semanal.armar. hasta: {cuenta del banco: hasta qué día llega su extracto}."""
    banco_de = lambda cuenta: _norm(cuenta).split()[0]
    llega = defaultdict(lambda: None)
    for cuenta, f in hasta.items():
        b = banco_de(cuenta)
        if f and (llega[b] is None or f > llega[b]):
            llega[b] = f
    cobro, renglones, nombre = defaultdict(int), defaultdict(int), {}
    for x in detalle:
        if x["lado"] == GASTO:
            k = (banco_de(x["cuenta"]), x["fecha"].strftime("%Y-%m"))
            nombre[k[0]] = x["cuenta"].split()[0]
            cobro[k] += x["importe"]
            renglones[k] += 1
    cargado, lineas = defaultdict(int), defaultdict(list)
    for x in detalle:
        texto = _norm(x["concepto"])
        if x["lado"] != EN_TANGO or x["importe"] >= 0 or APARTE.search(texto) or not MENSUAL.search(texto):
            continue
        b = next((b for b in nombre if EN_TANGO_SE_LLAMA.get(b, b) in _norm(x["cuenta"]).split()), None)
        # Tiene que ser un cargo del banco: su factura, o la línea de ingresos brutos.
        if b and (_norm(x["contraparte"]).startswith("BANCO ") or re.search(r"SIRC|IIB|BRUTOS", texto)):
            k = (b, _mes_que_paga(x["fecha"]))
            cargado[k] += x["importe"]
            lineas[k].append(x)
    salida = []
    for k in sorted(cobro, key=lambda k: (k[1], k[0])):
        b, mes = k
        anio, m = int(mes[:4]), int(mes[5:])
        fin = datetime.date(anio, m, calendar.monthrange(anio, m)[1])
        banco, tango = -cobro[k] / 100.0, -cargado[k] / 100.0
        dif = round(banco - tango, 2)
        if hoy <= fin + datetime.timedelta(days=DIA_DE_CARGA) and (dif > 0 or not lineas[k]):
            estado = "pendiente"
        elif llega[b] is None or (fin - llega[b]).days > 3:
            estado = "sin extracto"
        elif not lineas[k]:
            # Si en Tango no hay ninguna carga, no está cargado: ni por ser poco, ni porque en el banco los gastos y sus
            # devoluciones se compensen y el total dé cero.
            estado = "falta" if dif > 0 else "sin carga"
        elif abs(dif) <= max(MINIMO, TOLERANCIA * banco):
            estado = "cargado"
        else:
            estado = "falta" if dif > 0 else "de mas"
        salida.append({"banco": nombre[b], "mes": mes, "renglones": renglones[k], "en_banco": round(banco, 2), "en_tango": round(tango, 2),
                       "diferencia": dif, "estado": estado, "hasta": llega[b].isoformat() if llega[b] else None,
                       "lineas": ["%s %s" % (x["comprobante"], x["concepto"]) for x in lineas[k]]})
    return salida


MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def _lista(nombres):
    return nombres[0] if len(nombres) == 1 else "%s y %s" % (", ".join(nombres[:-1]), nombres[-1])


def en_palabras(filas, plata):
    """(una frase por mes, los bancos que hay que revisar). plata: cómo se escribe un importe en centavos."""
    frases, revisar = [], []
    for mes in sorted({x["mes"] for x in filas}):
        suyas = [x for x in filas if x["mes"] == mes]
        de = lambda estado: [x for x in suyas if x["estado"] == estado]
        partes = []
        if de("cargado"):
            partes.append("cargados en Tango y coinciden: %s" % _lista([x["banco"] for x in de("cargado")]))
        for x in de("falta"):
            partes.append("%s: en Tango faltan %s" % (x["banco"], plata(round(x["diferencia"] * 100))))
            revisar.append(x["banco"])
        for x in de("de mas"):
            partes.append("%s: en Tango hay %s más que en el banco" % (x["banco"], plata(round(-x["diferencia"] * 100))))
            revisar.append(x["banco"])
        for x in de("sin carga"):
            favor = round(-x["en_banco"] * 100)       # las devoluciones pueden superar a los gastos
            partes.append("%s: en Tango no hay ninguna carga; en el banco %s" % (x["banco"],
                          "las devoluciones superan a los gastos por %s" % plata(favor) if favor > 0 else
                          "los gastos y sus devoluciones se compensan"))
            revisar.append(x["banco"])
        if de("sin extracto"):
            partes.append("falta el extracto para comparar: %s" % _lista([x["banco"] for x in de("sin extracto")]))
        if round(sum(x["en_banco"] for x in de("pendiente")) * 100) > 0:
            partes.append("van %s, se cargan juntos a principio de %s" % (
                plata(round(sum(x["en_banco"] for x in de("pendiente")) * 100)), MESES[int(mes[5:]) % 12]))
        if partes:
            frases.append("%s: %s." % (MESES[int(mes[5:]) - 1].capitalize(), "; ".join(partes)))
    return frases, sorted(set(revisar))
