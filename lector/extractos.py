# -*- coding: utf-8 -*-
"""
lector.extractos — de los extractos de los bancos a las listas del Cashflow.

PARA QUE
--------
Hasta que corran los bots, los extractos llegan a mano: el PDF del resumen
mensual y el Excel de "últimos movimientos" del home banking. Este módulo los
lee, banco por banco, y arma las dos cosas que el Cashflow espera:

    Saldos Bancarios   el saldo REAL de cada cuenta, día por día
    Movimientos        cada movimiento real, clasificado con el vocabulario de
                       la planilla (Cobranza Facturas, Proveedores, Prestamo,
                       Impuestos, Gastos Bancarios, Transferencia Interna...)

Cada banco tiene su formato; lo que sale es siempre lo mismo. Un banco nuevo =
una función `leer_pdf_<banco>` y/o `leer_planilla_<banco>` que devuelva la
misma estructura, y una entrada en BANCOS.

    privado/bancos/<banco>/*.pdf, *.xls, *.xlsx   ->   ESTE MODULO
        -> para_pegar_bancos_<fecha>.xlsx   (Saldos Bancarios + Movimientos)
        -> resumen_bancos_<fecha>.md        (qué se leyó, saldos, clasificación)
        -> copia del Cashflow con las filas  (si se pasa --sheet)

LO QUE HAY QUE SABER DE CADA BANCO (NAVAR, 17/09/2026)
------------------------------------------------------
BBVA     Dos cuentas: PRINCIPAL 489-000765/9 y RECAUDACIÓN 489-000806/5. Los
         clientes depositan en recaudación ("OPERACION DE RECAUDO") y el banco
         la barre a la principal el mismo día ("TRANSFERENCIA CUENTAS PAIS").
         La cobranza se cuenta UNA vez, en recaudación; el barrido es interno.
         El Excel trae dos saldos: el "Saldo Disponible" de cada día ES el
         contable (verificado contra el PDF al centavo); el "Saldo:" del
         encabezado es 15,5 M más bajo: operaciones pendientes que el banco ya
         descuenta. Se usa el disponible y la diferencia se informa aparte.
GALICIA  CC 0005459-5 070-1. Acuerdo de descubierto $X M (47% TNA) y tasa
         extraordinaria 59% sobre lo excedido. En el PDF la descripción de un
         movimiento ocupa varias líneas; el importe y el saldo van al final.
         "CREDITO DESCUENTO DOCUMENTO" = plata que entra por descontar cheques.
MACRO    CC 3-033-0000083019-1, en descubierto permanente (~-$X M) con
         intereses "INTER.ADEL.CC C/ACUERD". El PDF trae débitos y créditos en
         columnas distintas: el signo se deduce de la POSICIÓN del importe en
         la línea (débitos antes de la columna 82, créditos después). "N/D DB PAGO REMUNERACIONES" son
         los sueldos. "N/C DEUD. PUBLICA-P.PREVIO" (~$X M dos veces por mes)
         es una acreditación que hay que preguntar: entra como financiación.
CORRIENTES  Cta Cte Empresa 130559 (suc. 10 Virasoro), un solo PDF 01/06 →
         17/09. Vive en -$X M exactos: el banco cobra las cuotas de préstamo
         y devuelve el saldo al límite ("Pago Automatico Prestamo"). Importes
         en formato inglés (1,566,916.00) y a veces el saldo viene pegado a un
         número de referencia.
NACIÓN   CC 19477890007728 (casa 1947 Gdor. Virasoro). Llega ESCANEADO: el PDF
         es una imagen, sin texto. Se lee con el OCR de macOS (Vision, ver
         `herramientas/ocr_mac.swift`) y cada renglón se controla con la cadena
         de saldos; lo que el OCR leyó mal se corrige y se anota. También lee la
         impresión de la pantalla 3270 "CONSULTA DE MOVIMIENTOS". Por acá pasan
         los pagos grandes: cuotas de préstamo, la tarjeta corporativa ($X M
         el 14/09) y un cheque de $X M por semana ("48HS. CANJE ZONAL") que se
         cubre el mismo día con una transferencia desde otra cuenta propia.
         Préstamos según "Posición del cliente" (17/09): $X M.

DEDUPLICACIÓN
-------------
PDF y Excel se pisan en el tiempo. Un movimiento es el mismo si coinciden
banco, cuenta, fecha e importe. Gana el PDF (documento oficial); el Excel
aporta lo que el PDF todavía no tiene.

Uso:
    python lector/extractos.py --carpeta clientes/navar/privado/bancos --cliente navar
    python lector/extractos.py --carpeta ... --cliente navar --sheet "<copia del Cashflow>.xlsx"
"""

import io
import os
import re
import sys
import glob
import argparse
import datetime
import unicodedata
from collections import OrderedDict, defaultdict

BASE_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_REPO not in sys.path:
    sys.path.insert(0, BASE_REPO)

import openpyxl

from lector import comisiones, pases_internos

NUM_AR = r'-?\d{1,3}(?:\.\d{3})*,\d{2}'      # 1.234.567,89
NUM_US = r'-?\d{1,3}(?:,\d{3})*\.\d{2}'      # 1,234,567.89

# Encabezados de las solapas del Cashflow, tal cual.
ENC_SALDOS = ["Fecha", "Banco", "Empresa", "Cuenta / Nro", "Saldo (caja real, sin cheques)", "Origen", "Observaciones"]
ENC_MOV = ["ID", "Fecha", "Empresa", "Tipo", "Categoria", "Concepto / Detalle", "Importe", "Medio de Pago",
           "Banco / Cuenta", "Origen", "Estado", "Referencia", "Semana (lunes)", "Observaciones"]
COLS_CON_FORMULA = {"Semana (lunes)"}

# Saldos que no vienen en ningún archivo pero se vieron en una pantalla. (El Nación
# estuvo acá hasta el 18/09/2026, cuando llegó el extracto escaneado.)
SALDOS_MANUALES = []

# Lo que se vio en la pantalla "Posición del cliente" del Nación (3270, 17/09/2026) y
# no está en el extracto: préstamos $X → va a Deuda Bancaria cuando
# manden el detalle de cuotas. Posición total -$X.


# ------------------------------------------------------------------ helpers
def _ar(s):
    s = str(s).strip()
    neg = s.endswith("-")
    v = float(s.rstrip("-").replace(".", "").replace(",", "."))
    return -v if neg else v


def _us(s):
    return float(str(s).replace(",", ""))


def _norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode()
    return " ".join(s.upper().split())


def _m(v):
    return ("-" if v < 0 else "") + "$" + format(int(round(abs(v))), ",d").replace(",", ".")


def _texto_pdf(ruta):
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(ruta).pages)


def _fecha_ddmmyy(s):
    d, m, a = int(s[:2]), int(s[3:5]), int(s[6:8])
    return datetime.date(2000 + a, m, d)


def _mov(fecha, concepto, importe, saldo, cuenta, fuente, ref=None):
    return {"fecha": fecha, "concepto": " ".join(str(concepto).split()), "importe": round(float(importe), 2),
            "saldo": saldo, "cuenta": cuenta, "fuente": fuente, "ref": ref}


def _filas_planilla(ruta):
    """Abre los dos tipos de Excel y cierra el archivo antes de seguir."""
    # El tipo se mira en el contenido, no en el nombre: el banco a veces entrega un Excel nuevo
    # con nombre ".xls". Los Excel nuevos son un zip y arrancan siempre con "PK".
    with open(ruta, "rb") as f:
        if f.read(2) == b"PK":
            f.seek(0)
            wb = openpyxl.load_workbook(f, data_only=True)
            try:
                return list(wb.active.values)
            finally:
                wb.close()
    import xlrd
    wb = xlrd.open_workbook(ruta)
    try:
        sh = wb.sheets()[0]
        return [[xlrd.xldate_as_datetime(c.value, wb.datemode) if c.ctype == xlrd.XL_CELL_DATE
                 else c.value for c in sh.row(r)] for r in range(sh.nrows)]
    finally:
        wb.release_resources()


def _columnas(filas, alternativas, obligatorias):
    # No adivinamos por posición: una columna corrida podría cambiar un importe.
    for n, fila in enumerate(filas):
        nombres = {_norm(v): i for i, v in enumerate(fila) if v}
        if "FECHA" not in nombres:
            continue
        ix = {k: next((nombres[_norm(a)] for a in opciones if _norm(a) in nombres), None)
              for k, opciones in alternativas.items()}
        faltan = [k for k in obligatorias if ix[k] is None]
        if faltan:
            raise ValueError("faltan columnas imprescindibles: " + ", ".join(faltan))
        return n, ix
    raise ValueError("no encuentro el encabezado Fecha")


def _celda(fila, ix, clave):
    i = ix.get(clave)
    return fila[i] if i is not None and i < len(fila) else None


def _numero(v):
    return float(v) if isinstance(v, (int, float)) else _ar(v)


def _fecha_planilla(v):
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    for formato in ("%d-%m-%Y", "%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.datetime.strptime(str(v).strip(), formato).date()
        except ValueError:
            pass
    raise ValueError("fecha de movimiento ilegible: %s" % v)


# ================================================================== BBVA
def leer_pdf_bbva(ruta):
    txt = _texto_pdf(ruta)
    m = re.search(r'(\d\d)-(\d\d)\.pdf$', os.path.basename(ruta))
    anio, mes = (2000 + int(m.group(1)), int(m.group(2))) if m else (datetime.date.today().year, None)
    cuenta = re.search(r'CC \$ (\d{3}-\d{6}/\d)', txt)
    cuenta = cuenta.group(1) if cuenta else "?"
    movs = []
    for fe, con, imp, sal in re.findall(r'^(\d\d/\d\d)\s+(.*?)\s+(' + NUM_AR + r')\s+(' + NUM_AR + r')\s*$', txt, re.M):
        d, mm = int(fe[:2]), int(fe[3:5])
        a = anio - 1 if (mes == 1 and mm == 12) else anio
        try:
            movs.append(_mov(datetime.date(a, mm, d), con, _ar(imp), _ar(sal), cuenta, "pdf"))
        except ValueError:
            continue
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta)}


