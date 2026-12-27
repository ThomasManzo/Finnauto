"""Tarea 161: limpieza del HTML, proyección contra realidad, plazos de cobranza, cierre de caja, cierre del mes. Todo inventado."""
import datetime as dt
import json
import os
import sys

import openpyxl
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "clientes", "navar", "herramientas"))

from dashboard import limpieza, paneles
from lector import cierre_caja as K, cierre_mes as M, cuotas_y_gastos as Q, gastos_banco as G, plazos_cobranza as P
from memoria import tablero as MT
from nucleo.feriados import es_habil

D = dt.date


# ---------------------------------------------------------------- limpieza

def test_saca_comentarios_sin_romper_textos():
    js = "var a='http://x.com//y'; // un comentario\n/* otro\n largo */var b=\"/* no */\", c=/['\"\\/]/g; // fin\nvar d=a/2/1;"
    sale = limpieza.sin_comentarios_js(js)
    assert "comentario" not in sale and "largo" not in sale and "fin" not in sale
    assert "'http://x.com//y'" in sale and '"/* no */"' in sale and "/['\"\\/]/g" in sale and "a/2/1" in sale


def test_cambia_claves_y_no_los_nombres_de_la_gente():
    x = limpieza.datos({"droguerias": [{"grupo": "drogueria", "id": "droguerias|1", "nombre": "Droguerias del Sur"}]})
    assert x == {"comerciales": [{"grupo": "comercial", "id": "comerciales|1", "nombre": "Droguerias del Sur"}]}


# ---------------------------------------------------------------- lo que dijimos contra lo que hay

def test_compara_la_curva_vieja_con_la_caja_de_hoy(tmp_path, monkeypatch):
    monkeypatch.setenv("FINAUTO_PROYECCIONES", str(tmp_path))
    foto = {"corte": "2026-03-09", "unidades": {"A": {"caja_inicial": 100, "vencido": 5, "curva": [
        {"fecha": "2026-03-09", "caja": 80}, {"fecha": "2026-03-10", "caja": 10}]}}}
    monkeypatch.setattr(MT, "snapshots", lambda c: ["x"])
    monkeypatch.setattr(MT, "leer", lambda r: foto)
    r = MT.comparar("uno", {"fecha": "2026-03-10", "datos": {"A": {"proyeccion": {"caja_inicial": 90}, "kpis": {"vencido": 7}}}})
    assert [(f["dias"], f["dicho"], f["hay"], f["diferencia"]) for f in r["filas"]] == [(1, 80, 90, 10)]


def test_la_comparacion_no_sale_en_el_tablero_del_cliente():
    from dashboard.app import _para_afuera
    x = {"memoria_tablero": {"filas": [{"dicho": 1}]}, "paneles": [1], "droguerias": ["Inventada"]}
    assert _para_afuera(x)["memoria_tablero"]["hay"] is False and "filas" not in _para_afuera(x)["memoria_tablero"]
    assert _para_afuera(dict(x, en_prueba=True))["memoria_tablero"]["filas"] and "paneles" not in _para_afuera(x)
    assert _para_afuera(dict(x, tablero={"modulos": ["comparacion"]}))["memoria_tablero"]["filas"]      # prendida en el perfil


def test_los_modulos_se_prenden_por_perfil(tmp_path, monkeypatch):
    import armar_tablero
    from dashboard import datos
    pedidos = []
    def corre(cmd, **k):
        pedidos.append(cmd[cmd.index("--modulos") + 1])
        open(cmd[cmd.index("--salida") + 1], "w").write("{}")
        return type("R", (), {"stdout": "", "stderr": "", "returncode": 0})()
    monkeypatch.setattr(armar_tablero.subprocess, "run", corre)
    for modulos in ([], ["comparacion"]):
        monkeypatch.setattr(datos, "opciones_tablero", lambda c, m=modulos: {"modulos": m})
        assert armar_tablero.modulos("c.json", "drive", D(2026, 3, 1), str(tmp_path)) == "" and not pedidos
    monkeypatch.setattr(datos, "opciones_tablero", lambda c: {"modulos": ["comparacion", "caja"]})
    assert armar_tablero.modulos("c.json", "drive", D(2026, 3, 1), str(tmp_path)).endswith("modulos.json") and pedidos == ["caja"]


# ---------------------------------------------------------------- plazos

def factura(pendiente, cliente="UNO SA"):
    return {"FAC 1": {"codigo": "C1", "cliente": cliente, "emision": "2026-03-01", "vence": "2026-03-11", "pendiente": pendiente}}


def recibo(total, cheques):
    return {"desde": "2026-01-01", "ultimo": 9, "caja": [], "recibos": {"9": {"fecha": "2026-03-15", "cliente": "UNO SA", "comprobante": "R1/0", "total": total, "cheques": cheques}}}


