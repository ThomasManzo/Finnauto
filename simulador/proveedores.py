# -*- coding: utf-8 -*-
"""
simulador.proveedores — la decisión que se toma todas las semanas.

EL CAMBIO DE PREGUNTA
---------------------
Todo el motor anterior contestaba "¿me alcanza la plata?" y marcaba un día
crítico cuando la caja caía debajo de un mínimo. Thomas explicó que esa no es la
decisión que se toma:

    "La decisión que más se repite: ¿cuánto le pago a las droguerías que le debo?"

    "Si no le pagás, nada. Después de x tiempo te bloquean la compra, pero solés
     tener entre 1 y 2 o 3 semanas de tolerancia."

    "Se puede hacer, siempre y cuando nos atrasemos con las droguerías y
     corramos el riesgo de que nos bloqueen."

O sea que quedarse corto NO es un fallo: es una decisión de a quién estirar. El
límite real no es la caja mínima, es **cuánto atraso aguanta cada proveedor
antes de cortarte la compra**.

Y esto no es de farmacias. Es el patrón de cualquier PyME que se financia con
sus proveedores porque las líneas bancarias están agotadas — que es exactamente
el caso acá:

    "A los dueños les gusta más apalancarse con proveedores que con el banco."

QUÉ MODELA
----------
  · lo que vence por proveedor y por semana
  · cuánto atraso YA hay acumulado con cada uno
  · cuánta tolerancia le queda antes del bloqueo
  · qué pasa con la caja y con el atraso según a quién se le pague

QUÉ NO MODELA TODAVÍA
---------------------
La plata que baja deuda sin tocar la caja: cheques endosados, notas de crédito
de obras sociales y compensaciones. Está declarado en el catálogo pero el
exportador todavía marca todos los cobros como efecto 'caja'. Cuando ese dato
exista, entra acá sin cambiar la estructura: es un pago más, con otro origen.

Uso:
    python simulador/proveedores.py --contrato c.json --cliente maga
    python simulador/proveedores.py --contrato c.json --cliente maga --unidad SPEEDMED
"""

import io
import os
import sys
import json
import argparse
import datetime
from collections import defaultdict

BASE_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_REPO not in sys.path:
    sys.path.insert(0, BASE_REPO)

from simulador.semana import _m

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]


def cargar_proveedores(cliente):
    """Tolerancia y relación comercial de cada proveedor. Sale del catálogo."""
    ruta = os.path.join(BASE_REPO, "clientes", cliente, "catalogo.json")
    with io.open(ruta, encoding="utf-8") as f:
        cat = json.load(f)
    out = {}
    for p in cat.get("proveedores", {}).get("valores", []):
        out[p["id"].upper()] = p
    return out


# Como se escribe el mismo proveedor en cada planilla.
#
# ERROR REAL (06/09/2026): en la vista del grupo, DDS aparecia DOS VECES --
# "Drogueria del Sud (DDS)" desde la planilla de Speed y "Dds" desde la de MAGA.
# Son el mismo proveedor y hay que sumarlos, porque la tolerancia es de la
# relacion comercial, no de la planilla donde se cargo.
#
# Thomas: "a quien pagar no tiene sentido si lo mezclas como grupo porque
# pusiste dos veces dds".
#
# Vive en codigo y no en el catalogo del cliente a proposito: son variantes de
# escritura, no informacion de negocio. Si aparece una variante nueva se agrega
# una linea, y el motor avisa cuando no reconoce un rotulo.
ALIAS = {
    "DDS": "DROG.DEL SUD",
    "DROG.DEL SUD": "DROG.DEL SUD",
    "DROGUERIA DEL SUD": "DROG.DEL SUD",
    "DEL SUD": "DROG.DEL SUD",
    "SUIZO": "SUIZO",
    "COFALOZA": "COFALOZA",
    "COFA": "COFALOZA",
}


def _match(contraparte, proveedores):
    """De 'SUIZO ARGENTINA S.A. (00282)' o de 'Dds' a la misma ficha.

    Se prueba primero por alias, que es lo que unifica las dos formas de
    escribir la misma droguería, y despues por contencion.
    """
    c = " ".join((contraparte or "").upper().split())
    for k in sorted(ALIAS, key=len, reverse=True):
        if c == k or c.startswith(k + " ") or (" " + k + " ") in (" " + c + " "):
            pid = ALIAS[k]
            return pid, proveedores.get(pid, {})
    for pid, p in proveedores.items():
        if pid in c or c.startswith(pid.split()[0]):
            return pid, p
    return None, None