def leer_planilla_bbva(ruta):
    filas = _filas_planilla(ruta)
    n, ix = _columnas(filas, {
        "Fecha": ("Fecha",), "Concepto": ("Concepto", "Descripción"),
        "Crédito": ("Crédito", "Créditos"), "Débito": ("Débito", "Débitos"),
        "Detalle": ("Detalle",), "Saldo Parcial": ("Saldo Parcial",),
        "Codigo": ("Codigo",), "Documento": ("Número Documento", "Nro de cheque"),
    }, ("Fecha", "Concepto", "Crédito", "Débito"))
    cab = {_norm(r[0]).strip(": "): r[1] for r in filas[:n] if len(r) > 1}
    cuit = re.search(r'\((\d{11})\)', str(cab.get("EMPRESA", "")))
    cuenta = re.search(r'(\d{3}-\d{6}/\d)', str(cab.get("CUENTA", "")))
    cuenta = cuenta.group(1) if cuenta else "?"
    encabezado = cab.get("SALDO")
    saldo_encabezado = _numero(encabezado) if encabezado not in (None, "") else None
    movs, disp, parciales = [], OrderedDict(), []
    for r in filas[n + 1:]:
        valor_fecha = _celda(r, ix, "Fecha")
        if valor_fecha in (None, ""):
            continue
        fecha = _fecha_planilla(valor_fecha)
        cr, db = _celda(r, ix, "Crédito"), _celda(r, ix, "Débito")
        importe = _numero(cr or 0) - abs(_numero(db or 0))
        if not importe:
            continue
        if ix["Detalle"] is not None:
            extra = " ".join(str(v or "") for v in r[ix["Detalle"]:])
            m = re.search(r'Saldo Disponible:\s*(' + NUM_AR + ')', extra)
            if m:
                disp.setdefault(fecha, _ar(m.group(1)))
        parcial = _celda(r, ix, "Saldo Parcial")
        if ix["Saldo Parcial"] is not None:
            parciales.append((fecha, _numero(parcial) if parcial not in (None, "") else None, importe))
        movs.append(_mov(fecha, _celda(r, ix, "Concepto"), importe, None, cuenta, "xls",
                         ref=str(_celda(r, ix, "Documento") or _celda(r, ix, "Codigo") or "") or None))
    notas = []
    if parciales:
        cierres = OrderedDict()
        for fecha, parcial, importe in parciales:
            if parcial is None:
                notas.append("REVISAR saldo: cadena incompleta el %s; parcial %s, importe %s" %
                             (fecha, parcial, importe))
            else:
                # BBVA muestra el saldo ANTES del movimiento. La primera fila
                # de cada día es la más nueva: al sumarle el importe da el cierre.
                cierres.setdefault(fecha, parcial + importe)
        for nueva, vieja in zip(parciales, parciales[1:]):
            if nueva[1] is None or vieja[1] is None:
                continue
            esperado = vieja[1] + vieja[2]
            if abs(esperado - nueva[1]) > 0.01 + 1e-9:
                notas.append("REVISAR saldo: cadena rota; parcial anterior %s + importe %s = %s; "
                             "parcial siguiente %s" % (vieja[1], vieja[2], esperado, nueva[1]))
        cierre = cierres.get(max(f for f, _, _ in parciales))
        if cierre is None or saldo_encabezado is None or abs(cierre - saldo_encabezado) > 0.01 + 1e-9:
            notas.append("REVISAR saldo: encabezado distinto o ausente; cierre calculado %s; encabezado %s" %
                         (cierre, saldo_encabezado))
        if not notas:
            for fecha, saldo in cierres.items():
                disp.setdefault(fecha, saldo)
    if not disp:
        notas.append("REVISAR: sin saldo diario confirmado; se conservan los movimientos")
    elif saldo_encabezado is not None and abs(disp[max(disp)] - saldo_encabezado) > 1:
        notas.append("REVISAR: el encabezado y el saldo diario difieren; se usa Saldo Disponible "
                     "del formato viejo, ya contrastado con el PDF")
    return {"cuenta": cuenta, "cuit": cuit.group(1) if cuit else None, "movimientos": movs,
            "saldos_por_dia": dict(disp), "archivo": os.path.basename(ruta), "nota": "; ".join(notas)}


# ================================================================== GALICIA
def leer_pdf_galicia(ruta):
    txt = _texto_pdf(ruta)
    cuenta = re.search(r'N° (\d{7}-\d \d{3}-\d)', txt)
    cuenta = cuenta.group(1) if cuenta else "?"
    txt = re.sub(r'Resumen de Cuenta Corriente en Pesos \nPágina \d+ / \d+Resumen de Cuenta Corriente en Pesos \n\S+\n'
                 r'Fecha Descripción Origen Crédito\s+Débito Saldo\n', '', txt)
    movs = []
    # La descripción puede ocupar varias líneas; importe y saldo cierran el movimiento.
    for fe, con, imp, sal in re.findall(r'(\d\d/\d\d/\d\d)\s(.*?)\s(' + NUM_AR + r')\s(' + NUM_AR + r'-?)[ \t]*\n', txt, re.S):
        movs.append(_mov(_fecha_ddmmyy(fe), con, _ar(imp), _ar(sal), cuenta, "pdf"))
    acuerdo = re.search(r'Sujeto a condiciones convenidas \$(' + NUM_AR + r') %([\d,]+) (\S+) (\S+)', txt)
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta),
            "nota": ("acuerdo de descubierto %s al %s%% TNA, vence %s" % (_m(_ar(acuerdo.group(1))), acuerdo.group(2), acuerdo.group(4)))
                    if acuerdo else ""}


def leer_planilla_galicia(ruta, cuenta="0005459-5 070-1"):
    filas = _filas_planilla(ruta)
    n, ix = _columnas(filas, {
        "Fecha": ("Fecha",), "Descripción": ("Descripción", "Concepto"),
        "Débitos": ("Débitos", "Débito"), "Créditos": ("Créditos", "Crédito"),
        "Saldo": ("Saldo", "Saldo Parcial"),
        "Referencia": ("Número de Comprobante", "Nro. de Comprobante"),
        "Extra1": ("Leyendas Adicionales 1",), "Extra2": ("Leyendas Adicionales 2",),
    }, ("Fecha", "Descripción", "Débitos", "Créditos"))
    movs = []
    for r in filas[n + 1:]:
        if _celda(r, ix, "Fecha") in (None, ""):
            continue
        f = _fecha_planilla(_celda(r, ix, "Fecha"))
        importe = _numero(_celda(r, ix, "Créditos") or 0) - abs(_numero(_celda(r, ix, "Débitos") or 0))
        if not importe:
            continue
        con = " ".join(str(_celda(r, ix, k) or "") for k in ("Descripción", "Extra1", "Extra2"))
        saldo = _celda(r, ix, "Saldo")
        movs.append(_mov(f, con, importe, _numero(saldo) if saldo not in (None, "") else None,
                         cuenta, "xlsx", ref=_celda(r, ix, "Referencia")))
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta)}


# ================================================================== MACRO
def leer_pdf_macro(ruta):
    txt = _texto_pdf(ruta)
    cuenta = re.search(r'CUENTA CORRIENTE BANCARIA NRO\.: (\S+)', txt)
    cuenta = cuenta.group(1) if cuenta else "?"
    ini = re.search(r'SALDO ULTIMO EXTRACTO AL \d\d/\d\d/\d{4}\s+(' + NUM_AR + ')', txt)
    prev = _ar(ini.group(1)) if ini else None
    cab = re.search(r'SALDO INICIAL\s+CREDITOS\s+DEBITOS\s+I\.V\.A\.\s+SALDO FINAL\s*\n\s*(' + NUM_AR + r')\s+(' + NUM_AR +
                    r')\s+(' + NUM_AR + r')\s+(' + NUM_AR + r')\s+(' + NUM_AR + ')', txt)
    movs = []
    # Débito o crédito: el texto extraído conserva las columnas. El importe de un
    # débito arranca antes de la columna ~82; el de un crédito, después. Es más
    # confiable que el salto del saldo (que se rompe si una línea no se lee).
    for linea in txt.split("\n"):
        m = re.match(r'^\s*(\d\d/\d\d/\d\d)\s+(.*?)\s+(' + NUM_AR + r')\s+(' + NUM_AR + r')\s*$', linea)
        if not m:
            continue
        fe, con, imp, sal = m.groups()
        pos = linea.rfind(imp, 0, linea.rfind(sal))
        signo = -1 if pos < 82 else 1
        ref = None
        partes = con.split()
        if len(partes) > 1 and re.fullmatch(r'\d+', partes[-1]):
            ref = partes[-1] if partes[-1] != "0" else None
            con = " ".join(partes[:-1])
        movs.append(_mov(_fecha_ddmmyy(fe), con, signo * abs(_ar(imp)), _ar(sal), cuenta, "pdf", ref=ref))
    control = ""
    if cab and movs:
        # El control que vale: la cadena de saldos. Si saldo final - inicial == suma de
        # movimientos, se leyeron todos y con el signo correcto. (Los "CREDITOS" y
        # "DEBITOS" del encabezado no cuadran con la suma: el banco excluye algo, no
        # se sabe qué; no sirven de control.)
        ini_v, fin_v = _ar(cab.group(1)), _ar(cab.group(5))
        suma = sum(m["importe"] for m in movs)
        ok = abs((fin_v - ini_v) - suma) < 0.01
        control = "cadena de saldos %s: inicial %s, movimientos %s, final %s" % (
            "OK" if ok else "NO CIERRA", _m(ini_v), _m(suma), _m(fin_v))
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta), "nota": control}


