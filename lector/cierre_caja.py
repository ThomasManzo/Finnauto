# -*- coding: utf-8 -*-
"""
lector/cierre_caja — el cierre de caja de cada día: lo que informa la administración contra Tango.

PARA QUÉ (tarea 161)
    La administración pasa por mensaje cuánto efectivo contó, el saldo de las dos cajas según Tango y el
    sobrante. Nadie controlaba la cuenta. Esto la rehace todos los días: saca de Tango el saldo de cada caja,
    lo compara con lo informado, calcula el sobrante y muestra cómo viene cambiando.

LAS DOS CAJAS SE MIRAN JUNTAS
    A paga con plata de AA sin registrar el pase, así que la caja de A da negativa en Tango y la de AA, inflada.
    El efectivo es uno solo:   sobrante = efectivo contado − (caja AA + caja A según Tango).

EL SALDO DE TANGO
    La bajada diaria trae movimientos, no saldos, y solo los últimos 180 días. El saldo se arma así:
      - se encadenan las fotos: saldo de hoy = saldo de ayer + lo que cambió entre las dos fotos. Así entra
        también lo que cargan hoy con fecha vieja, y no importa que la ventana se corra;
      - falta el punto de partida. Sale de los saldos que informó la administración: la diferencia entre lo
        informado y la cadena tiene que ser siempre la misma. Se usa la que más se repite, y se dice cuántas
        veces coincidió. Con menos de dos coincidencias no se calcula nada.

EL SEMÁFORO (de cada cierre)
    verde     la cuenta está bien y el sobrante cambió hasta CAMBIO_VERDE contra el cierre anterior;
    amarillo  cambió hasta CAMBIO_AMARILLO, o lo que escribieron no coincide con la cuenta o con Tango;
    rojo      cambió más que eso, o falta plata.
    Un sobrante que no se mueve es un arrastre viejo: el que hay que explicar es el que cambia.
"""

import datetime
from collections import Counter

from lector import fotos_tango
from lector.cajas import _fecha, _norm, _num

CAMBIO_VERDE = 20000
CAMBIO_AMARILLO = 100000
TOLERANCIA = 1                 # pesos: centavos de redondeo entre lo informado y Tango
MINIMO_COINCIDENCIAS = 2
EMPRESAS = ("AA", "A")


def leer_informados(ruta):
    """La planilla donde se anota lo que pasa la administración: una fila por cierre. Vacío = no lo informó."""
    cierres = []
    for r in fotos_tango.leer_filas(ruta):
        r = {_norm(k): v for k, v in r.items()}
        fecha = _fecha(r.get("FECHA"))
        if not fecha:
            continue
        def n(columna):
            v = r.get(columna)
            return None if v is None or str(v).strip() == "" else round(_num(v), 2)
        cierres.append({"fecha": fecha, "hora": str(r.get("HORA") or "").strip()[:5], "quien": str(r.get("QUIEN") or "").strip(),
                        "contado": n("EFECTIVO CONTADO"), "AA": n("CAJA AA SEGUN TANGO"), "A": n("CAJA A SEGUN TANGO"),
                        "sobrante": n("SOBRANTE INFORMADO"), "nota": str(r.get("NOTA") or "").strip()})
    return sorted(cierres, key=lambda c: (c["fecha"], c["hora"]))


def _clave(m):
    return (m["fecha"], m["interno"], m["renglon"], m["comprobante"], m["importe"])


def encadenar(fotos):
    """fotos: {fecha: foto de fotos_tango.tesoreria}. Devuelve {fecha: (saldo sin punto de partida, cargados)}."""
    cadena, anterior, saldo = {}, None, 0
    for dia in sorted(d for d in fotos if fotos[d]):
        foto = fotos[dia]
        hoy = Counter(_clave(m) for m in foto["caja"])
        if anterior is None:
            saldo, nuevos = sum(m["importe"] for m in foto["caja"]), []
        else:
            # Solo se compara lo que las dos fotos traen: lo más viejo se cae de la ventana, no se borró.
            desde = max(foto["desde"], anterior["desde"])
            antes = Counter(_clave(m) for m in anterior["caja"])
            entran = Counter({k: n for k, n in (hoy - antes).items() if k[0] >= desde})
            salen = Counter({k: n for k, n in (antes - hoy).items() if k[0] >= desde})
            saldo += sum(k[4] * n for k, n in entran.items()) - sum(k[4] * n for k, n in salen.items())
            nuevos = [dict(m, borrado=False) for m in foto["caja"] if _clave(m) in entran] + \
                     [dict(m, borrado=True) for m in anterior["caja"] if _clave(m) in salen]
        cadena[dia] = (round(saldo, 2), nuevos)
        anterior = foto
    return cadena


def _al_cierre(fotos, cadena, dia):
    """El saldo al terminar `dia`: el de la primera foto posterior, sin lo que tiene fecha después de `dia`."""
    foto = next((d for d in sorted(cadena) if d > dia), None)
    if not foto:
        return None
    return round(cadena[foto][0] - sum(m["importe"] for m in fotos[foto]["caja"] if m["fecha"] > dia.isoformat()), 2)


