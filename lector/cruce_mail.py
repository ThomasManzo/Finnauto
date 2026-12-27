# -*- coding: utf-8 -*-
"""
lector/cruce_mail — los datos del mail NUEVO de los miércoles (tarea 160).

PARA QUÉ
    El mail viejo listaba hasta 15 movimientos, repetía errores que la administración ya había
    contestado y pedía cargar anulaciones que se cancelan entre sí. El nuevo es un resumen (qué hacer,
    un semáforo por banco, esta semana contra la anterior y las barras de las últimas semanas) y deja
    la lista de movimientos en el Excel.
    Acá se calcula solo lo que cambia. El cruce es el de siempre (lector/cruce_semanal.py) y lo viejo
    se sigue escribiendo igual: qué mail sale lo decide un interruptor en Apps Script (avisos_nuevos.gs).

LAS REGLAS
    1. ANULACIONES: dos movimientos sin par de la misma cuenta, por el mismo importe con signo
       contrario, a 5 días o menos, donde uno dice que es una anulación o una reversa y comparten el
       CUIT o algo del texto. Sin esa evidencia queda en la lista para cargar. No hay que cargarlos. No se esconden: van a una solapa propia del Excel.
    2. ERRORES YA CONTESTADOS: los comprobantes anotados en Cruce/errores_contestados.json (en Drive,
       porque son datos del cliente) no se vuelven a avisar. Formato:
         [{"comprobante": "0000000000123/0", "nota": "contestado el dd/mm"}]
       Tampoco se avisa un comprobante con fecha imposible si su reversión lo canceló en Tango.
    3. HASTA DÓNDE LLEGA EL EXTRACTO: no es lo mismo que el último movimiento. Una cuenta quieta está al
       día si el banco se miró. Se toma lo más nuevo entre el último movimiento, el saldo que el bot leyó
       en la pantalla y la fecha que dice el nombre del archivo.
    4. GASTOS DE LOS BANCOS: no se cuentan por renglón, porque la administración los carga juntos una vez
       por mes. Se compara el total del mes con esa carga (lector/gastos_banco.py).
    5. SEMANAS ANTERIORES: se recalculan desde los Excel ya guardados, con la misma regla 1. Si no, se
       compararía una cuenta con anulaciones contra otra sin ellas.
"""

import datetime
import glob
import io
import json
import os
import re

import openpyxl

from lector import cruce as cz
from lector import gastos_banco

ANULA = re.compile(r"\b(ANUL|REVERS|CONTRAAS)")
# Palabras que aparecen en cualquier movimiento: compartirlas no prueba que sean la misma operación.
COMUNES = {"DEBITO", "CREDITO", "DEB", "CRED", "TRANSFERENCIA", "TRANSF", "TRF", "INMED", "PROVEED", "PROVEEDORES", "PAGO", "PAGOS", "COBRO",
           "CUENTA", "CTA", "CUOTA", "BCO", "BANCO", "CBU", "CUIT", "DEL", "LOS", "LAS", "POR", "CON", "SRL", "AUT", "AUTOMATICO"}
DIAS_ANULACION = 5
SEMANAS = 6                 # cuántas barras muestra el mail, contando esta semana
CONTESTADOS = "errores_contestados.json"


def nombre_corto(cuenta):
    """'Banco 0001234-5 678-9' → 'Banco ··6789': alcanza para reconocer la cuenta y no la expone."""
    banco, _, numero = cuenta.partition(" ")
    digitos = re.sub(r"\D", "", numero)
    return "%s ··%s" % (banco, digitos[-4:]) if digitos else banco


def _pistas(texto):
    """Lo que distingue a una operación: nombres, números largos y "CUOTA 7"."""
    t = cz._norm(texto)
    palabras = {p for p in re.findall(r"[A-ZÑ]{3,}|\d{5,}", t) if p not in COMUNES and not ANULA.match(p)}
    return palabras | {"CUOTA %d" % int(n) for n in re.findall(r"CUOTA\D{0,3}(\d+)", t)}