def deuda_por_proveedor(contrato, proveedores, unidad=None, hoy=None):
    """Agrupa la deuda por proveedor, separando lo vencido de lo que viene."""
    hoy = (hoy or datetime.date.today()).isoformat()
    agg = defaultdict(lambda: {"vencido": [], "futuro": [], "credito": 0.0,
                               "sin_ficha": False})

    for x in contrato.get("deuda_droguerias", []):
        if x.get("intercompany"):
            continue
        if unidad and (x.get("unidad") or "") != unidad:
            continue
        imp = float(x.get("importe") or 0)
        cp = x.get("contraparte") or "?"

        # Las NCR y la refinanciación no son una factura con tolerancia: van
        # aparte. Meterlas en el reparto semanal daría un consejo equivocado.
        if x.get("es_credito") or imp < 0:
            pid, _ = _match(cp, proveedores)
            agg[pid or cp]["credito"] += abs(imp)
            continue
        if "REFINANC" in cp.upper():
            agg["REFINANCIACION"]["futuro" if x["fecha"] >= hoy else "vencido"].append(x)
            agg["REFINANCIACION"]["sin_ficha"] = True
            continue

        pid, p = _match(cp, proveedores)
        clave = pid or cp
        if p is None:
            agg[clave]["sin_ficha"] = True
        agg[clave]["vencido" if x["fecha"] < hoy else "futuro"].append(x)

    return agg


# Un resto viejo y chico no puede definir el atraso de todo un proveedor.
#
# ERROR REAL (06/09/2026). El tablero decia que con Cofaloza habia 5,1 semanas
# de atraso. Thomas: "es mentira, estas atrasado 1 semana nada mas".
#
# Tenia razon. Los vencidos de Cofaloza eran:
#
#     31/07      $X     <- un resto del 0,4% del total
#     28/08    $X
#     04/09    $X
#
# El motor medía desde el más viejo, así que ese resto de $X M --
# probablemente una diferencia de imputación que nadie va a reclamar --
# arrastraba el atraso de $X M enteros. Y el atraso es lo que decide a quién
# se le paga primero: un número inflado manda a pagarle al proveedor
# equivocado.
#
# La regla nueva: se ignoran los restos que no llegan al UMBRAL del total
# vencido con ese proveedor. No se borran de la deuda -- se siguen debiendo y
# se siguen mostrando -- pero no definen la antigüedad.
UMBRAL_RESTO = 0.05      # 5% del vencido con ese proveedor



def _por_fecha(filas):
    """Agrupa los vencidos por fecha de resumen: es como los ve el proveedor."""
    agg = defaultdict(float)
    for x in filas:
        agg[x["fecha"]] += float(x.get("importe") or 0)
    return [{"fecha": f, "monto": v} for f, v in sorted(agg.items())]


def semanas_de_atraso(filas_vencidas, hoy):
    """Hace cuánto que hay deuda que importa sin pagar.

    Devuelve (semanas, fecha_del_resumen, ignorados) para poder mostrar SIEMPRE
    de qué resumen sale el número. Un atraso sin su fecha no se puede discutir,
    y el que lo mira no tiene forma de darse cuenta de que está mal.
    """
    if not filas_vencidas:
        return 0.0, None, []
    total = sum(abs(float(x.get("importe") or 0)) for x in filas_vencidas)
    piso = total * UMBRAL_RESTO
    materiales = [x for x in filas_vencidas
                  if abs(float(x.get("importe") or 0)) >= piso]
    ignorados = [x for x in filas_vencidas if x not in materiales]
    if not materiales:
        materiales = filas_vencidas
        ignorados = []
    mas_vieja = min(x["fecha"] for x in materiales)
    dias = (hoy - datetime.date.fromisoformat(mas_vieja)).days
    return max(0.0, dias / 7.0), mas_vieja, ignorados