def leer_planilla_macro(ruta):
    filas = _filas_planilla(ruta)
    n, ix = _columnas(filas, {
        "Fecha": ("Fecha",), "Concepto": ("Concepto", "Descripción"),
        "Importe": ("Importe", "Monto"), "Saldo": ("Saldo", "Saldo Parcial"),
        "Referencia": ("Nro. de Referencia", "Número de Referencia"),
    }, ("Fecha", "Concepto", "Importe"))
    numero = next((str(r[2]).strip() for r in filas[:n] if len(r) > 2 and _norm(r[0]) == "NUMERO"), None)
    cuenta = "3-033-0000083019-1" if numero and numero.endswith("830191") else (numero or "?")
    movs = []
    for r in filas[n + 1:]:
        if _celda(r, ix, "Fecha") in (None, ""):
            continue
        if _norm(_celda(r, ix, "Fecha")).startswith("FECHA DE DESCARGA:"):
            break  # Desde acá viene el pie del export, no operaciones del banco.
        fecha = _fecha_planilla(_celda(r, ix, "Fecha"))
        importe, saldo = _celda(r, ix, "Importe"), _celda(r, ix, "Saldo")
        if importe in (None, ""):
            continue
        movs.append(_mov(fecha, _celda(r, ix, "Concepto"), _numero(importe),
                         _numero(saldo) if saldo not in (None, "") else None,
                         cuenta, "xls", ref=_celda(r, ix, "Referencia")))
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta)}


# ================================================================== CORRIENTES
def leer_pdf_corrientes(ruta):
    txt = _texto_pdf(ruta)
    cuenta = re.search(r'^(\d{6}) NAVAR', txt, re.M)
    cuenta = cuenta.group(1) if cuenta else "?"
    movs = []
    for fe, con, ref, dh, imp, sal, _resto in re.findall(
            r'^(\d\d/\d\d/\d\d)\s+(.*?)\s+(\S+)\s+(Db|Cr)\s+(' + NUM_US + r')\s+(' + NUM_US + r')(\S*)\s*$', txt, re.M):
        v = _us(imp) * (1 if dh == "Cr" else -1)
        movs.append(_mov(_fecha_ddmmyy(fe), con, v, _us(sal), cuenta, "pdf", ref=ref if ref != "0" else None))
    nota = ""
    # Si el formato de siempre no encontró nada, puede ser el "RESUMEN A PEDIDO" (desde 30/09/2026).
    if not movs and "SALDO INICIAL" in txt:
        cuenta, movs, nota = _corrientes_a_pedido(txt, cuenta)
    salida = {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta)}
    if nota:
        salida["nota"] = nota
    return salida


def _corrientes_a_pedido(txt, cuenta):
    """Formato "RESUMEN A PEDIDO" de Banco de Corrientes (lo genera GeneXus).

    A diferencia del resumen de siempre, la línea NO dice si es débito o crédito, y al sacar el texto
    del PDF el importe queda pegado al concepto:
        15/09/26 9.60Imp. ley 25413 s/debitos -45,298,220.76
    y a veces un pedazo del concepto queda ANTES de la fecha ("DENOMINACION CTA29/09/26 ...").
    El signo se saca de la cadena de saldos: saldo de la línea menos saldo anterior. Si el salto no
    coincide con el importe, o el último saldo no es el SALDO FINAL, el archivo NO se lee: es preferible
    pedir el extracto de nuevo antes que cargar un movimiento con el signo inventado.
    """
    if cuenta == "?":
        m = re.search(r'(\d{6})/\d\b', txt)
        cuenta = m.group(1) if m else "?"
    ini = re.search(r'SALDO INICIAL\s+(' + NUM_US + ')', txt)
    fin = re.search(r'SALDO FINAL\s+(' + NUM_US + ')', txt)
    if not ini or not fin:
        raise ValueError("Corrientes (resumen a pedido): falta el SALDO INICIAL o el SALDO FINAL")
    # Solo el bloque de movimientos: después hay totales de impuestos con fechas que no son movimientos.
    bloque = txt[ini.end():fin.start()]
    linea_mov = re.compile(r'^(.*?)(\d\d/\d\d/\d\d) (' + NUM_US + r')(.*?)\s+(' + NUM_US + r')\s*$')
    saldo = inicial = _us(ini.group(1))
    movs = []
    for linea in bloque.split("\n"):
        m = linea_mov.match(linea.strip())
        if not m:
            continue
        antes, fe, imp, con, sal = m.groups()
        importe, nuevo = _us(imp), _us(sal)
        salto = round(nuevo - saldo, 2)
        if abs(abs(salto) - importe) >= 0.01:
            raise ValueError("Corrientes (resumen a pedido): la cadena de saldos no cierra el %s (%s): "
                             "importe %s, salto de saldo %s" % (fe, con.strip(), _m(importe), _m(salto)))
        concepto = " ".join(p for p in (con.strip(), antes.strip()) if p)
        movs.append(_mov(_fecha_ddmmyy(fe), concepto, salto, nuevo, cuenta, "pdf"))
        saldo = nuevo
    final = _us(fin.group(1))
    if abs(saldo - final) >= 0.01:
        raise ValueError("Corrientes (resumen a pedido): el último saldo leído (%s) no es el SALDO FINAL (%s)"
                         % (_m(saldo), _m(final)))
    nota = "resumen a pedido · cadena de saldos OK: inicial %s, movimientos %s, final %s" % (
        _m(inicial), _m(sum(x["importe"] for x in movs)), _m(final))
    return cuenta, movs, nota


# ================================================================== NACIÓN (escaneo → OCR)
# El Nación no manda archivo con texto: lo que llega es un PDF ESCANEADO del
# extracto (imagen) o la impresión de la pantalla 3270 "CONSULTA DE MOVIMIENTOS".
# Se lee con el OCR del propio macOS (Vision), vía `lector/herramientas/ocr_mac.swift`,
# que devuelve cada pedazo de texto con su posición en la página. Con la posición
# se arman las columnas. Como el OCR se equivoca en algún dígito, cada fila se
# controla con la CADENA DE SALDOS (saldo anterior − débito + crédito = saldo):
# si no cierra, se corrige el número que no encaja y se anota. Tarda ~40 s por
# página, por eso el resultado del OCR se guarda al lado del PDF (`.ocr/`) y no
# se vuelve a correr si el PDF no cambió.
OCR_SWIFT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "herramientas", "ocr_mac.swift")


def _ocr_pdf(ruta):
    """-> [ [ (x, y, w, h, texto), ... ] por página ]. Posiciones en fracción 0-1,
    origen abajo-izquierda (como las da Vision). Cachea en <carpeta>/.ocr/."""
    import subprocess
    cache_dir = os.path.join(os.path.dirname(ruta), ".ocr")
    os.makedirs(cache_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(ruta))[0]
    tsv = os.path.join(cache_dir, base + ".tsv")
    # El OCR es el de macOS (Vision, vía swift). En Windows (la notebook de NAVAR) no existe:
    # si la caché .ocr/<pdf>.tsv viene sincronizada por Drive, se usa tal cual; si no, se corta
    # con un error claro en vez de publicar un para_pegar sin el Nación.
    ocr_disponible = sys.platform == "darwin" and os.path.exists(OCR_SWIFT)
    if not ocr_disponible:
        if os.path.exists(tsv):
            pass
        else:
            raise RuntimeError("%s es un PDF escaneado y el OCR solo existe en la Mac (no hay caché .ocr/%s.tsv). "
                               "Leerlo una vez en la Mac o pedir el extracto en Excel/PDF con texto." % (os.path.basename(ruta), base))
    elif not os.path.exists(tsv) or os.path.getmtime(tsv) < os.path.getmtime(ruta):
        import pymupdf
        pngs = []
        doc = pymupdf.open(ruta)
        for i, pag in enumerate(doc):
            png = os.path.join(cache_dir, "%s_%02d.png" % (base, i + 1))
            pag.get_pixmap(dpi=200).save(png)
            pngs.append(png)
        if sys.platform != "darwin":
            raise RuntimeError("el OCR de extractos escaneados usa Vision de macOS; en otra máquina hay que instalar tesseract")
        salida = subprocess.run(["swift", OCR_SWIFT] + pngs, capture_output=True, text=True, timeout=600)
        if salida.returncode != 0:
            raise RuntimeError("falló el OCR de %s: %s" % (ruta, salida.stderr[-500:]))
        with open(tsv, "w", encoding="utf-8") as f:
            f.write(salida.stdout)
    paginas = OrderedDict()
    with open(tsv, encoding="utf-8") as f:
        for linea in f:
            partes = linea.rstrip("\n").split("\t")
            if len(partes) < 7:
                continue
            nombre, x, y, w, h, _conf, texto = partes[:7]
            paginas.setdefault(nombre, []).append((float(x), float(y), float(w), float(h), texto.strip()))
    if not paginas:
        raise ValueError("el OCR no devolvió texto del PDF escaneado; revisar la caché .ocr o pedir otro export")
    return list(paginas.values())


def _filas_ocr(obs, tol=0.0045):
    """Agrupa los pedazos de texto por renglón (misma altura), de arriba a abajo,
    y dentro del renglón de izquierda a derecha."""
    obs = sorted(obs, key=lambda o: -(o[1] + o[3] / 2))
    filas = []
    for o in obs:
        cy = o[1] + o[3] / 2
        if filas and abs(filas[-1][0] - cy) < tol:
            filas[-1][1].append(o)
            filas[-1][0] = (filas[-1][0] + cy) / 2
        else:
            filas.append([cy, [o]])
    return [sorted(g, key=lambda o: o[0]) for _, g in filas]


def _num_ocr(t):
    """Número con formato 1,234,567.89 leído por OCR, tolerando puntos por comas,
    ';' o ':' por '.', y un guion final. None si no parece un número."""
    s = t.strip().replace(" ", "")
    if not re.fullmatch(r'-?[\d.,;:\-]{3,}', s) or not re.search(r'\d', s):
        return None
    neg = s.startswith("-")
    digitos = re.sub(r'\D', '', s)
    if len(digitos) < 3:
        return None
    v = int(digitos) / 100.0
    return -v if neg else v


def _limpio(t):
    """La lectura tiene la ESTRUCTURA de un importe (grupos de tres y dos decimales),
    aunque el OCR haya confundido comas con puntos. Una lectura así es confiable en
    su magnitud; una sin estructura ('913.8', '4.759997.63') no."""
    t = t.strip().replace(" ", "").replace(";", ".").replace(":", ".")
    return bool(re.fullmatch(r'-?\d{1,3}(?:[.,]\d{3})*[.,]\d{2}', t))


