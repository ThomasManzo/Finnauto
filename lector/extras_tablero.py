# -*- coding: utf-8 -*-
"""
lector/extras_tablero — dos datos que el tablero necesita y la planilla no tiene (tarea 165).

    demora_cobranza    cuántos días después del vencimiento entra la plata, en cada empresa
    extractos_hasta    hasta qué día se sabe qué pasó en cada cuenta de banco

DE DÓNDE SALEN
    La demora, de comparar las fotos diarias de Tango (lector/plazos_cobranza.py). Lo de los bancos, de la misma
    cuenta que usa el mail del miércoles (lector/cruce_mail.cobertura): un extracto sin movimientos nuevos no es
    un extracto viejo.

SI ALGO FALLA
    El tablero sale igual. Para la demora se usa la última que se pudo calcular, si tiene menos de 15 días; si no
    hay, las facturas quedan en su vencimiento y la pantalla lo dice. Nunca se inventa un número.
"""

import argparse
import datetime
import glob
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dashboard.datos import clave_cuenta
from lector import cruce_mail, fotos_tango, plazos_cobranza

VENTANA = 90             # días de cobranzas que se promedian
MINIMO = 20              # con menos facturas cobradas no hay promedio que valga
VIGENCIA = 15            # días que sirve la última demora calculada
CAJAS = {"A": ["CAJA CONTADO"], "AA": ["CAJA DIRECTORIO", "CAJA CONTADO"]}


def demora_de(filas, hoy):
    """De las facturas cobradas en la ventana: días promedio entre el vencimiento y la plata, pesados por importe."""
    desde = hoy - datetime.timedelta(days=VENTANA - 1)      # hoy es el día 1 de los 90
    filas = [f for f in filas if f["pactado"] is not None and desde <= f["cobro"] <= hoy]
    facturas = len({f["factura"] for f in filas})        # una factura cobrada en tres pagos es una, no tres
    if facturas < MINIMO:
        return None
    pactado, real = plazos_cobranza.promedio(filas, "pactado"), plazos_cobranza.promedio(filas, "real")
    # Si pagaran antes de tiempo no se adelanta nada: se deja en el vencimiento.
    return {"dias": max(0, int(round(real - pactado))), "pactado": round(pactado, 1), "real": round(real, 1), "facturas": facturas}


def demora_cobranza(drive, hoy, cache=None, empresas=("A", "AA")):
    salida = {}
    # Un poco más que la ventana, para tener la foto de antes de la primera cobranza.
    desde = hoy - datetime.timedelta(days=VENTANA + 5)
    for e in empresas:
        def fotos(carpeta, consulta, leer):
            rutas = fotos_tango.listar(os.path.join(drive, carpeta), e, consulta)
            return {d: leer(r) for d, r in rutas.items() if desde <= d <= hoy}
        r = plazos_cobranza.calcular(
            fotos("Cuentas a cobrar", "cobranzas", lambda r: fotos_tango.pendientes(r, cache)),
            fotos("Tesoreria %s detalle" % e, "tesoreria detalle", lambda r: fotos_tango.tesoreria(r, CAJAS[e], cache)),
            fotos("Cheques", "cheques terceros", lambda r: fotos_tango.cheques(r, cache)), {})
        d = demora_de(r["filas"], hoy)
        if d:
            salida[e] = d
    if not salida:
        raise ValueError("no hay cobranzas suficientes para calcular la demora")
    return {"fecha": hoy.isoformat(), "ventana": VENTANA, "empresas": salida}


def extractos_hasta(drive, saldos, hoy):
    """{"BANCO número de cuenta": última fecha que se sabe}. `saldos` son los del contrato."""
    planillas = sorted(glob.glob(os.path.join(drive, "_para la Sheet", "para_pegar_bancos_*.xlsx")))
    if not planillas:
        raise ValueError("no encuentro la planilla de bancos del lector")
    cuentas = {}
    for s in saldos:
        if s.get("cuenta") and not s.get("es_caja") and s.get("fecha"):
            cuentas[clave_cuenta(s)] = datetime.date.fromisoformat(s["fecha"])
    hasta = dict(cuentas)
    for p in planillas[-VIGENCIA:]:        # cada planilla trae los archivos leídos ese día: se mira más de una
        hasta = cruce_mail.cobertura(drive, p, list(cuentas), hasta, hoy)
    return {c: f.isoformat() for c, f in hasta.items() if f}


def usar_guardada(contrato, hoy, trabajo):
    """La última demora que se pudo calcular, si todavía sirve."""
    try:
        with io.open(os.path.join(trabajo, "demora_cobranza.json"), encoding="utf-8") as f:
            vieja = json.load(f)
        if 0 <= (hoy - datetime.date.fromisoformat(vieja["fecha"])).days <= VIGENCIA:
            contrato["demora_cobranza"] = vieja
    except (OSError, ValueError, KeyError):
        pass


def agregar(contrato, drive, hoy, trabajo, cache=None):
    """Suma los dos datos al contrato. Devuelve los avisos de lo que no se pudo."""
    avisos, guardada = [], os.path.join(trabajo, "demora_cobranza.json")
    try:
        contrato["demora_cobranza"] = demora_cobranza(drive, hoy, cache)
        with io.open(guardada, "w", encoding="utf-8") as f:
            json.dump(contrato["demora_cobranza"], f)
    except Exception as e:
        avisos.append("días reales de cobranza: %s" % e)
        usar_guardada(contrato, hoy, trabajo)
    try:
        contrato["extractos_hasta"] = extractos_hasta(drive, contrato.get("saldos") or [], hoy)
    except Exception as e:
        avisos.append("fecha de los extractos: %s" % e)
    return avisos


def main(argv=None):
    """Aparte del tablero, en su propio programa: así armar_tablero.py lo puede cortar si se cuelga."""
    ap = argparse.ArgumentParser()
    for x in ("contrato", "drive", "hoy", "trabajo", "cache"):
        ap.add_argument("--" + x, required=True)
    a = ap.parse_args(argv)
    with io.open(a.contrato, encoding="utf-8") as f:
        c = json.load(f)
    for x in agregar(c, a.drive, datetime.date.fromisoformat(a.hoy), a.trabajo, a.cache):
        print("aviso: %s" % x)
    with io.open(a.contrato + ".parte", "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False)
    os.replace(a.contrato + ".parte", a.contrato)


if __name__ == "__main__":
    main()
