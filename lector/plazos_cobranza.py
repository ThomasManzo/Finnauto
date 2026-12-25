# -*- coding: utf-8 -*-
"""
lector/plazos_cobranza — en cuántos días se cobra de verdad, por vendedor, en A y en AA.

PARA QUÉ (tarea 161)
    La condición de venta dice un plazo y la plata entra en otro. Para cada factura cobrada:
        pactado   vencimiento − emisión
        recibo    fecha del recibo − emisión
        cheques   lo que entró en cheques se cobra recién en la fecha del cheque
        real      recibo + cheques
    Los promedios se pesan por la plata: una factura grande cuenta más que una chica.

SIN CONSULTA NUEVA EN TANGO
    El informe de octubre salió de un export a mano ("Cobranzas imputadas"). Este sale de las fotos que ya
    bajan todos los días: si ayer a una factura le faltaban 100 y hoy le faltan 30, se cobraron 70. El recibo
    se busca entre los que ese cliente cargó entre las dos fotos.

QUÉ QUEDA AFUERA O APROXIMADO (se informa en la salida)
    - una factura emitida y cobrada entre dos fotos nunca se ve pendiente: no entra;
    - si no aparece un recibo del cliente, se usa el día de la foto (puede ser una nota de crédito: se
      cuenta aparte como "sin recibo" y no entra en los plazos);
    - si no se encuentran los cheques de un recibo, se usa el promedio del cliente y, si no hay, el general.
"""

import datetime
from collections import defaultdict

VENTANA_RECIBO = 10          # días hacia atrás en que un recibo ya cargado puede imputarse después
DIAS_CHEQUE = 4               # el cheque y su recibo aparecen en fotos cercanas, no siempre en la misma
SIN_VENDEDOR = "Sin vendedor asignado"


def _f(iso):
    return datetime.date.fromisoformat(iso)


def vendedores_por_cliente(filas):
    """{código de cliente: vendedor} con el de su comprobante más nuevo. Sirve cualquier export con esas columnas."""
    ultimo = {}
    for r in filas:
        codigo, vendedor, fecha = str(r.get("Cód. cliente") or "").strip(), str(r.get("Nombre vendedor") or "").strip(), r.get("Fecha de emisión")
        if codigo and vendedor and fecha and (codigo not in ultimo or fecha >= ultimo[codigo][0]):
            ultimo[codigo] = (fecha, vendedor)
    return {c: v for c, (_, v) in ultimo.items()}


def bajas(fotos):
    """Lo que se canceló de cada factura entre una foto y la siguiente."""
    salida, dias = [], sorted(d for d in fotos if fotos[d])
    for antes, hoy in zip(dias, dias[1:]):
        for clave, x in fotos[antes].items():
            if not clave.startswith("FAC") or not x["emision"]:
                continue
            monto = round(x["pendiente"] - fotos[hoy].get(clave, {}).get("pendiente", 0), 2)
            if monto > 1:
                salida.append({"factura": clave, "codigo": x["codigo"], "cliente": x["cliente"], "emision": _f(x["emision"]),
                               "vence": _f(x["vence"]) if x["vence"] else None, "monto": monto, "antes": antes, "foto": hoy})
    return salida


def _recibos(tesoreria):
    """Todos los recibos vistos, con la primera foto en la que aparecieron. Los que ya estaban en la primera de
    todas no se sabe cuándo se cargaron: se toma el día siguiente a su fecha."""
    recibos, dias = {}, sorted(d for d in tesoreria if tesoreria[d])
    for i, dia in enumerate(dias):
        for interno, r in tesoreria[dia]["recibos"].items():
            if interno not in recibos:
                recibos[interno] = dict(r, interno=interno, visto=dia if i else _f(r["fecha"]) + datetime.timedelta(days=1))
            else:
                recibos[interno].update(fecha=r["fecha"], total=r["total"], cheques=r["cheques"])
    return list(recibos.values())


def _demora_por_recibo(recibos, fotos_cheques, codigo_de):
    """{interno: días promedio entre el recibo y sus cheques}, cruzando con los cheques que entraron a la cartera."""
    nuevos, vistos, dias = defaultdict(list), set(), sorted(fotos_cheques)
    for i, dia in enumerate(dias):
        for id_, c in fotos_cheques[dia].items():
            if id_ not in vistos:
                vistos.add(id_)
                if i:
                    nuevos[c["codigo"]].append(dict(c, visto=dia, id=id_))
    demora, usados = {}, set()
    for r in recibos:
        if not r["cheques"]:
            continue
        candidatos = [c for c in nuevos.get(codigo_de.get(r["cliente"], ""), [])
                      if abs((c["visto"] - r["visto"]).days) <= DIAS_CHEQUE and c["id"] not in usados]
        # Tiene que ser la misma plata. Si un cheque se usó el mismo día, falta en la foto y no se adivina.
        elegidos = _que_suman(candidatos, r["cheques"])
        if elegidos:
            usados.update(c["id"] for c in elegidos)
            demora[r["interno"]] = sum((_f(c["fecha"]) - _f(r["fecha"])).days * c["importe"] for c in elegidos) / sum(c["importe"] for c in elegidos)
    return demora