# Letras que el OCR confunde en los conceptos del Nación (F/E, I/L, T/I...).
ARREGLOS_OCR = [("TRANSE", "TRANSF"), ("L.V.A.", "I.V.A."), ("IITULAR", "TITULAR"), ("SICRED", "S/CRED"),
                ("SIDEB", "S/DEB"), ("TGRAVAMEN", "GRAVAMEN"), ("IBTO", "IBTC"), ("INTERBMISMO", "INTERB MISMO")]


def _texto_ocr(t):
    for malo, bueno in ARREGLOS_OCR:
        t = t.replace(malo, bueno)
    return t


def leer_pdf_nacion(ruta):
    paginas = _ocr_pdf(ruta)
    todo = " ".join(o[4] for p in paginas for o in p).upper()
    if "CONSULTA DE MOVIMIENTOS" in todo:
        return _leer_pantalla_nacion(ruta, paginas)
    return _leer_extracto_nacion(ruta, paginas)


def _leer_extracto_nacion(ruta, paginas):
    """Extracto escaneado: tabla FECHA · DESCRIPCION · COMPROBANTE · DEBITO · CREDITO · SALDO.

    Dos pasadas. La primera junta lo que el OCR leyó de cada renglón. La segunda
    recorre la cadena de saldos: si un renglón no cierra, se prueban los saldos
    posibles (el leído, el que sale del importe leído, o el que se deduce de los
    renglones siguientes) y se queda con el que hace cerrar los que vienen después.
    """
    cuenta = "?"
    m = re.search(r'CUENTA CORRIENTE\s+(\d{10,})', " ".join(o[4] for o in paginas[0]))
    if m:
        cuenta = m.group(1)

    # ---- pasada 1: renglones crudos
    crudas, saldo_anterior, ultima_fecha = [], None, None
    for obs in paginas:
        for fila in _filas_ocr(obs):
            fecha, desc, comp, nums = None, [], None, {}
            for x, y, w, h, t in fila:
                xr = x + w
                mf = re.search(r'\d\d/\d\d/\d{4}', t)
                if mf and x < 0.2:
                    fecha = mf.group(0)
                    continue
                if xr > 0.6 and _num_ocr(t) is not None:
                    nums["deb" if xr < 0.73 else ("cred" if xr < 0.83 else "saldo")] = t
                    continue
                if re.fullmatch(r'\d{12,16}', t) and 0.4 < x + w / 2 < 0.6:
                    comp = t
                    continue
                if 0.15 < x < 0.45:
                    desc.append(t)
            texto = _texto_ocr(" ".join(desc).strip("| "))
            if "SALDO ANTERIOR" in texto.upper():
                saldo_anterior = _num_ocr(nums.get("saldo", "")) if "saldo" in nums else None
                continue
            if not texto or (not fecha and not nums):
                continue
            if not fecha:
                # el OCR no leyó la fecha; se hereda la del renglón anterior y se avisa
                fecha, sin_fecha = ultima_fecha, True
            else:
                sin_fecha = False
            if not fecha:
                continue
            ultima_fecha = fecha
            deb, cred, saldo = (_num_ocr(nums[c]) if c in nums else None for c in ("deb", "cred", "saldo"))
            importe = None if deb is None and cred is None else (cred or 0) - (deb or 0)
            crudas.append({"fecha": fecha, "texto": texto, "comp": comp, "importe": importe, "saldo": saldo,
                           "limpio_importe": any(_limpio(nums[c]) for c in ("deb", "cred") if c in nums),
                           "limpio_saldo": _limpio(nums.get("saldo", "")), "sin_fecha": sin_fecha})

    # ---- pasada 2: cadena de saldos, eligiendo la lectura que menos hay que corregir.
    # Cada renglón tiene dos lecturas (importe y saldo) que pueden estar mal. Se
    # recorren los renglones llevando los saldos posibles y cuánto costó llegar a
    # cada uno (cuántas lecturas hubo que pisar: 1 una limpia, 0,5 una con formato
    # raro, 3 si además cambia el signo, que sale de la columna y es confiable).
    # Al final gana el camino más barato. Es lo que haría una persona con el
    # extracto en la mano: fiarse de lo que se lee bien y deducir el resto.
    def costo_pisar(r, cual, nuevo=None):
        if r[cual] is None:
            return 0.0
        c = 0.5 if not r["limpio_" + cual] else 1.0
        if cual == "importe" and nuevo is not None and (nuevo > 0) != (r["importe"] > 0):
            c += 3.0
        return c

    estados = {round(saldo_anterior, 2) if saldo_anterior is not None else None: (0.0, None)}
    historia = []       # por renglón: {saldo: (costo, saldo_previo, importe)}
    for i, r in enumerate(crudas):
        nuevos = {}
        def proponer(s_prev, s_new, imp, costo):
            k = round(s_new, 2)
            if k not in nuevos or nuevos[k][0] > costo:
                nuevos[k] = (costo, s_prev, round(imp, 2))
        for s_prev, (costo, _) in estados.items():
            if s_prev is None:
                # sin saldo anterior: arranca del saldo leído (o no se puede)
                if r["saldo"] is not None:
                    proponer(None, r["saldo"], r["importe"], costo)
                continue
            if r["importe"] is not None:
                s = s_prev + r["importe"]
                proponer(s_prev, s, r["importe"], costo + (0.0 if r["saldo"] is None or abs(s - r["saldo"]) < 0.01 else costo_pisar(r, "saldo")))
            if r["saldo"] is not None:
                imp = r["saldo"] - s_prev
                proponer(s_prev, r["saldo"], imp, costo + (0.0 if r["importe"] is not None and abs(imp - r["importe"]) < 0.01 else costo_pisar(r, "importe", imp)))
            # el importe se deduce de un saldo de más abajo (para cuando ni el importe ni el saldo se leyeron bien)
            acum = 0.0
            for j in range(i + 1, min(i + 4, len(crudas))):
                if crudas[j]["importe"] is None:
                    break
                acum += crudas[j]["importe"]
                if crudas[j]["saldo"] is not None:
                    s = crudas[j]["saldo"] - acum
                    imp = s - s_prev
                    proponer(s_prev, s, imp, costo + costo_pisar(r, "importe", imp) + costo_pisar(r, "saldo"))
        if not nuevos:
            nuevos = {k: (c + 2.0, k, 0.0) for k, (c, _) in estados.items()}     # renglón ilegible: se saltea
        # poda: los 30 más baratos
        nuevos = dict(sorted(nuevos.items(), key=lambda kv: kv[1][0])[:30])
        historia.append(nuevos)
        estados = {k: (v[0], None) for k, v in nuevos.items()}

    # ---- pasada 3: reconstruir el camino más barato y anotar lo corregido
    movs, notas = [], []
    if historia:
        k = min(historia[-1], key=lambda k: historia[-1][k][0])
        camino = []
        for i in range(len(crudas) - 1, -1, -1):
            costo, s_prev, imp = historia[i][k]
            camino.append((imp, k))
            k = s_prev
        camino.reverse()
        for r, (imp, saldo) in zip(crudas, camino):
            cambios = []
            if r["sin_fecha"]:
                cambios.append("fecha no legible, se usa la del renglón anterior")
            if r["importe"] is None:
                cambios.append("importe no legible → %s" % _m(imp))
            elif abs(imp - r["importe"]) > 0.01:
                cambios.append("importe %s → %s" % (_m(r["importe"]), _m(imp)))
            if r["saldo"] is None:
                cambios.append("saldo no legible → %s" % _m(saldo))
            elif abs(saldo - r["saldo"]) > 0.01:
                cambios.append("saldo %s → %s" % (_m(r["saldo"]), _m(saldo)))
            if cambios:
                notas.append("%s %s: %s" % (r["fecha"], r["texto"], "; ".join(cambios)))
            if abs(imp) < 0.005:
                notas.append("%s %s: quedó con importe cero, se saltea" % (r["fecha"], r["texto"]))
                continue
            f = datetime.date(int(r["fecha"][6:]), int(r["fecha"][3:5]), int(r["fecha"][:2]))
            movs.append(_mov(f, r["texto"], imp, saldo, cuenta, "pdf", ref=r["comp"].lstrip("0") if r["comp"] else None))
    final = movs[-1]["saldo"] if movs else None
    nota = "%d movimientos; saldo final %s" % (len(movs), _m(final) if final is not None else "?")
    if notas:
        nota += " · OCR corregido por la cadena de saldos: " + " | ".join(notas)
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta), "nota": nota}


def _leer_pantalla_nacion(ruta, paginas):
    """Impresión de la pantalla 3270 'CONSULTA DE MOVIMIENTOS': cada movimiento son
    dos renglones (fecha · código · mnemo · descripción · importe / hora · comprobante)
    y hay renglones 'SALDO' por día. Importes en formato 244365,29 (sin miles)."""
    texto0 = " ".join(o[4] for o in paginas[0])
    m = re.search(r'CUENTA:\s*(\d+)', texto0)
    casa = re.search(r'CASA:\s*(\d+)', texto0)
    # el extracto nombra la cuenta como casa + número (19477890007728); la pantalla los separa
    cuenta = ((casa.group(1) if casa else "") + m.group(1)) if m else "?"
    movs, saldos_por_dia = [], {}
    for obs in paginas:
        filas = _filas_ocr(obs, tol=0.006)
        for i, fila in enumerate(filas):
            fecha = next((t for x, y, w, h, t in fila if re.fullmatch(r'\d\d/\d\d/\d{4}', t)), None)
            if not fecha:
                continue
            f = datetime.date(int(fecha[6:]), int(fecha[3:5]), int(fecha[:2]))
            desc = [t for x, y, w, h, t in fila if 0.35 < x < 0.65 and not re.fullmatch(r'[\d,.\- ]+', t)]
            nums = [(x, t) for x, y, w, h, t in fila if x > 0.6 and re.search(r'\d+,\d\d', t.replace(" ", ""))]
            if not nums:
                continue
            imp_txt = re.search(r'-?\s?\d+,\d\d', nums[0][1].replace(" ", "")).group(0)
            importe = float(imp_txt.replace(",", "."))
            if desc and desc[0].upper() == "SALDO":
                saldos_por_dia[f] = importe
                continue
            comp = None
            if i + 1 < len(filas):
                comp = next((t for x, y, w, h, t in filas[i + 1] if re.fullmatch(r'\d{4,}', t) and 0.38 < x < 0.5), None)
            movs.append(_mov(f, _texto_ocr(" ".join(desc)), importe, None, cuenta, "pantalla", ref=comp))
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta),
            "saldos_por_dia": saldos_por_dia, "nota": "pantalla 3270, %d movimientos, saldos %s" % (
                len(movs), ", ".join("%s %s" % (f.strftime("%d/%m"), _m(s)) for f, s in sorted(saldos_por_dia.items())))}


