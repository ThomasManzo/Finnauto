# -*- coding: utf-8 -*-
"""
lector/cuotas_y_gastos — las cuotas y los gastos de los bancos, listos para cargar en Tango (tarea 161).

PARA QUÉ
    El banco debita cientos de renglones chicos (comisiones, IVA, percepciones, impuesto a los débitos) y las
    cuotas en un solo importe. La administración carga los gastos juntos, a principio del mes siguiente. Este
    Excel le da la suma ya hecha por cuenta, mes y concepto, controla la que cargó y parte cada cuota en
    capital, interés e IVA. No carga nada en Tango.

DE DÓNDE SALE
    Cuotas: la misma tabla que usa el tablero ("Cuotas de prestamos.xlsx", lector/cuotas_prestamos.py).
    Gastos: los que el cruce ya separó (lector/cruce_semanal.py), y su control por mes (lector/gastos_banco.py).

LO QUE NO SE INVENTA
    A qué cuenta de Tango va cada concepto lo decide la administración: la columna sale vacía. Un renglón que
    no entra en ningún concepto queda en "Otros", con el texto del banco a la vista.
"""

import datetime
import os
import re
from collections import defaultdict

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from lector.cuotas_prestamos import _norm
from lector.gastos_banco import EN_TANGO, GASTO

FALTA = "En el banco, falta en Tango"
ESTADO = {"cargado": "Cargado en Tango y coincide", "falta": "En Tango hay menos: revisar", "de mas": "En Tango hay más: revisar",
          "pendiente": "Se carga a principio del mes siguiente", "sin extracto": "Falta el extracto del mes completo"}

# (concepto, qué dice el banco). Gana el primero que coincide: el orden importa ("percep. IVA" antes que "IVA").
CONCEPTOS = [
    ("Impuesto a los débitos y créditos (ley 25.413)", r"25413|25\.413|\bDBCR\b|IMPDBCR|IMP\. (DEB|CRE)\. LEY|IMPUESTO LEY|\bLEY NRO|GRAVAMEN LEY|IMP\. LEY"),
    ("Ingresos brutos (Sircreb y percepciones)", r"SIRC|ING\.? ?BRUTOS|\bIIBB\b"),
    ("Impuesto de sellos", r"SELLOS"),
    ("Percepción de IVA", r"PERCEP|IVA PERCEPCION|RETEN\. I\.?V\.?A|IVA - RECAUD"),
    ("IVA", r"\bIVA\b|I\.V\.A"),
    ("Interés de descuento de cheques", r"INTERES NOMINAL"),
    ("Intereses por descubierto", r"INTERES|INTER\.ADEL"),
    ("Comisiones", r"\bCOM\b|\bCOM\.|COMISION"),
]


def concepto(texto):
    t = _norm(texto)
    return next((nombre for nombre, patron in CONCEPTOS if re.search(patron, t)), "Otros")


def gastos(detalle):
    """detalle: el de cruce_semanal.armar. Devuelve (sumas por cuenta, mes y concepto; renglones). Un gasto va en
    positivo; si el banco devolvió algo, resta."""
    renglones = [dict(x, grupo=concepto(x["concepto"]), mes=x["fecha"].strftime("%Y-%m")) for x in detalle if x["lado"] == GASTO]
    suma = defaultdict(lambda: [0, 0])
    for x in renglones:
        s = suma[(x["cuenta"], x["mes"], x["grupo"])]
        s[0] += 1
        s[1] += x["importe"]
    orden = [n for n, _ in CONCEPTOS] + ["Otros"]
    filas = [{"cuenta": c, "mes": m, "concepto": g, "renglones": n, "importe": round(-v / 100.0, 2)}
             for (c, m, g), (n, v) in sorted(suma.items(), key=lambda x: (x[0][0], x[0][1], orden.index(x[0][2])))]
    return filas, renglones


