# -*- coding: utf-8 -*-
"""
lector/fotos_tango — las bajadas diarias de Tango, leídas como una serie de fotos.

PARA QUÉ (tarea 161)
    Cada mañana queda en Drive una foto entera de cada consulta. Mirando una sola se sabe cómo están las
    cosas hoy; comparando dos seguidas se sabe qué se cargó en el medio, aunque lo hayan cargado con fecha
    vieja. De eso viven el cierre de caja (lector/cierre_caja.py) y los días de cobranza
    (lector/plazos_cobranza.py).

LA MEMORIA EN DISCO
    Abrir cien Excel tarda minutos. Lo que se lee de cada foto se guarda en un .json chico (carpeta
    `cache`, que va en .run y no se versiona). Si el archivo cambió, se vuelve a leer.
"""

import datetime
import json
import os
import re
import warnings

import openpyxl

from lector.cajas import _es_de, _fecha, _norm, _num

VERSION = 2            # subirlo si cambia lo que se guarda de cada foto


def listar(carpeta, empresa, consulta):
    """{fecha de la foto: ruta} de los archivos "<empresa> <consulta> AAAA-MM-DD.xlsx"."""
    patron = re.compile(r"^%s %s (\d{4}-\d{2}-\d{2})\.xlsx$" % (re.escape(empresa), re.escape(consulta)))
    fotos = {}
    for nombre in sorted(os.listdir(carpeta)):
        m = patron.match(nombre)
        if m:
            fotos[datetime.date.fromisoformat(m.group(1))] = os.path.join(carpeta, nombre)
    return fotos


def leer_filas(ruta):
    """Los renglones de la primera solapa como dicts, por encabezado."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        ws.reset_dimensions()              # los exports manuales de Tango declaran mal su tamaño
        filas = ws.iter_rows(values_only=True)
        enc = [str(c or "").strip() for c in next(filas, ())]
        # Los renglones pueden venir más cortos que el encabezado: lo que falta va vacío.
        return [dict(zip(enc, tuple(r) + (None,) * (len(enc) - len(r)))) for r in filas if any(v is not None for v in r)]
    finally:
        wb.close()


def _con_cache(ruta, cache, clase, armar):
    if not cache:
        return armar()
    st = os.stat(ruta)
    firma = [VERSION, st.st_size, int(st.st_mtime)]
    destino = os.path.join(cache, "%s · %s.json" % (os.path.basename(ruta), clase))
    try:
        with open(destino, encoding="utf-8") as f:
            guardado = json.load(f)
        if guardado["firma"] == firma:
            return guardado["datos"]
    except (OSError, ValueError, KeyError):
        pass
    datos = armar()
    os.makedirs(cache, exist_ok=True)
    with open(destino + ".parte", "w", encoding="utf-8") as f:
        json.dump({"firma": firma, "datos": datos}, f, ensure_ascii=False)
    os.replace(destino + ".parte", destino)
    return datos


def tesoreria(ruta, cuentas_de_caja, cache=None):
    """De un "Detalle de comprobantes" de tesorería:
        desde      la primera fecha que trae (la bajada es una ventana que se corre todos los días)
        ultimo     el número interno más alto: Tango los da en orden de carga
        caja       los renglones de las cuentas de efectivo, con signo (entra +, sale −)
        recibos    por cobranza: cliente, fecha, total y cuánto entró en cheques
    None si a la foto le faltan columnas (las primeras de octubre no traían la fecha del movimiento)."""
    def armar():
        filas = leer_filas(ruta)
        if not filas or not {"Fecha", "Desc. cuenta", "Nro. interno", "Debe (cte) (renglón)", "Haber (cte) (renglón)"} <= set(filas[0]):
            return None
        caja, recibos, fechas, ultimo = [], {}, [], 0
        for r in filas:
            fecha, interno = _fecha(r["Fecha"]), int(_num(r["Nro. interno"]))
            if not fecha:
                continue
            fechas.append(fecha.isoformat())
            ultimo = max(ultimo, interno)
            debe, haber = _num(r["Debe (cte) (renglón)"]), _num(r["Haber (cte) (renglón)"])
            tipo, comprobante = str(r.get("Cód. comprobante") or "").strip(), str(r.get("Comprobante") or "").strip()
            quien = str(r.get("Razón social (encab.)") or r.get("Proveedor (encab.)") or "").strip()
            if _es_de(r["Desc. cuenta"], cuentas_de_caja):
                caja.append({"fecha": fecha.isoformat(), "tipo": tipo, "comprobante": comprobante, "interno": interno,
                             "renglon": int(_num(r.get("Renglón"))), "importe": round(debe - haber, 2),
                             "quien": quien, "leyenda": str(r.get("Leyenda") or "").strip()})
            if tipo == "REC" and debe:
                x = recibos.setdefault(str(interno), {"fecha": fecha.isoformat(), "cliente": _norm(quien),
                                                      "comprobante": comprobante, "total": 0, "cheques": 0})
                x["total"] = round(x["total"] + debe, 2)
                if _norm(r["Desc. cuenta"]).startswith("VALORES A DEPOSITAR"):
                    x["cheques"] = round(x["cheques"] + debe, 2)
        return {"desde": min(fechas), "ultimo": ultimo, "caja": caja, "recibos": recibos}
    return _con_cache(ruta, cache, "tesoreria", armar)


def pendientes(ruta, cache=None):
    """De una foto de "cobranzas": lo que falta cobrar de cada comprobante. {clave: {...}}"""
    def armar():
        d = {}
        for r in leer_filas(ruta):
            emision, vence = _fecha(r.get("Fecha de emisión")), _fecha(r.get("Fecha de vencimiento"))
            clave = "%s %s" % (str(r.get("Tipo comprobante") or "").strip(), str(r.get("Nro. comprobante") or "").strip())
            if not clave.strip():
                continue
            x = d.setdefault(clave, {"codigo": str(r.get("Cód. cliente") or "").strip(), "cliente": _norm(r.get("Razón social")),
                                     "emision": emision.isoformat() if emision else "", "vence": "", "pendiente": 0})
            # Una factura en cuotas trae un renglón por vencimiento: vale el último.
            x["vence"] = max(x["vence"], vence.isoformat() if vence else "")
            x["pendiente"] = round(x["pendiente"] + _num(r.get("Importe Pendiente (CTE)")), 2)
        return d
    return _con_cache(ruta, cache, "pendientes", armar)


def cheques(ruta, cache=None):
    """De una foto de "cheques terceros": los que estaban en cartera. {id: {cliente, fecha, importe}}"""
    def armar():
        d = {}
        for r in leer_filas(ruta):
            fecha = _fecha(r.get("Fecha del cheque"))
            if fecha and _num(r.get("Importe (CTE)")):
                # El número de Tango identifica al cheque; las primeras fotos no lo traían.
                d[str(r.get("ID_SBA14") or "%s-%s-%s" % (r.get("Nro. de cheque"), fecha, _num(r["Importe (CTE)"])))] = {
                    "codigo": str(r.get("Cód. cliente") or "").strip(), "fecha": fecha.isoformat(),
                    "importe": _num(r.get("Importe (CTE)"))}
        return d
    return _con_cache(ruta, cache, "cheques", armar)
