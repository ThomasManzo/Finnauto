# -*- coding: utf-8 -*-
"""Tareas 161 y 165: lo que se instala en el tablero de todos los días. Todo inventado."""
import datetime as dt
import json

import pytest

from clientes.navar.herramientas import armar_tablero as AT
from dashboard import app, datos as T, limpieza
from lector import extras_tablero as X, plazos_cobranza as P
from memoria import tablero as MT

D = dt.date


# ---------------------------------------------------------------- lo que viaja en el archivo

def test_saca_comentarios_sin_romper_textos():
    js = "var a='http://x.com//y'; // un comentario\n/* otro\n largo */var b=\"/* no */\", c=/['\"\\/]/g; // fin\nvar d=a/2/1;"
    sale = limpieza.sin_comentarios_js(js)
    assert "comentario" not in sale and "largo" not in sale and "fin" not in sale
    assert "'http://x.com//y'" in sale and '"/* no */"' in sale and "/['\"\\/]/g" in sale and "a/2/1" in sale


def test_cambia_claves_y_no_los_nombres_de_la_gente():
    x = limpieza.datos({"droguerias": [{"grupo": "drogueria", "id": "droguerias|1", "nombre": "Droguerias del Sur"}]})
    assert x == {"comerciales": [{"grupo": "comercial", "id": "comerciales|1", "nombre": "Droguerias del Sur"}]}


def test_la_comparacion_no_sale_en_el_tablero_del_cliente():
    x = {"memoria_tablero": {"filas": [{"dicho": 1}]}, "droguerias": ["Inventada"]}
    assert app._para_afuera(x) == {"memoria_tablero": {"hay": False}}
    assert app._para_afuera(dict(x, en_prueba=True))["memoria_tablero"]["filas"]


def test_compara_la_curva_vieja_con_la_caja_de_hoy(tmp_path, monkeypatch):
    monkeypatch.setenv("FINAUTO_PROYECCIONES", str(tmp_path))
    foto = {"corte": "2026-03-09", "unidades": {"A": {"caja_inicial": 100, "vencido": 5, "curva": [
        {"fecha": "2026-03-09", "caja": 80}, {"fecha": "2026-03-10", "caja": 10}]}}}
    monkeypatch.setattr(MT, "snapshots", lambda c: ["x"])
    monkeypatch.setattr(MT, "leer", lambda r: foto)
    r = MT.comparar("uno", {"fecha": "2026-03-10", "datos": {"A": {"proyeccion": {"caja_inicial": 90}, "kpis": {"vencido": 7}}}})
    assert [(f["dias"], f["dicho"], f["hay"], f["diferencia"]) for f in r["filas"]] == [(1, 80, 90, 10)]


# ---------------------------------------------------------------- en cuántos días se cobra

FACTURA = {"codigo": "C1", "cliente": "UNO SA", "emision": "2026-03-01", "vence": "2026-03-11", "pendiente": 100}
QUEDA = {"FAC 2": dict(FACTURA, codigo="C2", cliente="DOS SA")}
VACIA = {"desde": "2026-01-01", "ultimo": 1, "caja": [], "recibos": {}}


def test_el_cheque_se_cobra_en_su_fecha():
    dias = D(2026, 3, 15), D(2026, 3, 16)
    recibo = {"fecha": "2026-03-15", "cliente": "UNO SA", "comprobante": "R1/0", "total": 100, "cheques": 60}
    f, = P.calcular({dias[0]: dict(QUEDA, **{"FAC 1": FACTURA}), dias[1]: QUEDA}, {dias[0]: VACIA, dias[1]: dict(VACIA, recibos={"9": recibo})},
                    {dias[0]: {}, dias[1]: {"k": {"codigo": "C1", "fecha": "2026-04-14", "importe": 60}}}, {})["filas"]
    assert (f["pactado"], f["papel"], f["real"]) == (10, 14, 32)      # 60 de cada 100 esperan 30 días más