def _monto_nacion(v):
    """'$ -1.234,56' -> -1234.56 (el Excel de BNA+ trae los importes como texto)."""
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v or "").replace("$", "").replace(" ", "").strip()
    neg = t.startswith("-")
    return _ar(t.lstrip("-")) * (-1 if neg else 1)


def leer_planilla_nacion(ruta):
    """Excel de BNA+ Empresas ("Últimos movimientos"): Fecha · Comprobante · Concepto · Monto · Saldo.

    - Viene del más nuevo al más viejo.
    - NO trae el número de cuenta: lo pone el bot en el nombre del archivo
      ("Movimientos Nacion <cuenta> AAAA-MM-DD.xls"). Sin número, no se lee: una cuenta "?"
      aparecería en el cash como una cuenta aparte y sumaría el saldo dos veces.
    - El Saldo de cada renglón resultó ser el de ANTES del movimiento (07/10/2026: Saldo + Monto
      del renglón más nuevo da el saldo de la pantalla). Igual no se da por sentado: se prueba la
      cadena entera con las dos lecturas (antes / después) y se usa la que cierra. Si no cierra
      ninguna, el archivo no se lee.
    """
    m = re.search(r'(\d{13,14})', os.path.basename(ruta))
    if not m:
        raise ValueError("el Excel de Nación no trae la cuenta: el nombre del archivo tiene que llevar "
                         "el número (lo pone el bot; si se baja a mano, renombrarlo igual)")
    cuenta = m.group(1)
    filas = _filas_planilla(ruta)
    n, ix = _columnas(filas, {
        "Fecha": ("Fecha",), "Comprobante": ("Comprobante",), "Concepto": ("Concepto",),
        "Monto": ("Monto", "Importe"), "Saldo": ("Saldo",),
    }, ("Fecha", "Concepto", "Monto", "Saldo"))
    renglones = []   # del más nuevo al más viejo, como viene
    for r in filas[n + 1:]:
        if _celda(r, ix, "Fecha") in (None, ""):
            continue
        renglones.append((_fecha_planilla(_celda(r, ix, "Fecha")), str(_celda(r, ix, "Concepto") or ""),
                          _monto_nacion(_celda(r, ix, "Monto")), _monto_nacion(_celda(r, ix, "Saldo")),
                          str(_celda(r, ix, "Comprobante") or "").strip() or None))
    if not renglones:
        return {"cuenta": cuenta, "movimientos": [], "saldos_por_dia": {}, "archivo": os.path.basename(ruta),
                "nota": "sin movimientos en el período"}

    def cierra(saldo_es_antes):
        # par (más nuevo, el anterior a él): el saldo tiene que encadenar al centavo
        for nuevo, viejo in zip(renglones, renglones[1:]):
            esperado = viejo[3] + viejo[2] if saldo_es_antes else viejo[3] + nuevo[2]
            if abs(nuevo[3] - esperado) > 0.01:
                return False
        return True

    if cierra(True):
        antes, forma = True, "saldo de antes del movimiento"
    elif cierra(False):
        antes, forma = False, "saldo de después del movimiento"
    else:
        raise ValueError("la cadena de saldos del Excel de Nación no cierra; no se publica nada")

    movs = []
    for fecha, concepto, monto, saldo, comp in renglones:
        despues = round(saldo + monto, 2) if antes else saldo
        movs.append(_mov(fecha, concepto, monto, despues, cuenta, "xls", ref=comp))
    final = movs[0]["saldo"]
    return {"cuenta": cuenta, "movimientos": movs, "archivo": os.path.basename(ruta),
            "nota": "cadena de saldos OK (%s): %d movimientos, saldo final %s" % (forma, len(movs), _m(final))}


# ================================================================== registro de bancos
BANCOS = OrderedDict([
    ("bbva", {"nombre": "BBVA", "pdf": leer_pdf_bbva, "planilla": leer_planilla_bbva}),
    ("galicia", {"nombre": "GALICIA", "pdf": leer_pdf_galicia, "planilla": leer_planilla_galicia}),
    ("macro", {"nombre": "MACRO", "pdf": leer_pdf_macro, "planilla": leer_planilla_macro}),
    ("corrientes", {"nombre": "CORRIENTES", "pdf": leer_pdf_corrientes, "planilla": None}),
    ("nacion", {"nombre": "NACION", "pdf": leer_pdf_nacion, "planilla": leer_planilla_nacion}),
])