def _que_suman(cheques, total):
    """Los cheques que juntos dan `total` (al peso). None si no hay combinación."""
    if abs(sum(c["importe"] for c in cheques) - total) <= 1:
        return cheques
    sumas = {0: ()}                       # suma en centavos → qué cheques
    for i, c in enumerate(cheques[:18]):
        for s, quienes in list(sumas.items()):
            sumas.setdefault(s + round(c["importe"] * 100), quienes + (i,))
    hallada = min((s for s in sumas if s and abs(s - total * 100) <= 100), key=lambda s: abs(s - total * 100), default=None)
    return [cheques[i] for i in sumas[hallada]] if hallada else None


def calcular(cobranzas, tesoreria, cheques, vendedores):
    """Un renglón por factura cobrada. Los tres primeros son {fecha: foto} de UNA empresa."""
    canceladas = bajas(cobranzas)
    codigo_de = {x["cliente"]: x["codigo"] for foto in cobranzas.values() if foto for x in foto.values()}
    recibos = _recibos(tesoreria)
    por_cliente = defaultdict(list)
    for r in recibos:
        por_cliente[r["cliente"]].append(r)
    demora = _demora_por_recibo(recibos, cheques, codigo_de)
    pesos_cliente = defaultdict(list)
    for r in recibos:
        if r["interno"] in demora:
            pesos_cliente[r["cliente"]].append((demora[r["interno"]], r["cheques"]))
    prom = lambda pares: sum(d * m for d, m in pares) / sum(m for _, m in pares)
    general = prom([p for ps in pesos_cliente.values() for p in ps]) if pesos_cliente else 0

    filas, sin_recibo = [], []
    for b in canceladas:
        suyos = por_cliente.get(b["cliente"], [])
        # Un recibo que se ve recién ahora pero es de antes de la factura no la pudo pagar.
        cerca = [r for r in suyos if b["antes"] < r["visto"] <= b["foto"] and _f(r["fecha"]) >= b["emision"] - datetime.timedelta(days=VENTANA_RECIBO)]
        if not cerca:        # se cobró antes "a cuenta" y se imputó ahora
            cerca = [r for r in suyos if 0 <= (b["foto"] - _f(r["fecha"])).days <= VENTANA_RECIBO]
            cerca = [r for r in cerca if r["total"] >= b["monto"] - 1][-1:]
        if not cerca:
            sin_recibo.append(b)
            continue
        total = sum(r["total"] for r in cerca)
        # Con varios recibos del mismo cliente el mismo día, cada uno pesa por su plata.
        papel = sum((_f(r["fecha"]) - b["emision"]).days * r["total"] for r in cerca) / total
        espera, fuente = 0, "sin cheques"
        for r in cerca:
            if not r["cheques"]:
                continue
            if r["interno"] in demora:
                d, fuente = demora[r["interno"]], "cheques cruzados"
            elif pesos_cliente.get(r["cliente"]):
                d, fuente = prom(pesos_cliente[r["cliente"]]), "promedio del cliente"
            else:
                d, fuente = general, "promedio general"
            espera += d * r["cheques"] / total
        filas.append(dict(b, vendedor=vendedores.get(b["codigo"], SIN_VENDEDOR), cobro=max(_f(r["fecha"]) for r in cerca),
                          recibos=", ".join(r["comprobante"].split("/")[0] for r in cerca), en_cheques=sum(r["cheques"] for r in cerca) / total,
                          pactado=(b["vence"] - b["emision"]).days if b["vence"] else None, papel=papel, espera=espera,
                          real=papel + espera, fuente=fuente))
    return {"filas": filas, "sin_recibo": sin_recibo}


def promedio(filas, campo):
    filas = [f for f in filas if f[campo] is not None]
    plata = sum(f["monto"] for f in filas)
    return sum(f[campo] * f["monto"] for f in filas) / plata if plata else None


def resumir(filas, clave="vendedor"):
    grupos = defaultdict(list)
    for f in filas:
        grupos[f[clave]].append(f)
    def renglon(nombre, fs):
        return {"nombre": nombre, "facturas": len(fs), "monto": round(sum(f["monto"] for f in fs), 2), "en_cheques": promedio(fs, "en_cheques"),
                "pactado": promedio(fs, "pactado"), "papel": promedio(fs, "papel"), "espera": promedio(fs, "espera"), "real": promedio(fs, "real")}
    orden = sorted(grupos, key=lambda k: -sum(f["monto"] for f in grupos[k]))
    return [renglon(k, grupos[k]) for k in orden], renglon("Total", filas) if filas else None