def cobradas(n, pactado=20, real=35, cobro=D(2026, 3, 1)):
    return [{"factura": "FAC %d" % i, "pactado": pactado, "real": real, "monto": 10, "cobro": cobro} for i in range(n)]


def test_la_demora_pide_una_muestra_y_no_adelanta():
    hoy = D(2026, 3, 20)
    assert X.demora_de(cobradas(20), hoy)["dias"] == 15
    assert X.demora_de(cobradas(19), hoy) is None                                   # pocas
    assert X.demora_de(cobradas(20, cobro=D(2025, 11, 1)), hoy) is None              # viejas
    assert X.demora_de(cobradas(10) * 3, hoy) is None                                # 10 facturas en tres pagos cada una
    assert X.demora_de(cobradas(20, real=10), hoy)["dias"] == 0                      # pagan antes: queda el vencimiento


def test_si_falla_usa_la_ultima_demora_por_quince_dias(tmp_path, monkeypatch):
    def falla(*a):
        raise ValueError("sin fotos")
    monkeypatch.setattr(X, "demora_cobranza", falla)
    monkeypatch.setattr(X, "extractos_hasta", falla)
    (tmp_path / "demora_cobranza.json").write_text(json.dumps({"fecha": "2026-03-01", "ventana": 90, "empresas": {"A": {"dias": 9}}}))
    c = {}
    assert len(X.agregar(c, "", D(2026, 3, 16), str(tmp_path))) == 2 and c["demora_cobranza"]["empresas"]["A"]["dias"] == 9
    c = {}
    X.agregar(c, "", D(2026, 3, 17), str(tmp_path))
    assert c == {}


def test_un_error_en_los_extras_no_frena_el_tablero(tmp_path, capsys):
    AT.agregar_extras(str(tmp_path / "no existe.json"), str(tmp_path), D(2026, 3, 17), str(tmp_path))
    assert "aviso" in capsys.readouterr().out


# ---------------------------------------------------------------- la proyección y las cuentas

def contrato():
    f = lambda fecha, importe: {"fecha": fecha, "importe": importe, "unidad": "A", "contraparte": "Uno"}
    s = lambda banco, u, cuenta, fecha, saldo, caja=False: {"banco": banco, "unidad": u, "cuenta": cuenta, "fecha": fecha, "saldo": saldo, "es_caja": caja}
    return {"generado": "2026-03-20T08:00:00", "caja_hoy": 60, "caja_por_unidad": {"A": -840, "AA": 900},
            "cuentas_a_cobrar_droguerias": [f("2026-03-01", 1), f("2026-03-15", 10), f("2026-03-25", 100)],
            "demora_cobranza": {"empresas": {"A": {"dias": 10}}},
            "saldos": [s("CAJA A", "A", "", "2026-03-20", -850, True), s("CAJA AA", "AA", "", "2026-03-20", 900, True),
                       s("BANCO X", "A", "111", "2026-02-01", 5), s("BANCO Y", "A", "222", "2026-02-01", 5)],
            "extractos_hasta": {"BANCO_X 111": "2026-03-19", "BANCO_Y 222": "2026-03-10"}}


def test_cada_factura_se_corre_y_la_muy_vencida_queda_afuera():
    c = contrato()
    curva = {x["fecha"]: x["entra"] for x in T.proyeccion(T.con_dias_reales(c), "A", "2026-03-20", modo=T.STOCK)["dias"] if x["entra"]}
    assert curva == {"2026-03-25": 10, "2026-04-04": 100}
    # El vencido no cambia: sigue mirando el vencimiento verdadero.
    assert T.a_cobrar(c, "A", "2026-03-20")["vencido"] == 11 and c["cuentas_a_cobrar_droguerias"][0]["fecha"] == "2026-03-01"