# ================================================================== clasificación
# (texto en el concepto normalizado, categoría de la planilla, medio, interno).
# Se prueban en orden; la primera que matchea gana. Las categorías tienen que
# existir en catalogo.mapa_categorias.
REGLAS_EGRESO = [
    # --- Nación
    ("MISMO TIT", "Transferencia Interna", "Transferencia", True),     # DEB.TRAN.INTERBMISMO TIT
    ("MIS TIT", "Transferencia Interna", "Transferencia", True),
    ("MMO.TITULAR", "Transferencia Interna", "Transferencia", True),
    ("PAGO PRESTAMO", "Prestamo", "Débito automático", False),
    ("CANJE ZONAL", "Cheques", "Cheque Propio", False),
    ("CHEQ.RECH", "Cheques", "Cheque de Terceros", False),             # cheque de un cliente rechazado, se debita
    ("PM/TOT", "Otros", "Débito automático", False),                    # resumen tarjeta corporativa / AgroNación
    ("COMIS", "Gastos Bancarios", "Débito automático", False),
    ("COM TRANSFE", "Gastos Bancarios", "Débito automático", False),
    ("COM PRORROGA", "Gastos Bancarios", "Débito automático", False),
    ("GRAVAMEN", "Impuestos", "Débito automático", False),
    ("RETEN.", "Impuestos", "Débito automático", False),
    # --- todos
    ("CUOTA PRESTAMO", "Prestamo", "Débito automático", False),
    ("CUOTA DE PRESTAMO", "Prestamo", "Débito automático", False),
    ("DEBITO PRESTAMOS", "Prestamo", "Débito automático", False),
    ("PAGO AUTOMATICO PRESTAMO", "Prestamo", "Débito automático", False),
    ("PAGO DOCUMENTOS", "Prestamo", "Débito automático", False),
    ("DEBITO CU", "Prestamo", "Débito automático", False),
    ("REMUNERACIONES", "Sueldos y Jornales", "Transferencia", False),
    ("HABERES", "Sueldos y Jornales", "Transferencia", False),
    ("AFIP", "Impuestos", "Transferencia", False),
    ("ARCA", "Impuestos", "Transferencia", False),
    ("COMPRA/CES. CHQ", "Cheques", "Cheque Propio", False),
    ("TEF DATANET BTOB", "Proveedores MP y Logist.", "Transferencia", False),
    ("PAGO SERV", "Otros", "Débito automático", False),
    ("BURO", "Otros", "Débito automático", False),
    ("VEP", "Impuestos", "Transferencia", False),
    ("DGR", "Impuestos", "Débito automático", False),
    ("SELLOS", "Impuestos", "Débito automático", False),
    ("SIRCREB", "Impuestos", "Débito automático", False),
    ("SIRC", "Impuestos", "Débito automático", False),
    ("IIBB", "Impuestos", "Débito automático", False),
    ("ING. BRUTOS", "Impuestos", "Débito automático", False),
    ("INGR.BRUTOS", "Impuestos", "Débito automático", False),
    ("INGRESOS BRUTOS", "Impuestos", "Débito automático", False),
    ("25413", "Impuestos", "Débito automático", False),
    ("25.4", "Impuestos", "Débito automático", False),
    ("IMP.LEY", "Impuestos", "Débito automático", False),
    ("IMPUESTO LEY", "Impuestos", "Débito automático", False),
    ("LEY NRO", "Impuestos", "Débito automático", False),
    ("DEBITO FISCAL", "Impuestos", "Débito automático", False),
    ("PERCEP", "Impuestos", "Débito automático", False),
    ("RETENCION", "Impuestos", "Débito automático", False),
    ("RET.", "Impuestos", "Débito automático", False),
    ("RET ", "Impuestos", "Débito automático", False),
    ("TUCUMA", "Impuestos", "Débito automático", False),
    ("IVA", "Impuestos", "Débito automático", False),
    ("I.V.A", "Impuestos", "Débito automático", False),
    ("INTERES", "Gastos Bancarios", "Débito automático", False),
    ("INTER.", "Gastos Bancarios", "Débito automático", False),
    ("SOBREGIRO", "Gastos Bancarios", "Débito automático", False),
    ("COMISION", "Gastos Bancarios", "Débito automático", False),
    ("COM.", "Gastos Bancarios", "Débito automático", False),
    ("COMI ", "Gastos Bancarios", "Débito automático", False),
    ("COM MANT", "Gastos Bancarios", "Débito automático", False),
    ("MANTENIMIENTO", "Gastos Bancarios", "Débito automático", False),
    ("SERVICIO DE CUENTA", "Gastos Bancarios", "Débito automático", False),
    ("ADM.VALORES", "Gastos Bancarios", "Débito automático", False),
    ("GESTION DE CHEQ", "Gastos Bancarios", "Débito automático", False),
    ("TRANSFERENCIA CUENTAS PAIS", "Transferencia Interna", "Transferencia", True),
    ("TRANSFERENCIA CCP", "Transferencia Interna", "Transferencia", True),
    ("CUENTA PROPIA", "Transferencia Interna", "Transferencia", True),
    ("TRANSF INMED CP", "Transferencia Interna", "Transferencia", True),
    ("TR.NE", "Transferencia Interna", "Transferencia", True),
    ("CHEQUE", "Cheques", "Cheque Propio", False),
    ("CH.", "Cheques", "Cheque Propio", False),
    ("OSDE", "Sueldos y Jornales", "Transferencia", False),
    ("OBRA SOCIAL", "Sueldos y Jornales", "Transferencia", False),
    ("T.CREDITO", "Otros", "Débito automático", False),
    ("TARJETA", "Otros", "Débito automático", False),
    ("PAGO DE SERVICIOS", "Otros", "Débito automático", False),
    ("PAGO SERVICI", "Otros", "Débito automático", False),
    ("DEBITO DIRECTO", "Otros", "Débito automático", False),
    ("DEBITO", "Otros", "Débito automático", False),
    (" HON", "Honorarios y Dividendos", "Transferencia", False),
    # Nación a otro titular (a uno mismo es "MISMO TIT", que está más arriba): sin esto caía en Otros.
    ("DEB.TRAN.INTERB", "Proveedores MP y Logist.", "Transferencia", False),
    ("TRANSF", "Proveedores MP y Logist.", "Transferencia", False),
    ("TRF", "Proveedores MP y Logist.", "Transferencia", False),
    ("E-SET", "Proveedores MP y Logist.", "Transferencia", False),
    ("MACRONLINE", "Proveedores MP y Logist.", "Transferencia", False),
]
REGLAS_INGRESO = [
    # El autoservicio acredita efectivo, aunque el banco abrevie la descripción.
    ("DEP.EFVO.AUTOSERVICIO", "Cobranza Facturas", "Efectivo", False),
    # --- Nación
    ("MISMO TIT", "Transferencia Interna", "Transferencia", True),
    ("MIS TIT", "Transferencia Interna", "Transferencia", True),       # CRED BE O BCO-MIS TIT IBK
    ("MMO.TITULAR", "Transferencia Interna", "Transferencia", True),   # TRANSF.INTER.MMO.TITULAR
    ("DIST.TITULAR", "Cobranza Facturas", "Transferencia", False),     # TRANSF.INT.DIST.TITULAR
    ("DIS TIT", "Cobranza Facturas", "Transferencia", False),          # C BE TR O/BCO-DIS TIT IBK
    # "ALTA PRESTAMO DOCUMENTOS" es un DESCUENTO DE CHEQUES (cruce banco ↔ Tango, 05/10/2026): Tango lo
    # carga como boleta de depósito que saca los cheques de la cartera + intereses aparte, y la boleta
    # menos el interés da al centavo lo acreditado. El banco lo instrumenta como préstamo con los
    # cheques de garantía, pero para el cash es cobranza adelantada, igual que en Macro.
    ("ALTA PRESTAMO DOCUMENTOS", "Descuento de Cheques", "Transferencia", False),
    ("ALTA PRESTAMO", "Prestamo", "Transferencia", False),
    ("DEP. CH", "Cheques", "Cheque de Terceros", False),
    ("CAM.FED", "Cheques", "Cheque de Terceros", False),               # cámara federal: cheques de otra plaza
    ("CAM FED", "Cheques", "Cheque de Terceros", False),
    ("REINTEGRO LEY", "Otros", "", False),
    # --- todos
    ("TRANSFERENCIA CUENTAS PAIS", "Transferencia Interna", "Transferencia", True),
    ("TRANSFERENCIA CCP", "Transferencia Interna", "Transferencia", True),
    ("CUENTA PROPIA", "Transferencia Interna", "Transferencia", True),
    ("TRANSF INMED CP", "Transferencia Interna", "Transferencia", True),
    ("TR.NE", "Transferencia Interna", "Transferencia", True),
    # administración (18/09/2026): descontar cheques es la forma normal de meter plata en las
    # cuentas; "N/C DEUD. PUBLICA-P.PREVIO" del Macro son transferencias de clientes.
    ("DESCUENTO DOCUMENTO", "Descuento de Cheques", "Transferencia", False),
    ("CHEQUES DESCONTADOS", "Descuento de Cheques", "Transferencia", False),
    ("VENTA DE VALORES", "Descuento de Cheques", "Transferencia", False),
    ("DEUD. PUBLICA", "Cobranza Facturas", "Transferencia", False),
    ("PRESTAMO", "Prestamo", "Transferencia", False),
    ("ACRED. CH", "Cheques", "Cheque de Terceros", False),
    ("ACREDITACION CHEQUE", "Cheques", "Cheque de Terceros", False),
    ("DEPOSITO CHEQUE", "Cheques", "Cheque de Terceros", False),
    ("CH.CAMARA", "Cheques", "Cheque de Terceros", False),
    ("REMESAS", "Cheques", "Cheque de Terceros", False),
    ("CANJE", "Cheques", "Cheque de Terceros", False),
    ("TEF DATANET", "Cobranza Facturas", "Transferencia", False),
    ("CCERR", "Cheques", "Cheque de Terceros", False),
    ("G.DE ECHEQ", "Cheques", "Cheque de Terceros", False),
    ("ECHEQ", "Cheques", "Cheque de Terceros", False),
    ("NUMERO DE OPERACION", "Cobranza Facturas", "Efectivo", False),
    ("OPERACION DE R", "Cobranza Facturas", "Efectivo", False),
    ("RECAUDACION", "Cobranza Facturas", "Efectivo", False),
    ("EFECTIVO", "Cobranza Facturas", "Efectivo", False),
    ("DEPOSITO", "Cobranza Facturas", "Efectivo", False),
    ("ATM", "Cobranza Facturas", "Efectivo", False),
    ("CREDIN", "Cobranza Facturas", "Transferencia", False),
    ("DNET", "Cobranza Facturas", "Transferencia", False),
    ("BANEL", "Cobranza Facturas", "Transferencia", False),
    ("TRANSF", "Cobranza Facturas", "Transferencia", False),
    ("TRF", "Cobranza Facturas", "Transferencia", False),
    ("COBRO DE PENDIENTES", "Otros", "", False),
    ("N/C RET", "Otros", "", False),           # devolución de una retención
    ("N/C AJ", "Otros", "", False),
    ("N/C DBCR", "Otros", "", False),
]
NOTAS = {
    "CANJE ZONAL": "cheque propio de $X M que sale por canje cada semana; el mismo día entra la plata desde otra cuenta propia",
    "TARJETA": "resumen de tarjeta de crédito corporativa: ¿qué se paga con ella? (proveedores, combustible...) preguntar",
    "PM/TOT": "pago del resumen de la tarjeta corporativa / AgroNación",
    "CHEQ.RECH": "cheque de un cliente que rebotó: se acreditó y se volvió a debitar",
    "CAM FED": "cheque de un cliente rechazado (cámara), después se debita",
    "ALTA PRESTAMO DOCUMENTOS": "descuento de cheques en Nación (el banco lo llama préstamo documentos; Tango: venta de valores + intereses)",
    "ALTA PRESTAMO": "préstamo nuevo acreditado: financiación, no cobranza",
    "NUMERO DE OPERACION": "depósito por número de operación: ¿cobranza? revisar",
    "CCERR": "cheque de cámara acreditado (circuito cerrado)",
    "DEUD. PUBLICA": "transferencia de un cliente (confirmado por administración el 18/09)",
    "EFECTIVO": "depósito en efectivo: ¿cobranza en efectivo o plata de la caja propia? revisar",
    "DEPOSITO": "depósito: ¿cobranza o plata de la caja propia? revisar",
    "ATM": "depósito en cajero: ¿cobranza o caja propia? revisar",
    "TR.NE": "viene de una cuenta de NAVAR en otro banco",
}


def clasificar(mov, cuit_propio):
    """-> (tipo, categoria, medio, interno, nota)."""
    c = _norm(mov["concepto"])
    v = mov["importe"]
    tipo = "Ingreso" if v > 0 else "Egreso"
    # Macro escribe "TRF MO CCDO DIST T - <CUIT de NAVAR>" en las transferencias a OTRO titular: el CUIT
    # es el de quien manda, no el de quien cobra ("DIST T" = distinto titular). Es un pago, no un pase.
    a_tercero = v < 0 and re.search(r'\bDIST T\b', c)
    if cuit_propio and not a_tercero and re.search(r'\b' + re.escape(cuit_propio) + r'\b', c.replace("-", "")):
        return (tipo, "Transferencia Interna", "Transferencia", True, "al/del CUIT propio (otra cuenta de NAVAR)")
    # "TRANSF <CUIT> FAC comisiones" es la comisión de un vendedor, no una comisión del banco: la
    # palabra sola la mandaba a gastos bancarios. Se la saca de esa regla y sigue como pago a proveedor.
    if v < 0 and "COMISION" in c and re.match(r'TRANSF \d{11}\b', c):
        return (tipo, "Proveedores MP y Logist.", "Transferencia", False, "proveedor a identificar")
    if re.fullmatch(r'\d{18,}', c) and v > 0:
        # Macro acredita la venta de valores (descuento de cheques) solo con el número de operación (administración, 18/09).
        return (tipo, "Descuento de Cheques", "Transferencia", False, "venta de valores Macro (descuento de cheques de clientes), según administración 18/09")
    for texto, cat, medio, interno in (REGLAS_INGRESO if v > 0 else REGLAS_EGRESO):
        if texto in c:
            nota = NOTAS.get(texto, "")
            if cat == "Proveedores MP y Logist.":
                cuit = re.search(r'\b(\d{11})\b', c)
                cuit = None if cuit and cuit.group(1) == cuit_propio else cuit
                nota = ("CUIT %s-%s-%s: proveedor a identificar" % (cuit.group(1)[:2], cuit.group(1)[2:10], cuit.group(1)[10:])
                        if cuit else "proveedor a identificar")
            return (tipo, cat, medio, interno, nota)
    return (tipo, "Otros", "", False, "sin regla: revisar")


# ================================================================== armado
def _ordenar_cronologico(movs):
    """Si la lista viene del más nuevo al más viejo, la da vuelta (en el lugar).
    Dentro de un mismo día se respeta el orden del archivo, invertido."""
    fechas = [m["fecha"] for m in movs]
    if len(fechas) > 1 and fechas != sorted(fechas) and fechas == sorted(fechas, reverse=True):
        movs.reverse()