def analizar(contrato, proveedores, caja, unidad=None, hoy=None, dias=21):
    hoy = hoy or datetime.date.today()
    agg = deuda_por_proveedor(contrato, proveedores, unidad, hoy)
    hasta = hoy + datetime.timedelta(days=dias - 1)      # hoy es el día 1, igual que en la proyección

    out = []
    for clave, d in agg.items():
        p = proveedores.get(clave, {})
        tol = p.get("tolerancia_semanas")
        atraso, desde_resumen, ignorados = semanas_de_atraso(d["vencido"], hoy)
        vence_pronto = [x for x in d["futuro"] if x["fecha"] <= hasta.isoformat()]
        out.append({
            "proveedor": clave,
            "nombre": p.get("nombre", clave),
            "vencido": sum(float(x["importe"]) for x in d["vencido"]),
            "por_vencer": sum(float(x["importe"]) for x in vence_pronto),
            "credito": d["credito"],
            "atraso_semanas": atraso,
            # De QUE resumen sale el atraso. Sin esto el numero no se puede
            # discutir, y fue justamente lo que dejo pasar el error de Cofaloza.
            "atraso_desde": desde_resumen,
            "restos_ignorados": [{"fecha": x["fecha"],
                                  "importe": float(x["importe"])} for x in ignorados],
            # Cada monto vencido es un RESUMEN con su fecha. Thomas: "aclaremos
            # que resumen suman esas deudas, ejemplo el resumen que vencio el
            # viernes 4/9".
            # UN RESUMEN POR FECHA, no una fila por planilla.
            #
            # DDS aparecia dos veces con el mismo dia porque la deuda estaba
            # cargada en las dos planillas (Speed y MAGA). Para el proveedor es
            # un solo resumen: hay que sumarlas.
            "resumenes": _por_fecha(d["vencido"]),
            "tolerancia": tol,
            "margen": (tol - atraso) if tol is not None else None,
            "vence_dia": p.get("vence"),
            "compensa": p.get("compensa"),
            "sin_ficha": d["sin_ficha"],
            "proximos": sorted(vence_pronto, key=lambda x: x["fecha"])[:6],
        })
    # PRIMERO EL MAS ATRASADO.
    #
    # Antes se ordenaba por "margen" (tolerancia menos atraso). Thomas lo saco:
    # "no pongamos esa tolerancia, no ordenemos por tolerancia, ordenemos por
    # atraso". Tiene sentido -- la tolerancia es una estimacion nuestra y el
    # atraso es un hecho, y ordenar por una estimacion escondia el hecho.
    return sorted(out, key=lambda x: (-x["atraso_semanas"], -x["vencido"]))


def cobros_de_la_semana(contrato, unidad, hoy, dias):
    """Lo que se espera cobrar en la ventana, y que se puede usar para pagar.

    Thomas: "podes tener un cobro al dia siguiente y con ese cobro decidir no
    pagarle a las droguerias y te financias con eso". Sin esto, el motor diria
    "no alcanza" con la caja de hoy y estaria mintiendo: la plata llega dentro
    de la misma semana.

    Solo cuenta lo que tiene efecto CAJA. Un cheque endosado o una nota de
    credito bajan deuda pero no sirven para pagarle a otro.
    """
    hasta = (hoy + datetime.timedelta(days=dias - 1)).isoformat()
    h = hoy.isoformat()
    total, detalle = 0.0, defaultdict(float)
    for x in contrato.get("cobros_previstos", []):
        f = x.get("fecha")
        if not f or f < h or f > hasta:
            continue
        if x.get("interno"):
            continue
        if (x.get("efecto") or "caja") != "caja":
            continue
        if unidad and (x.get("unidad") or "") != unidad:
            continue
        v = float(x.get("importe") or 0)
        total += v
        detalle[x.get("concepto") or "?"] += v
    return total, dict(detalle)


def escenarios(analisis, caja):
    """Qué pasa con la caja según a quién se le pague.

    No propone UNA respuesta: muestra las opciones con su costo. Quién decide es
    el que se come el bloqueo, no el programa.
    """
    conTol = [a for a in analisis if a["tolerancia"] is not None]
    total = sum(a["vencido"] + a["por_vencer"] for a in conTol)
    out = [{"nombre": "Pagar todo lo que vence",
            "paga": total, "caja_queda": caja - total,
            "atrasos": [(a["proveedor"], 0.0) for a in conTol]}]

    # Pagar solo a los que están al límite es la jugada real: se cubre a quien
    # está por cortar y se estira al que todavía aguanta.
    urgentes = [a for a in conTol if a["margen"] is not None and a["margen"] <= 1]
    if urgentes and len(urgentes) < len(conTol):
        monto = sum(a["vencido"] + a["por_vencer"] for a in urgentes)
        atrasos = []
        for a in conTol:
            atrasos.append((a["proveedor"],
                            0.0 if a in urgentes else a["atraso_semanas"] + 1))
        out.append({"nombre": "Pagar solo a los que están al límite",
                    "paga": monto, "caja_queda": caja - monto, "atrasos": atrasos})

    out.append({"nombre": "No pagar nada esta semana",
                "paga": 0.0, "caja_queda": caja,
                "atrasos": [(a["proveedor"], a["atraso_semanas"] + 1) for a in conTol]})
    return out