# Una factura que sigue pendiente: una foto sin nada no se toma como "cobraron todo", se saltea.
QUEDA = {"FAC 2": {"codigo": "C2", "cliente": "DOS SA", "emision": "2026-03-01", "vence": "2026-03-11", "pendiente": 5}}
VACIA = {"desde": "2026-01-01", "ultimo": 1, "caja": [], "recibos": {}}
LUNES, MARTES = D(2026, 3, 15), D(2026, 3, 16)


def test_el_cheque_se_cobra_en_su_fecha():
    cheque = {"codigo": "C1", "fecha": "2026-04-14", "importe": 60}
    r = P.calcular({LUNES: dict(factura(100), **QUEDA), MARTES: QUEDA}, {LUNES: VACIA, MARTES: recibo(100, 60)}, {LUNES: {}, MARTES: {"k": cheque}}, {"C1": "Ana"})
    f, = r["filas"]
    # recibo a los 14 días; 60 de cada 100 esperan 30 días más
    assert (f["vendedor"], f["pactado"], f["papel"], f["real"], f["fuente"]) == ("Ana", 10, 14, 32, "cheques cruzados")


def test_sin_recibo_no_se_inventa_un_plazo():
    r = P.calcular({LUNES: dict(factura(100), **QUEDA), MARTES: QUEDA}, {LUNES: VACIA, MARTES: VACIA}, {}, {})
    assert r["filas"] == [] and len(r["sin_recibo"]) == 1


def test_quincena_cerrada():
    assert P.quincena(D(2026, 3, 16)) == (D(2026, 3, 1), D(2026, 3, 15))
    assert P.quincena(D(2026, 3, 15)) == (D(2026, 2, 16), D(2026, 2, 28))


def test_tablero_y_mail_dicen_lo_mismo():
    cob = {LUNES: dict(factura(100), **QUEDA), MARTES: QUEDA}
    r = P.calcular(cob, {LUNES: VACIA, MARTES: recibo(100, 0)}, {}, {"C1": "Ana <b>"})
    x = P.para_tablero({"A": r, "AA": {"filas": [], "sin_recibo": []}}, {"A": cob, "AA": {LUNES: {}, MARTES: factura(1, "DOS")}}, {"C1": "Ana <b>"}, D(2026, 3, 20))
    assert x["vendedores"]["UNO SA"] == "Ana <b>" and x["unidades"]["A"]["total"]["quincena"]["real"] == 14
    m = P.mail(x, D(2026, 3, 20))
    assert "En A se cobró a 14 días; lo pactado eran 10." in m["html"] and "Ana &lt;b&gt;" in m["html"] and "Sin cobranzas" in m["html"]


# ---------------------------------------------------------------- caja

def mov(fecha, importe, interno):
    return {"fecha": fecha, "tipo": "O/P", "comprobante": str(interno), "interno": interno, "renglon": 1, "importe": importe, "quien": "", "leyenda": ""}


def foto(*movs):
    return {"desde": "2026-03-01", "ultimo": 1, "caja": list(movs), "recibos": {}}


def caja(contados, viejo=()):
    m = [mov("2026-03-02", -100, 1), mov("2026-03-03", -50, 2), mov("2026-03-04", 1000, 3)]
    aa = {D(2026, 3, 2): foto(), D(2026, 3, 3): foto(m[0]), D(2026, 3, 4): foto(*m[:2]), D(2026, 3, 5): foto(*m), D(2026, 3, 9): foto(*m, *viejo)}
    a = {d: foto() for d in aa}
    saldos = {D(2026, 3, 2): 900, D(2026, 3, 3): 850, D(2026, 3, 4): 1850}
    cierres = [{"fecha": f, "hora": "", "quien": "Ana", "contado": c, "AA": saldos[f], "A": -200, "sobrante": s, "nota": ""} for f, (c, s) in zip(saldos, contados)]
    return cierres, K.controlar(cierres, {"A": a, "AA": aa})


def test_el_saldo_se_arma_con_las_fotos_y_el_sobrante_se_recalcula():
    _, r = caja([(705, 5), (655, 5), (1700, 5)])
    assert [f["sobrante_calculado"] for f in r["filas"]] == [5, 5, 50] and r["filas"][2]["tango"] == {"AA": 1850, "A": -200}
    assert r["control"]["AA"] == {"coinciden": 3, "comparados": 3} and r["hoy"]["esperado"] == 1700


def test_un_salto_grande_va_en_rojo_y_no_arrastra_al_siguiente():
    _, r = caja([(705, 5), (655 + 500000, None), (1655, 5)])
    assert [f["estado"] for f in r["filas"]] == ["verde", "rojo", "verde"] and r["filas"][2]["cambio"] == 0