def _cierre_por_cadena(movs):
    """Busca un único cierre al centavo; si faltan saldos no adivinamos el orden."""
    if not movs or any(m["saldo"] is None for m in movs):
        return None
    # Enteros en centavos evitan que una resta decimal rompa un enlace válido.
    saldos = [round(m["saldo"] * 100) for m in movs]
    partidas = {saldo - round(m["importe"] * 100) for saldo, m in zip(saldos, movs)}
    candidatos = [m for saldo, m in zip(saldos, movs) if saldo not in partidas]
    return candidatos[0]["saldo"] if len(candidatos) == 1 else None


def _digitos(cuenta):
    return re.sub(r"\D", "", str(cuenta or ""))


def saldos_de_pantalla(carpeta_banco):
    """Lo que el bot leyó en la pantalla del banco al bajar: [(cuenta, fecha de la bajada, saldo)].

    Sale del `_SALDOS_<Banco>_DD-MM.json` más nuevo de la carpeta del banco (lo escribe el núcleo de
    los bots). Bancos sin bot no tienen ese archivo: lista vacía.
    """
    import json
    mejor, fecha_mejor = None, None
    for ruta in glob.glob(os.path.join(carpeta_banco or "", "_SALDOS_*.json")):
        try:
            with io.open(ruta, encoding="utf-8") as f:
                datos = json.load(f)
            fecha = datetime.date.fromisoformat(str(datos.get("fecha"))[:10])
        except Exception:
            continue
        if fecha_mejor is None or fecha > fecha_mejor:
            mejor, fecha_mejor = datos, fecha
    if not mejor:
        return []
    return [(e.get("cuenta"), fecha_mejor, float(e["saldo_actual"])) for e in mejor.get("empresas") or []
            if isinstance(e.get("saldo_actual"), (int, float))]


def completar_con_pantalla(por_dia, pantallas):
    """Agrega a por_dia {(cuenta, fecha): saldo} el saldo de la pantalla del banco, si corresponde.

    El bot baja de madrugada: lo que muestra la pantalla es el cierre del día ANTERIOR a la bajada.
    Si coincide con el último saldo de los extractos (no hubo movimientos), ese saldo se repite en ese
    día. Si no coincide, no se agrega nada: faltan movimientos y sería un saldo sin respaldo.
    Devuelve ({(cuenta, fecha): observación}, [avisos para el resumen]).
    """
    obs, avisos = {}, []
    for cuenta_p, fecha_bajada, saldo_p in pantallas:
        claves = [k for k in por_dia if _digitos(k[0]) == _digitos(cuenta_p)]
        if not claves:
            continue
        cuenta, ultimo = max(claves, key=lambda k: k[1])
        cierre = fecha_bajada - datetime.timedelta(days=1)
        if cierre <= ultimo:
            continue
        if abs(saldo_p - por_dia[(cuenta, ultimo)]) < 0.5:
            por_dia[(cuenta, cierre)] = por_dia[(cuenta, ultimo)]
            obs[(cuenta, cierre)] = ("saldo de la pantalla del banco al bajar: sin movimientos desde el %s"
                                     % ultimo.strftime("%d/%m"))
        else:
            avisos.append("la pantalla del banco del %s dice %s y el último movimiento leído (%s) da %s: "
                          "puede faltar algún movimiento; no se usa el saldo de pantalla"
                          % (fecha_bajada.strftime("%d/%m"), _m(saldo_p), ultimo.strftime("%d/%m"),
                             _m(por_dia[(cuenta, ultimo)])))
    return obs, avisos


def procesar(carpeta, empresa="A"):
    bancos, cuit = [], None
    errores = []

    def leer(ruta, lector):
        # Cada archivo es independiente: si falla, no entra ninguna de sus filas.
        try:
            lectura = lector(ruta)
            if not lectura["movimientos"] and not lectura.get("saldos_por_dia"):
                raise ValueError("no se reconocieron movimientos ni saldos; revisar el formato o si el extracto está vacío")
            return lectura
        except Exception as e:
            errores.append({"archivo": os.path.relpath(ruta, carpeta).replace(os.sep, "/"),
                            "motivo": "%s: %s" % (type(e).__name__, e)})
            return None
    for clave, cfg in BANCOS.items():
        sub = os.path.join(carpeta, clave)
        if not os.path.isdir(sub):
            continue
        lecturas = []
        for ruta in sorted(glob.glob(os.path.join(sub, "*.pdf"))):
            lectura = leer(ruta, cfg["pdf"])
            if lectura is not None:
                lecturas.append(lectura)
        if cfg["planilla"]:
            for ruta in sorted(glob.glob(os.path.join(sub, "*.xls")) + glob.glob(os.path.join(sub, "*.xlsx"))):
                if os.path.basename(ruta).startswith(("para_pegar", "~$")):
                    continue
                lectura = leer(ruta, cfg["planilla"])
                if lectura is not None:
                    lecturas.append(lectura)
        for l in lecturas:
            cuit = cuit or l.get("cuit")
        bancos.append({"clave": clave, "nombre": cfg["nombre"], "lecturas": lecturas, "carpeta": sub})

    saldos, movs, resumen_bancos = [], [], []
    for b in bancos:
        vistos, propios = defaultdict(int), []
        # 1. PDF manda; después las planillas agregan lo que falta. Dos movimientos son
        # "el mismo" si coinciden cuenta, fecha e importe, pero se cuenta CUÁNTAS veces
        # aparece cada combinación: si el mismo día hay tres sueldos iguales, son tres
        # (antes se quedaba con uno solo y se perdían los otros dos).
        for l in sorted(b["lecturas"], key=lambda l: 0 if l["movimientos"] and l["movimientos"][0]["fuente"] == "pdf" else 1):
            # Los Excel del home banking (BBVA, Macro) vienen del más nuevo al más viejo.
            # Se dan vuelta para que "el último movimiento del día" sea el último de
            # verdad: si no, el saldo al cierre del día era el de la PRIMERA operación
            # (el 15/09 el Macro daba +$X M en vez de -$X M).
            _ordenar_cronologico(l["movimientos"])
            n_nuevos, en_esta = 0, defaultdict(int)
            for m in l["movimientos"]:
                k = (m["cuenta"], m["fecha"], round(m["importe"], 2))
                en_esta[k] += 1
                if en_esta[k] <= vistos[k]:
                    continue
                propios.append(dict(m, banco=b["nombre"]))
                n_nuevos += 1
            for k, n in en_esta.items():
                vistos[k] = max(vistos[k], n)
            l["nuevos"] = n_nuevos
        propios.sort(key=lambda m: (m["cuenta"], m["fecha"]))
        # 2. Saldo por cuenta y día: el último saldo de cada día, de lo que tenga saldo.
        por_dia = {}
        for m in propios:
            if m["saldo"] is not None:
                por_dia[(m["cuenta"], m["fecha"])] = m["saldo"]
        # Reunimos todos los archivos antes de buscar el cierre: el último archivo
        # puede traer solo la mañana. Si la cadena es dudosa queda el saldo de siempre.
        movimientos_por_dia = defaultdict(list)
        for m in propios:
            movimientos_por_dia[(m["cuenta"], m["fecha"])].append(m)
        for clave, movimientos in movimientos_por_dia.items():
            cierre = _cierre_por_cadena(movimientos)
            if cierre is not None:
                por_dia[clave] = cierre
        cantidades = {}
        for l in b["lecturas"]:
            # Una bajada más completa del día manda sobre una de la mañana,
            # aunque el nombre la haga leer primero. En empate gana la última.
            movimientos_del_dia = defaultdict(int)
            for m in l["movimientos"]:
                movimientos_del_dia[(m["cuenta"], m["fecha"])] += 1
            for f, s in (l.get("saldos_por_dia") or {}).items():
                clave = (l["cuenta"], f)
                cantidad = movimientos_del_dia[clave]
                if cantidad >= cantidades.get(clave, -1):
                    por_dia[clave] = s
                    cantidades[clave] = cantidad
        # 3. Una cuenta sin movimientos no tiene que parecer atrasada (tarea 59): si el saldo que el
        # bot leyó en la pantalla del banco al bajar coincide con el último saldo de los extractos,
        # ese saldo vale también para el cierre del día anterior a la bajada.
        obs_pantalla, avisos = completar_con_pantalla(por_dia, saldos_de_pantalla(b.get("carpeta")))
        for (cta, f), s in sorted(por_dia.items()):
            saldos.append({"banco": b["nombre"], "cuenta": cta, "fecha": f, "saldo": s,
                           "origen": "Extracto %s" % b["nombre"],
                           "obs": obs_pantalla.get((cta, f), "saldo contable al cierre del día")})
        movs += propios
        resumen_bancos.append({"banco": b["nombre"], "lecturas": b["lecturas"], "n": len(propios), "avisos": avisos,
                               "ultimos": {cta: (f, s) for (cta, f), s in sorted(por_dia.items())}})
    for s in SALDOS_MANUALES:
        saldos.append(dict(s))
    saldos.sort(key=lambda s: (s["banco"], s["cuenta"], s["fecha"]))
    movs.sort(key=lambda m: (m["fecha"], m["banco"], m["cuenta"]))

    filas, por_cat, marcas = [], defaultdict(lambda: [0, 0.0]), []
    for i, m in enumerate(movs, 1):
        tipo, cat, medio, interno, nota = clasificar(m, cuit)
        obs = "Extracto %s · %s%s" % (m["banco"], m["fuente"].upper(), (" · " + nota) if nota else "")
        if interno:
            obs = "INTERNO (no es ingreso ni gasto) · " + obs
        filas.append(OrderedDict([
            ("ID", i), ("Fecha", m["fecha"]), ("Empresa", empresa), ("Tipo", tipo), ("Categoria", cat),
            ("Concepto / Detalle", m["concepto"]), ("Importe", m["importe"]), ("Medio de Pago", medio),
            ("Banco / Cuenta", "%s %s" % (m["banco"], m["cuenta"])), ("Origen", "Extracto %s" % m["banco"]),
            ("Estado", "Real"), ("Referencia", m.get("ref")), ("Semana (lunes)", None), ("Observaciones", obs),
        ]))
        marcas.append((m, tipo, interno))
    # Primero los pases entre cuentas propias: su otra pata no es una cobranza ni un pago a proveedor.
    pases_internos.marcar(filas)
    # Comisiones a vendedores: la lista está en Drive, al lado de la carpeta de bancos (lector/comisiones.py).
    raiz = os.path.dirname(os.path.abspath(carpeta))
    vendedores = comisiones.cargar_vendedores(raiz)
    desde = min((m["fecha"] for m in movs), default=None)
    comisiones.marcar_banco(filas, vendedores, comisiones.pagos_de_banco(raiz, vendedores, desde))
    for fila, (m, tipo, interno) in zip(filas, marcas):
        interno = interno or fila["Categoria"] == pases_internos.INTERNA
        por_cat[(m["banco"], tipo, fila["Categoria"], interno)][0] += 1
        por_cat[(m["banco"], tipo, fila["Categoria"], interno)][1] += m["importe"]
    return {"errores": errores, "leidos": sum(len(b["lecturas"]) for b in bancos),
            "cuit": cuit, "bancos": resumen_bancos, "saldos": saldos, "movimientos": filas, "por_cat": por_cat}