def obligaciones_rigidas(contrato, cat_tipos, unidad, hoy, dias):
    """Lo que NO se puede mover: cheques a pagar, sueldos, impuestos.

    Thomas fue tajante con esto: "un cheque no puede rebotar, no es un escenario
    que se permite" y "nunca quedarte sin la plata suficiente para cubrir al
    otro dia los cheques".

    Por eso lo rigido se resta ANTES de repartir entre droguerias: es piso, no
    una opcion mas del reparto.
    """
    hasta = (hoy + datetime.timedelta(days=dias - 1)).isoformat()
    h = hoy.isoformat()
    total, detalle = 0.0, defaultdict(float)
    for m in contrato.get("movimientos", []):
        f = m.get("fecha")
        if not f or f < h or f > hasta:
            continue
        tipo = (m.get("tipo") or "").upper().strip()
        info = cat_tipos.get(tipo)
        if not info or info.get("interno"):
            continue
        if info.get("tolerancia") != 0:      # solo lo que no se puede correr
            continue
        v = abs(float(m.get("importe") or 0))
        total += v
        detalle[info.get("nombre") or tipo] += v
    return total, dict(detalle)


def cheques_endosables(contrato, hoy, dias):
    """Los cheques de la cartera que vencen en la ventana.

    No son un ingreso: son una OPCION. Al llegar la fecha se decide depositar
    (entra plata) o endosar (baja deuda con una drogueria). El estado que trae
    la planilla es lo esperado, no lo decidido.
    """
    hasta = (hoy + datetime.timedelta(days=dias - 1)).isoformat()
    h = hoy.isoformat()
    out = []
    for c in contrato.get("cartera_cheques", []):
        f = c.get("fecha")
        if not f or f < h or f > hasta:
            continue
        # LO QUE DECIDE ES LA FECHA, NO EL ESTADO.
        #
        # Thomas lo aclaro dos veces y la segunda me corrigio: "recibido es que
        # ingresan y se hacen caja; depositado no es un estado, al menos no en
        # el ultimo tiempo; solo se toma recibido como depositado y endosado
        # como endosado".
        #
        #     RECIBIDO  -> entro a la caja        (= DEPOSITADO, ya en desuso)
        #     ENDOSADO  -> bajo deuda
        #
        # Y antes habia dicho: "una vez que llega la fecha de cobro se toma la
        # decision de endosar o depositar". O sea que el estado es lo que PASO,
        # y solo se sabe cuando llega la fecha. Un cheque con fecha futura
        # todavia no se decidio, tenga el estado que tenga cargado: ESE es el
        # que sirve de palanca.
        est = (c.get("estado") or "").strip().upper()
        if est in ("ANULADO",):
            continue
        out.append(c)
    return sorted(out, key=lambda x: (x["fecha"], -abs(float(x.get("importe") or 0))))