def cuotas(tabla, detalle, hoy, desde):
    """Las cuotas que vencen desde `desde` hasta fin de este mes, partidas, y en qué está cada una."""
    fin = (hoy.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(days=1)
    del_banco = [x for x in detalle if x["lado"] == FALTA and x["importe"] < 0]
    en_tango = [x for x in detalle if x["lado"] == EN_TANGO]
    # Un débito que el banco devolvió no es una cuota pagada.
    devueltos = [x for x in detalle if x["lado"] == FALTA and x["importe"] > 0 and "ANUL" in _norm(x["concepto"])]
    filas = []
    for c in tabla:
        if not c["vto"] or not desde <= c["vto"] <= fin:
            continue
        # El débito puede venir con punitorios: se acepta el importe justo o el de la tabla más lo que cobraron de mora.
        def busca(donde, tolerancia):
            return next((x for x in donde if abs(abs(x["importe"]) / 100.0 - c["total"]) <= tolerancia and -10 <= (x["fecha"] - c["vto"]).days <= 60), None)
        debito, carga = busca(del_banco, 1), busca(en_tango, 1)
        if debito and any(d["importe"] == -debito["importe"] and d["cuenta"] == debito["cuenta"] and abs((d["fecha"] - debito["fecha"]).days) <= 5 for d in devueltos):
            debito = None
            estado = "El banco la debitó y la devolvió"
        elif debito:
            estado = "Debitada el %s: falta cargar" % debito["fecha"].strftime("%d/%m")
        elif carga:
            estado = "Cargada en Tango (%s); el débito no aparece" % carga["comprobante"]
        elif c["estado"] and _norm(c["estado"]) == "PAGADA":
            estado = "Pagada"
        elif c["vto"] >= hoy:
            estado = "Por vencer"
        else:
            estado = "Venció y no aparece el débito"
        filas.append(dict(c, situacion=estado, cargar=bool(debito)))
    return sorted(filas, key=lambda c: (c["vto"], c["banco"], c["linea"]))


def escribir(ruta, filas_cuotas, filas_gastos, renglones, control):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    gris = PatternFill("solid", fgColor="EDE8DC")

    def hoja(nombre, nota, columnas, filas, anchos):
        ws = wb.create_sheet(nombre)
        ws.append([nota])
        ws["A1"].font = Font(italic=True, color="6B675F")
        ws.append([])
        ws.append(columnas)
        for c in ws[3]:
            c.font, c.fill, c.alignment = Font(bold=True), gris, Alignment(wrap_text=True, vertical="center")
        for f in filas:
            ws.append(f)
        for i, a in enumerate(anchos):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i + 1)].width = a
        for fila in ws.iter_rows(min_row=4):
            for c in fila:
                if isinstance(c.value, datetime.date):
                    c.number_format = "dd/mm/yyyy"
                elif isinstance(c.value, float):
                    c.number_format = "#,##0.00"
        ws.freeze_panes = "A4"
        return ws

    NUM = ("capital", "interes", "iva", "percepcion", "otros", "punitorios", "total")
    hoja("Cuotas", "Cada cuota partida como la informa el banco. Solo se cargan las que el banco debitó.",
         ["Vence", "Banco", "Préstamo", "Cuota", "Capital", "Interés", "IVA", "Percepción IVA", "Otros (subsidio resta)", "Punitorios", "Total", "En qué está"],
         [[c["vto"], c["banco"].capitalize(), c["linea"], c["cuota"]] + [float(c[k]) for k in NUM] + [c["situacion"]] for c in filas_cuotas],
         [12, 13, 42, 8, 17, 17, 15, 15, 16, 14, 17, 52])
    mes = lambda m: m[5:] + "/" + m[:4]
    hoja("Control por mes", "Lo que cobró cada banco en el mes contra lo que se cargó junto en Tango (intereses y comisiones, más ingresos brutos).",
         ["Banco", "Mes", "Cobró el banco", "Cargado en Tango", "Diferencia", "Cómo está", "Extracto hasta", "Con qué se cargó"],
         [[x["banco"], mes(x["mes"]), x["en_banco"], x["en_tango"], x["diferencia"], ESTADO[x["estado"]],
           datetime.date.fromisoformat(x["hasta"]) if x["hasta"] else None, " · ".join(x["lineas"])] for x in control],
         [13, 10, 18, 18, 16, 38, 14, 80])
    estado = {(x["banco"], x["mes"]): ESTADO[x["estado"]] for x in control}
    ws = hoja("Gastos por concepto", "La suma de cada cuenta, lista para cargar un renglón por concepto. Lo que dice \"cargado\" ya está: no repetirlo.",
              ["Cuenta", "Mes", "Concepto", "Renglones", "Importe", "Cómo está ese mes", "Cuenta de Tango (a definir)"],
              [[g["cuenta"], mes(g["mes"]), g["concepto"], g["renglones"], g["importe"], estado.get((g["cuenta"].split()[0], g["mes"]), ""), None]
               for g in filas_gastos], [30, 10, 48, 11, 18, 38, 28])
    ws.append(["TOTAL", None, None, sum(g["renglones"] for g in filas_gastos), round(sum(g["importe"] for g in filas_gastos), 2)])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    ws.cell(ws.max_row, 5).number_format = "#,##0.00"
    por_concepto = defaultdict(lambda: [0, 0, set()])
    for x in renglones:
        p = por_concepto[x["grupo"]]
        p[0] += 1
        p[1] += x["importe"]
        p[2].add(re.sub(r"\s*\d[\d/. ]*$", "", x["concepto"]).strip())
    hoja("Preguntas", "Para completar una sola vez: a qué cuenta de Tango va cada concepto. Con eso el Excel de cada mes sale completo.",
         ["Concepto", "Cómo lo escribe el banco", "Renglones", "Importe", "Cuenta de Tango"],
         [[n, " · ".join(sorted(v[2])[:6]), v[0], round(-v[1] / 100.0, 2), None] for n, v in sorted(por_concepto.items(), key=lambda x: x[1][1])],
         [48, 90, 11, 18, 30])
    hoja("Detalle de gastos", "Cada renglón del extracto que entra en la suma.",
         ["Fecha", "Cuenta", "Concepto", "Como lo escribe el banco", "Importe"],
         [[x["fecha"], x["cuenta"], x["grupo"], x["concepto"], -x["importe"] / 100.0] for x in renglones], [12, 30, 48, 60, 18])
    tmp = ruta + ".parte.xlsx"
    wb.save(tmp)
    os.replace(tmp, ruta)
    return ruta