def escribir_para_pegar(res, carpeta, hoy, empresa="A"):
    ruta = os.path.join(carpeta, "para_pegar_bancos_%s.xlsx" % hoy.isoformat())
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("Saldos Bancarios")
    ws.append(ENC_SALDOS)
    for s in res["saldos"]:
        ws.append([s["fecha"], s["banco"], empresa, s["cuenta"], round(s["saldo"], 2), s["origen"], s["obs"]])
    ws2 = wb.create_sheet("Movimientos")
    ws2.append(ENC_MOV)
    for x in res["movimientos"]:
        ws2.append([None if c in COLS_CON_FORMULA else x.get(c) for c in ENC_MOV])
    for w in (ws, ws2):
        for fila in w.iter_rows(min_row=2):
            for c in fila:
                if isinstance(c.value, datetime.date):
                    c.number_format = "DD/MM/YYYY"
    wb.save(ruta)
    return ruta


def escribir_sheet_con_extractos(res, sheet_original, hoy, empresa="A"):
    """Copia del Cashflow con los extractos cargados. En Movimientos y Saldos
    Bancarios se borran las filas que ya venían de extractos (Origen dice
    Extracto / Captura) y se agregan las nuevas. Las columnas con fórmula no se tocan."""
    base, ext = os.path.splitext(sheet_original)
    destino = "%s (con bancos %s)%s" % (base.split(" (con ")[0], hoy.isoformat(), ext)
    wb = openpyxl.load_workbook(sheet_original)

    def _volcar(nombre, filas, es_nuestro, con_varios=False):
        ws = wb[nombre]
        enc = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
        idx_origen = next((i for i, e in enumerate(enc) if e.lower().startswith("origen")), None)
        idx_banco = next((i for i, e in enumerate(enc) if e.lower().startswith("banco")), None)
        idx_empresa = next((i for i, e in enumerate(enc) if e.lower().startswith("empresa")), None)
        escribibles = [(j, e) for j, e in enumerate(enc, start=1) if e and e not in COLS_CON_FORMULA]
        vivas, ultima = [], 1
        for i, f in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if f[1] in (None, ""):
                continue
            ultima = i
            if idx_origen is not None and (nuestro_o_varios(f, idx_origen, idx_banco, idx_empresa) if con_varios
                                           else es_nuestro(f[idx_origen])):
                continue
            vivas.append(f)
        for i in range(2, ultima + 1):
            for j, _ in escribibles:
                ws.cell(row=i, column=j).value = None
        fila = 2
        for f in vivas:
            for j, _ in escribibles:
                ws.cell(row=fila, column=j).value = f[j - 1]
            fila += 1
        for x in filas:
            for j, e in escribibles:
                v = x.get(e)
                c = ws.cell(row=fila, column=j)
                c.value = v
                if isinstance(v, datetime.date):
                    c.number_format = "DD/MM/YYYY"
            fila += 1
        if enc and enc[0] == "ID":
            for i in range(2, fila):
                ws.cell(row=i, column=1).value = i - 1
        return len(vivas), len(filas)

    nuestro = lambda o: any(t in str(o or "").upper() for t in ("EXTRACTO", "CAPTURA", "HOME BANKING"))
    # En Saldos Bancarios tambien se va la fila manual "(varios)" de la empresa que ahora
    # tiene bancos de verdad: era "bancos + efectivo del cash viejo" y pisaria el dato real.
    empresas_con_bancos = {empresa}

    def nuestro_o_varios(fila, idx_origen, idx_banco, idx_empresa):
        if nuestro(fila[idx_origen]):
            return True
        return (idx_banco is not None and "VARIOS" in str(fila[idx_banco] or "").upper()
                and str(fila[idx_empresa] or "").strip().upper() in empresas_con_bancos)
    saldos = [OrderedDict([("Fecha", s["fecha"]), ("Banco", s["banco"]), ("Empresa", empresa),
                           ("Cuenta / Nro", s["cuenta"]), ("Saldo (caja real, sin cheques)", round(s["saldo"], 2)),
                           ("Origen", s["origen"]), ("Observaciones", s["obs"])]) for s in res["saldos"]]
    r1 = _volcar("Saldos Bancarios", saldos, nuestro, con_varios=True)
    r2 = _volcar("Movimientos", res["movimientos"], nuestro)
    wb.save(destino)
    return destino, {"Saldos Bancarios": r1, "Movimientos": r2}


def resumen(res, ruta_pegar, hoy):
    L = ["# Extractos → Cashflow · %s" % hoy.strftime("%d/%m/%Y"), ""]
    L.append("CUIT de la empresa: **%s**" % (res["cuit"] or "?"))
    L.append("")
    L.append("Archivos leídos: %d; salteados: %d." % (res["leidos"], len(res["errores"])))
    for error in res["errores"]:
        L.append("- no pude leer %s: %s" % (error["archivo"], error["motivo"]))
    L.append("")
    L.append("## Por banco")
    total_hoy = 0.0
    for b in res["bancos"]:
        L.append("### %s · %d movimientos" % (b["banco"], b["n"]))
        for l in b["lecturas"]:
            L.append("- `%s` · cuenta %s · %d movimientos (%d nuevos)%s"
                     % (l["archivo"], l["cuenta"], len(l["movimientos"]), l.get("nuevos", 0),
                        (" · " + l["nota"]) if l.get("nota") else ""))
        for aviso in b.get("avisos") or []:
            L.append("- " + aviso)
        for cta, (f, s) in b["ultimos"].items():
            L.append("- **último saldo %s: %s** (%s)" % (cta, _m(s), f.strftime("%d/%m/%Y")))
            total_hoy += s
        L.append("")
    for s in SALDOS_MANUALES:
        L.append("### %s (manual)\n- %s: **%s** (%s) · %s\n" % (s["banco"], s["cuenta"], _m(s["saldo"]), s["fecha"].strftime("%d/%m/%Y"), s["obs"]))
        total_hoy += s["saldo"]
    L.append("**Posición en cuentas corrientes, sumando el último saldo de cada cuenta: %s**" % _m(total_hoy))
    L.append("")
    L.append("## Movimientos por banco y categoría (%d en total)" % len(res["movimientos"]))
    for (banco, tipo, cat, interno), (n, tot) in sorted(res["por_cat"].items(), key=lambda kv: (kv[0][0], kv[1][1])):
        L.append("- %s · %s · %s%s: %d por %s" % (banco, tipo, cat, " (interno)" if interno else "", n, _m(tot)))
    sin_regla = [x for x in res["movimientos"] if "sin regla" in x["Observaciones"]]
    if sin_regla:
        L.append("")
        L.append("## Sin regla (quedaron en 'Otros', revisar) · %d" % len(sin_regla))
        for x in sin_regla[:25]:
            L.append("- %s %s · %s · %s" % (x["Fecha"].strftime("%d/%m"), x["Banco / Cuenta"], x["Concepto / Detalle"][:60], _m(x["Importe"])))
    L.append("")
    L.append("## Archivo generado")
    L.append("- `%s`: solapas Saldos Bancarios y Movimientos, para pegar en el Cashflow (Semana (lunes) va vacía: es fórmula)." % ruta_pegar)
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Extractos de los bancos -> listas del Cashflow")
    ap.add_argument("--carpeta", required=True, help="carpeta con una subcarpeta por banco (bbva, galicia, macro, corrientes...)")
    ap.add_argument("--cliente", required=True)
    ap.add_argument("--empresa", default="A")
    ap.add_argument("--hoy", default=None)
    ap.add_argument("--sheet", default=None, help="copia del Cashflow (.xlsx) a la que agregarle estas filas")
    a = ap.parse_args()
    hoy = datetime.date.fromisoformat(a.hoy) if a.hoy else datetime.date.today()
    res = procesar(a.carpeta, a.empresa)
    if not res["leidos"]:
        txt = resumen(res, "no generado (ningún archivo legible)", hoy)
        with io.open(os.path.join(a.carpeta, "resumen_bancos_%s.md" % hoy.isoformat()), "w", encoding="utf-8") as f:
            f.write(txt + "\n")
        print(txt)
        for error in res["errores"]:
            print("no pude leer %(archivo)s: %(motivo)s" % error, file=sys.stderr)
        raise RuntimeError("no se pudo leer ningún archivo; no se genera una publicación vacía")
    ruta = escribir_para_pegar(res, a.carpeta, hoy, a.empresa)
    txt = resumen(res, ruta, hoy)
    if a.sheet:
        destino, cuantas = escribir_sheet_con_extractos(res, a.sheet, hoy, a.empresa)
        txt += "\n- copia del Cashflow con los bancos: `%s` (%s)" % (
            destino, "; ".join("%s: %d de otros + %d nuevas" % (k, v[0], v[1]) for k, v in cuantas.items()))
    with io.open(os.path.join(a.carpeta, "resumen_bancos_%s.md" % hoy.isoformat()), "w", encoding="utf-8") as f:
        f.write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