def consejo(analisis, caja, cobros, rigido, cheques):
    """El consejo concreto, con la forma que pidio Thomas:

        "Che, tenes x cantidad de deuda; con la caja que tenes cubris las
         obligaciones; el cheque que tiene fecha de pago en 2 dias podes
         endosarlo a x drogueria y dejas la deuda en x monto."

    O sea: primero se asegura lo rigido, y recien despues se usa lo que sobra --
    incluyendo los cheques como palanca -- contra el proveedor mas urgente.
    """
    conTol = [a for a in analisis if a["tolerancia"] is not None]
    deuda = sum(a["vencido"] + a["por_vencer"] for a in conTol)
    disponible = caja + cobros
    libre = disponible - rigido

    pasos = []
    if rigido > 0:
        pasos.append({
            "tipo": "rigido",
            "ok": libre >= 0,
            "texto": ("Con %s de caja mas %s que cobras, cubris las obligaciones "
                      "que no se pueden mover (%s) y te quedan %s."
                      % (_m(caja), _m(cobros), _m(rigido), _m(libre)))
                     if libre >= 0 else
                     ("OJO: entre caja y cobros juntas %s, y lo que NO se puede "
                      "mover suma %s. Faltan %s ANTES de pensar en droguerias."
                      % (_m(disponible), _m(rigido), _m(-libre))),
        })

    # Se endosa contra el proveedor con menos margen: es el que puede cortar.
    #
    # OJO: los endosos son ACUMULATIVOS, no alternativas. La primera version
    # calculaba cada cheque contra la misma deuda base, como si hubiera que
    # elegir uno. Se endosan todos y la deuda baja por la suma.
    urgente = conTol[0] if conTol else None
    if urgente and cheques:
        destino = urgente["proveedor"]
        deuda_u = urgente["vencido"] + urgente["por_vencer"]
        total_ch = sum(abs(float(c.get("importe") or 0)) for c in cheques)
        queda = max(0.0, deuda_u - total_ch)

        detalle = ", ".join("%s el %s" % (_m(abs(float(c.get("importe") or 0))),
                                          c["fecha"][8:10] + "/" + c["fecha"][5:7])
                            for c in cheques[:4])
        if len(cheques) > 4:
            detalle += " y %d mas" % (len(cheques) - 4)

        pasos.append({
            "tipo": "endoso",
            "cheques": cheques,
            "total": total_ch,
            "destino": destino,
            "texto": ("Tenes %d cheque(s) en cartera por %s que vencen en la "
                      "ventana (%s). Si los endosas a %s no entra un peso a la "
                      "caja, pero la deuda con ellos pasa de %s a %s."
                      % (len(cheques), _m(total_ch), detalle, destino,
                         _m(deuda_u), _m(queda))),
        })
        # La otra cara: si en vez de endosarlos se depositan, es plata.
        pasos.append({
            "tipo": "alternativa",
            "texto": ("La otra opcion con esos mismos cheques es depositarlos: "
                      "ahi si entran %s a la caja, pero la deuda con %s queda "
                      "igual en %s." % (_m(total_ch), destino, _m(deuda_u))),
        })

    return {"deuda_total": deuda, "disponible": disponible, "rigido": rigido,
            "libre": libre, "pasos": pasos, "urgente": urgente}


def imprimir_consejo(c, rig_detalle):
    L = 78
    print("\n" + "=" * L)
    print("  EL CONSEJO")
    print("=" * L)
    print("  Debes %s a droguerias en la ventana.\n" % _m(c["deuda_total"]))
    for p in c["pasos"]:
        linea = "   . "
        for palabra in p["texto"].split():
            if len(linea) + len(palabra) + 1 > L - 2:
                print(linea)
                linea = "     "
            linea += palabra + " "
        print(linea.rstrip())
    if rig_detalle:
        print("\n  Lo que no se puede mover:")
        for k, v in sorted(rig_detalle.items(), key=lambda kv: -kv[1])[:6]:
            print("     %-30s %s" % (k[:30], _m(v)))
    if not any(p["tipo"] == "endoso" for p in c["pasos"]):
        print("\n  (No hay cheques en cartera venciendo en la ventana, o la solapa")
        print("   'Cartera de CH' todavia no se esta exportando.)")