def punto_de_partida(cierres, fotos, cadena, empresa):
    """(lo que hay que sumarle a la cadena, cuántos cierres informados coinciden, cuántos se pudieron comparar)"""
    diferencias = []
    for c in cierres:
        tango = _al_cierre(fotos, cadena, c["fecha"])
        if c[empresa] is not None and tango is not None:
            diferencias.append(round(c[empresa] - tango, 2))
    if not diferencias:
        return None, 0, 0
    votos = {d: sum(abs(x - d) <= TOLERANCIA for x in diferencias) for d in diferencias}
    # Entre las que juntan más coincidencias gana la que se repite exacta.
    mejor = max(diferencias, key=lambda d: (votos[d], diferencias.count(d)))
    return (mejor if votos[mejor] >= MINIMO_COINCIDENCIAS else None), votos[mejor], len(diferencias)


def controlar(cierres, fotos):
    """fotos: {"A": {fecha: foto}, "AA": {...}}"""
    cadena = {e: encadenar(fotos[e]) for e in EMPRESAS}
    base, control = {}, {}
    for e in EMPRESAS:
        base[e], bien, total = punto_de_partida(cierres, fotos[e], cadena[e], e)
        control[e] = {"coinciden": bien, "comparados": total}
        if base[e] is None:
            raise ValueError("no hay dos cierres informados que coincidan con Tango en la caja %s: no se puede armar el saldo" % e)

    def tango(dia):
        s = {e: _al_cierre(fotos[e], cadena[e], dia) for e in EMPRESAS}
        return None if any(v is None for v in s.values()) else {e: round(s[e] + base[e], 2) for e in EMPRESAS}

    filas, previo = [], None
    for c in cierres:
        t = tango(c["fecha"])
        x = dict(c, tango=t, problemas=[], cambio=None, sobrante_calculado=None, segun_tango=None)
        # La cuenta se hace con los números que pasaron. Si faltó una caja, se completa con la de Tango.
        usados = {e: c[e] if c[e] is not None else (t or {}).get(e) for e in EMPRESAS}
        if c["contado"] is not None and all(v is not None for v in usados.values()):
            x["sobrante_calculado"] = round(c["contado"] - sum(usados.values()), 2)
        if c["contado"] is not None and t:
            x["segun_tango"] = round(c["contado"] - sum(t.values()), 2)
        faltan = [e for e in EMPRESAS if c[e] is None]
        if faltan:
            x["problemas"].append("no informaron la caja %s: se completó con Tango" % " ni la ".join(faltan))
        if c["sobrante"] is not None and x["sobrante_calculado"] is not None and abs(c["sobrante"] - x["sobrante_calculado"]) > 1000:
            x["problemas"].append("escribieron otro sobrante: la cuenta da distinto")
        if t and not faltan:
            suma = round(sum(c[e] for e in EMPRESAS) - sum(t.values()), 2)
            if abs(suma) > TOLERANCIA:
                x["problemas"].append("las dos cajas no suman lo mismo que Tango: algo se cargó o se cambió después")
            elif any(abs(c[e] - t[e]) > TOLERANCIA for e in EMPRESAS):
                x["pase"] = round(c["AA"] - t["AA"], 2)      # se pasó de una caja a la otra; juntas dan igual
        s = x["sobrante_calculado"]
        if s is None:
            x["estado"] = "sin datos"
        else:
            x["cambio"] = None if previo is None else round(s - previo, 2)
            cambio = abs(x["cambio"] or 0)
            x["estado"] = "rojo" if s < 0 or cambio > CAMBIO_AMARILLO else "amarillo" if x["problemas"] or cambio > CAMBIO_VERDE else "verde"
            # Un cierre en rojo es un descalce de ese día: el siguiente se compara con el último que cerró.
            if x["estado"] != "rojo":
                previo = s
        filas.append(x)

    ultima = max(set(cadena["A"]) & set(cadena["AA"]))
    ultimo_bueno = next((f for f in reversed(filas) if f["estado"] in ("verde", "amarillo")), None)
    hoy = {"foto": ultima, "tango": {e: round(cadena[e][ultima][0] + base[e], 2) for e in EMPRESAS}}
    hoy["esperado"] = round(sum(hoy["tango"].values()) + ultimo_bueno["sobrante_calculado"], 2) if ultimo_bueno else None
    # Lo que entró a Tango después del último cierre, y de eso, lo que tiene fecha de antes.
    despues = [] if not filas else [dict(m, empresa=e, foto=d) for e in EMPRESAS for d in sorted(cadena[e]) if d > filas[-1]["fecha"] + datetime.timedelta(days=1)
                                    for m in cadena[e][d][1]]
    return {"filas": filas, "hoy": hoy, "control": control, "despues": despues}