def _misma_operacion(a, b):
    """¿Hay evidencia de que uno anula al otro, además del importe? El mismo CUIT o algo en común en el texto."""
    pa, pb = _pistas(a["texto"]), _pistas(b["texto"])
    # Primero lo que las distingue: el mismo banco o proveedor (mismo CUIT) cobra muchas cuotas del mismo importe.
    cuotas = lambda p: {x for x in p if x.startswith("CUOTA ")}
    prestamo = lambda x: set(re.findall(r"PRESTAMO\D{0,6}(\d+)", cz._norm(x["texto"])))
    for x, y in ((cuotas(pa), cuotas(pb)), (prestamo(a), prestamo(b))):
        if x and y and x != y:
            return False
    if a.get("cuit") and b.get("cuit"):
        return a["cuit"] == b["cuit"]
    return bool(pa & pb)


def anulaciones(movimientos):
    """Posiciones de los movimientos que se cancelan de a dos. Cada uno: {cuenta, fecha, c, texto}."""
    usados = set()
    for i, a in enumerate(movimientos):
        if i in usados or not ANULA.search(cz._norm(a["texto"])):
            continue
        pares = [j for j, o in enumerate(movimientos) if j != i and j not in usados
                 and o["cuenta"] == a["cuenta"] and o["c"] == -a["c"] and _misma_operacion(a, o)
                 and abs((o["fecha"] - a["fecha"]).days) <= DIAS_ANULACION]
        if pares:
            # la anulación da vuelta algo que pasó antes: primero se busca para atrás
            j = min(pares, key=lambda j: (movimientos[j]["fecha"] > a["fecha"],
                                          abs((movimientos[j]["fecha"] - a["fecha"]).days), j))
            usados.update({i, j})
    return usados


def leer_contestados(carpeta):
    """Comprobantes que la administración ya contestó. Sin archivo no hay ninguno; roto, se avisa."""
    ruta = os.path.join(carpeta, CONTESTADOS)
    if not os.path.isfile(ruta):
        return set()
    with io.open(ruta, encoding="utf-8") as f:
        return {str(x["comprobante"]).strip() for x in json.load(f)}


def errores_nuevos(informes, contestados, nombre_banco, plata):
    """Los posibles errores de carga que todavía nadie contestó."""
    imposibles = {}
    for inf in informes:
        for r in inf["revisar"]:
            if r["lado"] == "Tango" and r["motivo"].startswith("fecha imposible"):
                imposibles[(r["tipo"], r["comprobante"], r["c"])] = r
    lista = list(imposibles.values())
    cancelados = set()
    for r in lista:
        if r["tipo"] != "REV" or id(r) in cancelados:
            continue
        par = next((o for o in lista if o["tipo"] != "REV" and id(o) not in cancelados
                    and o["cod"] == r["cod"] and o["c"] == -r["c"]), None)
        if par:
            cancelados.update({id(r), id(par)})
    textos = ["En Tango, %s %s por %s: %s" % (r["tipo"], r["comprobante"], plata(r["c"]), r["motivo"].strip())
              for r in lista if id(r) not in cancelados and r["comprobante"].strip() not in contestados]
    for inf in informes:
        for b in inf["solo_banco"]:
            pista = b.get("pista") or ""
            if "tipeo" in pista and not any(c in pista for c in contestados):
                textos.append("%s · %s · el banco movió %s; %s" % (
                    b["fecha"].strftime("%d/%m"), nombre_corto(nombre_banco(b["cuenta"])), plata(b["c"]), pista))
    return textos