# ------------------------------------------------------------------ salida
def imprimir(analisis, esc, caja, unidad, hoy, cobros=0.0, detalle=None, dias=7):
    detalle = detalle or {}
    L = 78
    print("=" * L)
    print("  A QUIEN LE PAGO ESTA SEMANA%s" % ("  ·  " + unidad if unidad else ""))
    print("  %s %s" % (DIAS[hoy.weekday()], hoy.strftime("%d/%m/%Y")))
    print("=" * L)
    print("  Caja hoy          : %s" % _m(caja))
    if cobros:
        print("  Cobras en %2d dias : %s" % (dias, _m(cobros)))
        print("  " + "-" * 44)
        print("  DISPONIBLE        : %s" % _m(caja + cobros))
        top = sorted(detalle.items(), key=lambda kv: -kv[1])[:4]
        print("  (%s)" % ", ".join("%s %s" % (k[:20], _m(v)) for k, v in top))
    print("")

    print("  %-16s %14s %14s %8s %9s" % ("PROVEEDOR", "VENCIDO", "POR VENCER",
                                         "ATRASO", "MARGEN"))
    print("  " + "-" * (L - 4))
    for a in analisis:
        if a["tolerancia"] is None:
            continue
        marca = ""
        if a["margen"] is not None and a["margen"] <= 0:
            marca = "  <-- YA PUEDE CORTARTE"
        elif a["margen"] is not None and a["margen"] <= 1:
            marca = "  <-- al limite"
        print("  %-16s %14s %14s %6.1f sem %5.1f sem%s" % (
            a["proveedor"][:16], _m(a["vencido"]), _m(a["por_vencer"]),
            a["atraso_semanas"], a["margen"], marca))
        if a["vence_dia"]:
            det = "vence los %s" % a["vence_dia"]
            if a["compensa"]:
                det += "  ·  compensa: %s" % a["compensa"]
            print("  %-16s %s" % ("", det))
        if a["credito"]:
            print("  %-16s tiene %s en notas de credito a favor"
                  % ("", _m(a["credito"])))

    # Los que solo aparecen por una nota de credito no son deuda: no van en la
    # lista de "fuera del reparto", que es para obligaciones reales.
    aparte = [a for a in analisis if a["tolerancia"] is None
              and (a["vencido"] or a["por_vencer"])]
    if aparte:
        print("\n  FUERA DEL REPARTO SEMANAL")
        for a in aparte:
            print("   . %-16s %14s   (no es una factura con tolerancia)"
                  % (a["proveedor"][:16], _m(a["vencido"] + a["por_vencer"])))

    print("\n" + "=" * L)
    print("  LAS OPCIONES")
    print("=" * L)
    for e in esc:
        falta = e["caja_queda"] < 0
        print("\n  %s" % e["nombre"].upper())
        print("     pagas %s   ->   te queda %s%s" % (
            _m(e["paga"]), _m(e["caja_queda"]),
            "   (NO ALCANZA)" if falta else ""))
        peor = [(p, s) for p, s in e["atrasos"] if s > 0]
        if not peor:
            print("     nadie queda atrasado")
        else:
            for p, s in sorted(peor, key=lambda x: -x[1]):
                a = [x for x in analisis if x["proveedor"] == p][0]
                riesgo = ""
                if a["tolerancia"] is not None and s >= a["tolerancia"]:
                    riesgo = "  <-- pasa la tolerancia"
                print("     %-16s queda en %.1f semanas de atraso%s" % (p, s, riesgo))

    print("\n  Ninguna de estas opciones es 'la correcta': tienen costos distintos.")
    print("  El que decide es el que se come el bloqueo.")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="A quien pagarle esta semana")
    ap.add_argument("--contrato", required=True)
    ap.add_argument("--cliente", default="maga")
    ap.add_argument("--unidad", help="MAGA o SPEEDMED (si no, las dos juntas)")
    ap.add_argument("--caja", type=float)
    ap.add_argument("--hoy", help="aaaa-mm-dd, para simular otro dia")
    ap.add_argument("--dias", type=int, default=21)
    args = ap.parse_args()

    with io.open(args.contrato, encoding="utf-8") as f:
        contrato = json.load(f)

    caja = args.caja
    if caja is None:
        por_u = contrato.get("caja_por_unidad") or {}
        caja = float(por_u.get(args.unidad) if args.unidad and por_u.get(args.unidad)
                     else contrato.get("caja_hoy") or 0)

    hoy = datetime.date.fromisoformat(args.hoy) if args.hoy else datetime.date.today()
    prov = cargar_proveedores(args.cliente)
    an = analizar(contrato, prov, caja, args.unidad, hoy, args.dias)
    cobros, detalle = cobros_de_la_semana(contrato, args.unidad, hoy, args.dias)
    disponible = caja + cobros
    imprimir(an, escenarios(an, disponible), caja, args.unidad, hoy,
             cobros, detalle, args.dias)

    from simulador.semana import cargar_catalogo
    cat = cargar_catalogo(args.cliente)
    rigido, rig_det = obligaciones_rigidas(contrato, cat["tipos"], args.unidad,
                                           hoy, args.dias)
    chs = cheques_endosables(contrato, hoy, args.dias)
    imprimir_consejo(consejo(an, caja, cobros, rigido, chs), rig_det)


if __name__ == "__main__":
    main()