def dias_sin_cierre(cierres, hoy, es_habil):
    """Días hábiles desde el último cierre informado hasta ayer."""
    dia, n = cierres[-1]["fecha"] + datetime.timedelta(days=1), 0
    while dia < hoy:
        n += 1 if es_habil(dia) else 0
        dia += datetime.timedelta(days=1)
    return n


# ---------------------------------------------------------------- la solapa del tablero

CHIP = {"verde": ("ok", "bien"), "amarillo": ("medio", "revisar"), "rojo": ("mal", "no cierra"), "sin datos": ("medio", "sin datos")}


def panel(r, sin_cierre):
    from dashboard.paneles import con_signo, ddmm, pesos
    filas, hoy = r["filas"], r["hoy"]
    ultimo = filas[-1]
    calculados = [f["sobrante_calculado"] for f in filas if f["estado"] in ("verde", "amarillo")]
    chip = lambda f: {"t": CHIP[f["estado"]][1], "chip": CHIP[f["estado"]][0]}

    def nota(f):
        partes = list(f["problemas"])
        if f.get("pase"):
            partes.append("%s pasaron de una caja a la otra después del mensaje; juntas dan igual" % pesos(abs(f["pase"])))
        if f["nota"]:
            partes.append(f["nota"])
        return ". ".join(p[0].upper() + p[1:] for p in partes)

    bloques = [
        {"tipo": "kpis", "items": [
            {"et": "Último cierre informado", "n": ddmm(ultimo["fecha"]), "malo": sin_cierre > 1,
             "pie": "informó %s · %s" % (ultimo["quien"] or "la administración",
                                         "al día" if not sin_cierre else "%d día%s hábil%s sin cierre" % (sin_cierre, "" if sin_cierre == 1 else "s", "" if sin_cierre == 1 else "es"))},
            {"et": "Sobrante del último cierre", "n": pesos(ultimo["sobrante_calculado"]), "malo": ultimo["estado"] == "rojo",
             "pie": "informaron %s" % pesos(ultimo["sobrante"]) if ultimo["sobrante"] is not None else "no lo informaron"},
            {"et": "Cambio contra el cierre anterior", "n": con_signo(ultimo["cambio"] or 0),
             "pie": "sin contar los rojos, siempre entre %s y %s" % (pesos(min(calculados)), pesos(max(calculados)))},
            {"et": "Hoy tendría que haber", "n": pesos(hoy["esperado"]),
             "pie": "Tango a la mañana del %s más el sobrante" % ddmm(hoy["foto"])}]},
        {"tipo": "titulo", "texto": "Cada cierre contra Tango"},
        {"tipo": "tabla", "columnas": ["Día", "Estado", "#Contado", "#AA + A en Tango", "#Sobrante", "#Informado", "#Cambio"],
         "filas": [[ddmm(f["fecha"]), chip(f), pesos(f["contado"]),
                    pesos(sum(f["tango"].values())) if f["tango"] else "sin foto", pesos(f["sobrante_calculado"]), pesos(f["sobrante"]),
                    con_signo(f["cambio"]) if f["cambio"] is not None else "—", nota(f)] for f in reversed(filas)]},
        {"tipo": "nota", "texto": "Sobrante = efectivo contado − (caja AA + caja A según Tango). Las dos cajas se miran juntas porque A paga con "
         "plata de AA sin registrar el pase. Verde: cambió hasta %s. Amarillo: hasta %s, o algo no coincide. Rojo: cambió más, o falta plata."
         % (pesos(CAMBIO_VERDE), pesos(CAMBIO_AMARILLO))},
        {"tipo": "nota", "texto": "El saldo de Tango se arma con las bajadas de cada mañana y se controla con lo informado: coincidió en %d de %d "
         "cierres en AA y en %d de %d en A." % (r["control"]["AA"]["coinciden"], r["control"]["AA"]["comparados"],
                                               r["control"]["A"]["coinciden"], r["control"]["A"]["comparados"])}]
    viejos = [m for m in r["despues"] if m["fecha"] <= ultimo["fecha"].isoformat()]
    bloques += [
        {"tipo": "titulo", "texto": "Cargado en Tango con fecha del último cierre o anterior"},
        {"tipo": "tabla", "columnas": ["Se vio", "Fecha", "Caja", "Comprobante", "Detalle", "#Importe"],
         "filas": [[ddmm(m["foto"]), ddmm(_fecha(m["fecha"])), m["empresa"], "%s %s" % (m["tipo"], m["comprobante"]),
                    ("BORRADO: " if m["borrado"] else "") + (m["leyenda"] or m["quien"]), con_signo(-m["importe"] if m["borrado"] else m["importe"])] for m in viejos]},
        {"tipo": "nota", "texto": "Esto cambia el saldo del último cierre después de contado. Si la plata ya había salido o entrado ese día, el sobrante "
         "cambia por eso y no por un error de la caja."}]
    return {"id": "caja", "nombre": "Cierre de caja", "bajada": "El efectivo contado contra lo que dice Tango, cierre por cierre.", "bloques": bloques}