def test_sin_demora_todo_queda_en_su_vencimiento():
    c = contrato()
    del c["demora_cobranza"]
    assert T.con_dias_reales(c) is c


def test_cajas_juntas_solo_en_el_grupo_y_suman_lo_mismo():
    c = contrato()
    junta = T.cuentas_de_hoy(c, T.GRUPO, cajas_juntas=True)
    assert [(x["nombre"], x["saldo"]) for x in junta if x["es_caja"]] == [("Cajas A y AA juntas", 50)]
    assert sum(x["saldo"] for x in junta) == sum(x["saldo"] for x in T.cuentas_de_hoy(c, T.GRUPO)) == c["caja_hoy"]
    assert [x["nombre"] for x in T.cuentas_de_hoy(c, "A", cajas_juntas=True) if x["es_caja"]] == ["CAJA A"]


def test_una_cuenta_quieta_no_es_un_extracto_viejo():
    x = {f["nombre"]: f for f in T.cuentas_de_hoy(contrato(), T.GRUPO)}
    assert (x["Banco X"]["viejo"], x["Banco X"]["nota"]) == (None, "al 19/03") and (x["Banco Y"]["viejo"], x["Banco Y"]["nota"]) == (10, "al 10/03")
    faltan = [t for t in T.faltantes(contrato()) if "extracto llega" in t]
    assert len(faltan) == 1 and "Banco Y" in faltan[0] and "hace 10 días" in faltan[0]


# ---------------------------------------------------------------- lo que marcó Astra (26/12/2026)

def test_si_los_extras_tardan_se_cortan_y_se_usa_el_ultimo_dato(tmp_path, monkeypatch, capsys):
    (tmp_path / "c.json").write_text("{}")
    (tmp_path / "demora_cobranza.json").write_text(json.dumps({"fecha": "2026-03-16", "empresas": {"A": {"dias": 9}}}))
    def tarda(cmd, **k):
        raise AT.subprocess.TimeoutExpired(cmd, k["timeout"])
    monkeypatch.setattr(AT.subprocess, "run", tarda)
    AT.agregar_extras(str(tmp_path / "c.json"), str(tmp_path), D(2026, 3, 17), str(tmp_path))
    assert "tardaron" in capsys.readouterr().out
    assert json.loads((tmp_path / "c.json").read_text())["demora_cobranza"]["empresas"]["A"]["dias"] == 9


def test_posicion_y_proyeccion_cortan_el_mismo_dia():
    c = {"generado": "2026-03-20T08:00:00", "caja_hoy": 0, "caja_por_unidad": {"A": 0}, "cuentas_a_cobrar_droguerias": [
        {"fecha": f, "importe": v, "unidad": "A", "contraparte": "Uno"} for f, v in (("2026-05-03", 10), ("2026-05-04", 100))]}
    p = T.puente(c, "A", 45, T.STOCK)
    assert p["queda"] == T.proyeccion(c, "A", "2026-03-20", dias=45, modo=T.STOCK)["total_entra"] == 10


def test_el_mismo_numero_en_dos_bancos_y_la_cuenta_sin_extracto():
    c = contrato()
    c["saldos"][3]["cuenta"] = "111"
    c["extractos_hasta"] = {"BANCO_X 111": "2026-03-19"}
    x = {f["nombre"]: f["viejo"] for f in T.cuentas_de_hoy(c, T.GRUPO)}
    assert x["Banco X"] is None and x["Banco Y"] == 47
    assert [t for t in T.faltantes(c) if "Banco Y" in t and "no se sabe" in t]


def test_ningun_nombre_repetido_entre_los_scripts_de_la_planilla():
    """En Apps Script todos los archivos comparten los nombres: el último que se carga pisa a los otros."""
    import collections, glob, os, re
    veces = collections.Counter()
    for r in glob.glob(os.path.join(os.path.dirname(AT.__file__), "*.gs")):
        with open(r, encoding="utf-8") as f:
            veces.update(set(re.findall(r"^(?:function|var|const|let) +(\w+)", f.read(), re.M)))
    # Estos dos ya estaban repetidos y dicen lo mismo en los dos archivos.
    assert {n for n, v in veces.items() if v > 1} <= {"_n_", "CARPETA_RAIZ"}