def test_lo_cargado_tarde_se_muestra_aparte():
    cierres, r = caja([(705, 5), (655, 5), (1655, 5)], viejo=[mov("2026-03-03", -30, 4)])
    p = K.panel(r, K.dias_sin_cierre(cierres, D(2026, 3, 9), es_habil))
    assert p["bloques"][-2]["filas"][0][1] == "03/03" and "2 días hábiles sin cierre" in p["bloques"][0]["items"][0]["pie"]
    assert "Cierre" not in paneles.dibujar(p) or "<table>" in paneles.dibujar(p)


def test_sin_dos_cierres_que_coincidan_no_calcula():
    with pytest.raises(ValueError):
        K.controlar([{"fecha": D(2026, 3, 2), "hora": "", "quien": "", "contado": 1, "AA": 1, "A": 1, "sobrante": 1, "nota": ""}],
                    {e: {D(2026, 3, 2): foto(), D(2026, 3, 3): foto()} for e in ("A", "AA")})


def test_feriados():
    assert not es_habil(D(2026, 12, 25)) and not es_habil(D(2027, 1, 1)) and es_habil(D(2026, 12, 24))


# ---------------------------------------------------------------- cuotas y gastos

def test_conceptos_en_orden():
    assert [Q.concepto(t) for t in ("PERCEP. IVA", "IVA BASE", "IMP. LEY 25413", "SIRCREB", "COMISION X", "OTRA COSA")] == [
        "Percepción de IVA", "IVA", "Impuesto a los débitos y créditos (ley 25.413)", "Ingresos brutos (Sircreb y percepciones)", "Comisiones", "Otros"]


def test_el_excel_dice_que_ya_esta_cargado(tmp_path):
    gasto = {"lado": G.GASTO, "cuenta": "Uno 123", "fecha": D(2026, 3, 10), "concepto": "IVA", "contraparte": "", "comprobante": "", "importe": -1000000}
    carga = {"lado": G.EN_TANGO, "cuenta": "BANCO UNO", "fecha": D(2026, 4, 1), "concepto": "INT Y COMISIONES", "contraparte": "BANCO UNO", "comprobante": "F", "importe": -1000000}
    filas, renglones = Q.gastos([gasto, carga])
    ruta = Q.escribir(str(tmp_path / "x.xlsx"), [], filas, renglones, G.comparar([gasto, carga], D(2026, 4, 20), {"Uno 123": D(2026, 4, 5)}))
    wb = openpyxl.load_workbook(ruta)
    assert [c.value for c in wb["Control por mes"][4]][5] == "Cargado en Tango y coincide"
    assert [c.value for c in wb["Gastos por concepto"][4]][2:6] == ["IVA", 1, 10000, "Cargado en Tango y coincide"]


# ---------------------------------------------------------------- cierre del mes

def cierre(tmp_path, vencido=30e6, cheques=0):
    deuda = lambda v: {"cobrar": {"total": 50e6, "vencido": v}, "pagar": {"total": 9e6, "vencido": 4e6}, "cheques_pasados": cheques / 2, "cantidad_cheques_pasados": 1}
    flujo = {e: {"cobrado": 10e6, "pagado": 4e6, "sueldos": 1e6, "bancos": 1e6, "resultado": 5e6} for e in ("A", "AA")}
    ruta = tmp_path / "n.json"
    ruta.write_text(json.dumps({"flujos": {"2026-02": flujo, "2026-03": flujo}, "deudas": {
        "2026-03-01": {e: deuda(1e6) for e in ("A", "AA")}, "2026-04-01": {e: deuda(vencido) for e in ("A", "AA")}}}))
    return M.leer(str(ruta))


HOY = {"fecha": "2026-04-10", "cobrar": [("Uno", 6e6), ("Dos", 4e6)], "pagar": [("Tres", 2e6)], "cobrar_vencido": 10e6, "pagar_vencido": 2e6}


def test_cierre_suma_las_dos_empresas_y_ordena_por_plata(tmp_path):
    x = M.armar(cierre(tmp_path, cheques=20e6), HOY, {"real": 45.4, "pactado": 30.0, "monto": 100e6})
    assert (x["mes"], x["anterior"], x["filas"][0][2], x["filas"][4][1:]) == ("marzo", "febrero", 20e6, [2e6, 60e6, 10e6])
    assert [d["titulo"][:9] for d in x["decisiones"]] == ["A quién s", "Hasta cuá", "Qué se ha"] and x["decisiones"][1]["importe"] == "$50,0 M"


def test_una_regla_que_no_se_cumple_no_aparece(tmp_path):
    x = M.armar(cierre(tmp_path, vencido=0), HOY, None)
    assert [d["titulo"] for d in x["decisiones"]] == ["A qué proveedor se le paga primero"]
