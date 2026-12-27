# -*- coding: utf-8 -*-
"""
modulos_tablero — lo que se le agrega al tablero de siempre: cobranza por vendedor, cierre del mes y control
de la caja (tarea 161).

CÓMO SE PRENDE PARA EL CLIENTE
    `tablero_prueba.py` los arma todos y escribe en la carpeta privada. `armar_tablero.py` (el que publica todos los
    días) arma solo los que figuran en `perfil.json`, en `tablero.modulos`. Vacío = el tablero de siempre.

SI UNO FALLA
    Los otros siguen y el tablero sale igual, sin ese módulo. Nunca frena el tablero.

QUÉ LEE
    cobranza  las fotos diarias de Tango (cuentas a cobrar, tesorería y cheques) y los vendedores de los
              informes de "Consultas puntuales"
    cierre    los números del último cierre controlado (carpeta `cierres/AAAA-MM/numeros.json`)
    caja      la planilla de cierres informados y las mismas fotos de tesorería
    Las fotos leídas quedan en `.run/fotos`: la primera vez tarda unos minutos y después, segundos.
"""

import argparse
import datetime
import glob
import io
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
BASE_REPO = os.path.abspath(os.path.join(AQUI, "..", "..", ".."))
if BASE_REPO not in sys.path:
    sys.path.insert(0, BASE_REPO)

from lector import cierre_caja, cierre_mes, fotos_tango, plazos_cobranza
from nucleo.feriados import es_habil

TODOS = ("cobranza", "cierre", "caja")
CAJAS = {"A": ["CAJA CONTADO"], "AA": ["CAJA DIRECTORIO", "CAJA CONTADO"]}
VENDEDORES = ("Cobranzas Imputadas.xlsx", "Detalle de comprobantes (1).xlsx")


class Fuentes:
    """Las fotos se leen una sola vez, aunque las usen dos módulos."""

    def __init__(self, drive, cache, privado):
        self.drive, self.cache, self.privado, self._fotos = drive, cache, privado, {}

    def fotos(self, carpeta, empresa, consulta, leer):
        k = (carpeta, empresa)
        if k not in self._fotos:
            self._fotos[k] = {d: leer(r) for d, r in fotos_tango.listar(os.path.join(self.drive, carpeta), empresa, consulta).items()}
        return self._fotos[k]

    def tesoreria(self, e):
        return self.fotos("Tesoreria %s detalle" % e, e, "tesoreria detalle", lambda r: fotos_tango.tesoreria(r, CAJAS[e], self.cache))

    def cobranzas(self, e):
        return self.fotos("Cuentas a cobrar", e, "cobranzas", lambda r: fotos_tango.pendientes(r, self.cache))

    def cheques(self, e):
        return self.fotos("Cheques", e, "cheques terceros", lambda r: fotos_tango.cheques(r, self.cache))

    def propio(self, *partes):
        """Un archivo que primero se busca en Drive (Tablero/fuente) y si no, en la carpeta privada de esta máquina."""
        for base in (os.path.join(self.drive, "Tablero", "fuente"), self.privado):
            encontrados = sorted(glob.glob(os.path.join(base, *partes)))
            if encontrados:
                return encontrados[-1]
        raise RuntimeError("no encuentro %s" % os.path.join(*partes))

    def plazos(self):
        if not hasattr(self, "_plazos"):
            filas = [f for n in VENDEDORES for f in fotos_tango.leer_filas(os.path.join(self.drive, "Consultas puntuales", n))]
            self.vendedores = plazos_cobranza.vendedores_por_cliente(filas)
            self._plazos = {e: plazos_cobranza.calcular(self.cobranzas(e), self.tesoreria(e), self.cheques(e), self.vendedores) for e in CAJAS}
        return self._plazos


def cobranza(f, paquete, hoy):
    r = f.plazos()
    return {"cobranza": plazos_cobranza.para_tablero(r, {e: f.cobranzas(e) for e in CAJAS}, f.vendedores, hoy)}


def cierre(f, paquete, hoy):
    c = cierre_mes.leer(f.propio("cierres", "*", "numeros.json"))
    grupo = paquete["datos"]["GRUPO"]
    vencidos = lambda filas: sorted(((x["nombre"], x["vencido"]) for x in filas if x["vencido"] > 0), key=lambda x: -x[1])
    del_mes = [x for x in f.plazos()["A"]["filas"] if x["cobro"].strftime("%Y-%m") == c["mes"]]
    ahora = {"fecha": paquete["fecha"], "cobrar": vencidos(grupo["a_cobrar"]["filas"]), "pagar": vencidos(grupo["proveedores"]),
             "cobrar_vencido": grupo["a_cobrar"]["vencido"], "pagar_vencido": grupo["kpis"]["vencido"]}
    return {"cierre": cierre_mes.armar(c, ahora, plazos_cobranza.resumir(del_mes)[1] if del_mes else None)}


def caja(f, paquete, hoy):
    informados = cierre_caja.leer_informados(f.propio("cierre_caja", "cierres informados.xlsx"))
    r = cierre_caja.controlar(informados, {e: f.tesoreria(e) for e in CAJAS})
    return {"paneles": [cierre_caja.panel(r, cierre_caja.dias_sin_cierre(informados, hoy, es_habil))]}


def armar(paquete, drive, hoy, cuales=TODOS, cache=None, privado=None):
    """Devuelve (lo que se agrega al paquete del tablero, avisos de lo que no se pudo)."""
    f = Fuentes(drive, cache or os.path.join(BASE_REPO, "clientes", "navar", ".run", "fotos"),
                privado or os.path.join(BASE_REPO, "clientes", "navar", "privado"))
    extra, avisos = {}, []
    for nombre in TODOS:
        if nombre not in cuales:
            continue
        try:
            extra.update(globals()[nombre](f, paquete, hoy))
        except Exception as e:
            avisos.append("%s: %s: %s" % (nombre, type(e).__name__, e))
    return extra, avisos



def main(argv=None):
    """Aparte del tablero, en su propio programa: así armar_tablero.py lo puede cortar si se cuelga."""
    ap = argparse.ArgumentParser(description="Los módulos prendidos del tablero, en un archivo")
    for x in ("contrato", "drive", "hoy", "cache", "salida", "modulos"):
        ap.add_argument("--" + x, required=True)
    a = ap.parse_args(argv)
    from dashboard import datos
    with io.open(a.contrato, encoding="utf-8") as f:
        paquete = datos.armar(json.load(f), "navar")
    extra, avisos = armar(paquete, a.drive, datetime.date.fromisoformat(a.hoy), a.modulos.split(","), a.cache)
    for x in avisos:
        print("aviso: módulo %s" % x)
    with io.open(a.salida, "w", encoding="utf-8") as f:
        json.dump(extra, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