def test_lo_no_aprobado_no_viaja_ni_como_texto():
    afuera = limpieza.codigo(app.JS, app._partes_que_no_van({"memoria": {"snapshots": []}}))
    assert "vez pasada" not in afuera and "proyectamos antes" not in afuera and "se vende \"" not in afuera and "si:" not in afuera
    assert "vez pasada" in limpieza.codigo(app.JS, app._partes_que_no_van({"en_prueba": True}))
    with pytest.raises(ValueError):
        limpieza.codigo("var a = 1;", ["comparacion"])


# ---- tarea 166: los mismos días de cobro, para las pantallas de la planilla
def test_los_dias_de_cobro_quedan_para_la_planilla(tmp_path, capsys):
    demora = {"fecha": "2026-03-17", "ventana": 90, "empresas": {"A": {"dias": 12, "pactado": 20.0, "real": 32.0, "facturas": 30}}}
    c, fuente = tmp_path / "c.json", tmp_path / "fuente"
    ruta = fuente / "demora_cobranza.json"
    c.write_text(json.dumps({"demora_cobranza": demora}))
    AT.dejar_demora(str(c), str(fuente))
    assert json.loads(ruta.read_text(encoding="utf-8")) == demora
    antes = ruta.stat().st_mtime_ns
    AT.dejar_demora(str(c), str(fuente))
    assert ruta.stat().st_mtime_ns == antes                          # igual: no se reescribe
    c.write_text("{}")
    AT.dejar_demora(str(c), str(fuente))
    assert not ruta.exists()                                         # el tablero volvió al vencimiento: la planilla también
    AT.dejar_demora(str(tmp_path / "no existe"), str(fuente))
    assert "aviso" in capsys.readouterr().out                        # si falla, avisa y sigue


# ---- tarea 173: segunda vuelta de Astra
def test_un_error_de_la_memoria_no_sale_del_tablero():
    x = {"memoria_tablero": {"hay": False, "por_que": "no se pudo leer: C:/carpeta/privada/x.json"}}
    assert app._para_afuera(x) == {"memoria_tablero": {"hay": False}}


def test_las_ventanas_cuentan_a_hoy_como_dia_uno():
    import datetime
    from lector import extras_tablero as X
    from simulador import proveedores as PV
    hoy = datetime.date(2026, 3, 31)
    cobro = lambda n, dias: {"factura": n, "cobro": hoy - datetime.timedelta(days=dias), "pactado": 10, "real": 20, "importe": 100, "c": 100, "monto": 100}
    filas = [cobro(n, 89) for n in range(X.MINIMO)]
    assert X.demora_de(filas, hoy)["facturas"] == X.MINIMO
    assert X.demora_de([cobro(n, 90) for n in range(X.MINIMO)], hoy) is None
    c = {"cobros_previstos": [{"fecha": "2026-04-06", "importe": 5}, {"fecha": "2026-04-07", "importe": 7}]}
    assert PV.cobros_de_la_semana(c, None, hoy, 7)[0] == 5


def test_sin_cobertura_se_avisa_cada_cuenta_vieja():
    from dashboard import datos
    s = lambda banco, cuenta, f: {"banco": banco, "cuenta": cuenta, "fecha": f, "saldo": 1, "unidad": "A"}
    c = {"generado": "2026-03-31T08:00:00", "saldos": [s("UNO", "1", "2026-03-30"), s("DOS", "2", "2026-03-01")]}
    textos = [t for t in datos.faltantes(c) if "último movimiento" in t]
    assert len(textos) == 1 and "Dos" in textos[0]