def _fecha_del_nombre(nombre, tope):
    """La última fecha que dice el nombre de un extracto, sin pasar de `tope`. None si no dice."""
    iso = re.findall(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", nombre)
    if iso:
        anios, mes, dia = [int(iso[-1][0])], int(iso[-1][1]), int(iso[-1][2])
    else:
        # "16.12", "16.12.26" o "16-12-2026". En "16.12.1" el 1 es el número de archivo, no un año.
        sueltas = re.findall(r"(?<!\d)(\d{1,2})[.-](\d{1,2})(?:[.-](20\d{2}|[2-9]\d)(?!\d))?(?!\d)", nombre)
        if not sueltas:
            return None
        dia, mes, anio = int(sueltas[-1][0]), int(sueltas[-1][1]), sueltas[-1][2]
        # Si dice el año, es ese. Si no, "28.12" visto en enero es del año pasado.
        anios = [int(anio) % 100 + 2000] if anio else [tope.year, tope.year - 1]
    for a in anios:
        try:
            f = datetime.date(a, mes, dia)
        except ValueError:
            return None
        if f <= tope:
            return f
    return None


def cobertura(drive, sheet, cuentas, ultimo_movimiento, hoy):
    """Hasta qué día se sabe qué pasó en cada cuenta (regla 3). {cuenta: fecha o None}."""
    hasta = {c: ultimo_movimiento.get(c) for c in cuentas}
    numero = {c: re.sub(r"\D", "", c.partition(" ")[2]) for c in cuentas}

    limpio = lambda x: " ".join(cz._norm(x).replace("_", " ").split())

    def subir(num, fecha, banco=None):
        num = re.sub(r"\D", "", str(num or ""))
        suyas = [c for c in cuentas if num and numero[c] == num and (banco is None or limpio(c).startswith(limpio(banco)))]
        # El mismo número en dos bancos y sin saber de cuál es: no se le pone la fecha a ninguna.
        if len(suyas) == 1 and fecha <= hoy and (hasta[suyas[0]] is None or fecha > hasta[suyas[0]]):
            hasta[suyas[0]] = fecha

    wb = openpyxl.load_workbook(sheet, read_only=True, data_only=True)
    if "Saldos Bancarios" in wb.sheetnames:
        filas = wb["Saldos Bancarios"].iter_rows(values_only=True)
        enc = [str(x or "").strip() for x in next(filas, ())]
        if "Fecha" in enc and "Cuenta / Nro" in enc:
            i, j, k = enc.index("Fecha"), enc.index("Cuenta / Nro"), enc.index("Banco") if "Banco" in enc else None
            for r in filas:
                f = cz._fecha(r[i])
                if f:
                    subir(r[j], f, r[k] if k is not None else None)
    wb.close()
    # El resumen del lector dice qué cuenta trae cada archivo: "- `archivo` · cuenta 123 · ..."
    resumen = sheet.replace("para_pegar_bancos_", "resumen_bancos_").replace(".xlsx", ".md")
    if os.path.isfile(resumen):
        with io.open(resumen, encoding="utf-8") as f:
            banco = None
            for linea in f:
                titulo = re.match(r"### (.+?) · \d+ movimientos", linea)      # de qué banco son los archivos que siguen
                if linea.startswith("#"):
                    banco = titulo.group(1) if titulo else None
                m = re.match(r"- `([^`]+)` · cuenta (.+?) · ", linea)
                fecha = _fecha_del_nombre(os.path.splitext(m.group(1))[0], hoy) if m else None
                if fecha:
                    subir(m.group(2), fecha, banco)
    return hasta


def semanas_anteriores(carpeta, hoy):
    """Lo que faltaba cargar en cada cruce de miércoles ya guardado (los más nuevos, de viejo a nuevo)."""
    salida = []
    for ruta in sorted(glob.glob(os.path.join(carpeta, "Cruce banco-Tango ????-??-??.xlsx")), reverse=True):
        fecha = datetime.date.fromisoformat(os.path.basename(ruta)[-15:-5])
        ruta_json = os.path.join(carpeta, "cruce_semanal_%s.json" % fecha.isoformat())
        if fecha >= hoy or fecha.weekday() != 2 or not os.path.isfile(ruta_json):
            continue
        with io.open(ruta_json, encoding="utf-8") as f:
            datos = json.load(f)
        if not datos.get("control_ok"):
            continue
        wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
        filas = wb["Falta cargar en Tango"].iter_rows(values_only=True)
        enc = list(next(filas))
        col = {k: next(i for i, e in enumerate(enc) if str(e or "").startswith(k))
               for k in ("Fecha", "Banco", "Concepto", "Importe")}
        cuit = next((i for i, e in enumerate(enc) if str(e or "").strip() == "CUIT"), None)     # con la misma regla que el cruce de hoy
        movs = [{"fecha": cz._fecha(r[col["Fecha"]]), "cuenta": r[col["Banco"]], "texto": str(r[col["Concepto"]] or ""),
                 "c": cz._centavos(r[col["Importe"]]), "cuit": re.sub(r"\D", "", str(r[cuit] or "")) if cuit is not None else ""}
                for r in filas if r[col["Fecha"]]]
        wb.close()
        fuera = anulaciones(movs)
        quedan = [m for i, m in enumerate(movs) if i not in fuera]
        salida.append(_semana(fecha, quedan, datos["meses"]))
        if len(salida) == SEMANAS - 1:
            break
    return salida[::-1]


def _semana(fecha, falta, meses):
    return {"fecha": fecha.isoformat(), "cantidad": len(falta),
            "importe": round(sum(abs(b["c"]) for b in falta) / 100.0, 2),
            "meses": meses}


def armar(d, drive, carpeta, meses, nombre_banco, plata):
    """(d para el Excel nuevo, datos para el mail nuevo). `d` es lo que devuelve cruce_semanal.armar."""
    # Se busca en todo lo que no cruzó, sin el límite de días: si no, una anulación de ayer dejaría
    # suelto al movimiento que dio vuelta.
    sueltos = [b for inf in d["informes"] for b in inf["solo_banco"]]
    fuera = {id(sueltos[i]) for i in anulaciones(sueltos)}
    falta = [b for b in d["falta"] if id(b) not in fuera]
    anuladas = sorted((b for b in sueltos if id(b) in fuera), key=lambda b: (b["fecha"], abs(b["c"])))
    errores = errores_nuevos(d["informes"], leer_contestados(carpeta), nombre_banco, plata)
    hasta = cobertura(drive, d["sheet"], list(d["cuentas"]), d["ultimo_movimiento"], d["hoy"])

    bancos = []
    for cuenta in d["cuentas"]:
        propias = [b for b in falta if b["cuenta"] == cuenta]
        bancos.append({"banco": nombre_corto(nombre_banco(cuenta)),
                       "hasta": hasta[cuenta].isoformat() if hasta[cuenta] else None,
                       "dias": (d["hoy"] - hasta[cuenta]).days if hasta[cuenta] else None,
                       "cantidad": len(propias), "importe": round(sum(abs(b["c"]) for b in propias) / 100.0, 2)})
    actual = _semana(d["hoy"], falta, meses)
    # Los gastos no se cuentan por renglón: se cargan juntos una vez por mes (lector/gastos_banco.py).
    gastos, revisar = gastos_banco.en_palabras(gastos_banco.comparar(d["detalle"], d["hoy"], hasta), plata)
    # El Excel dice hasta dónde llega cada extracto igual que el mail, no la fecha del último movimiento.
    hojas = [dict(b, extracto_hasta=hasta[c].isoformat() if hasta[c] else None, dias_sin_extracto=(d["hoy"] - hasta[c]).days if hasta[c] else None)
             for b, c in zip(d["bancos"], d["cuentas"])]
    excel = dict(d, bancos=hojas, falta=falta, anuladas=anuladas, errores=[{"texto": t} for t in errores],
                 detalle=[x for x in d["detalle"] if x.get("id") not in fuera])
    return excel, {"bancos": bancos, "semanas": semanas_anteriores(carpeta, d["hoy"]) + [actual],
                   "errores": errores, "anuladas": len(anuladas), "gastos": gastos, "gastos_revisar": revisar}
