"""Los gastos del banco se comparan por mes contra la carga única de Tango. Todo inventado."""
import datetime as dt

from lector import gastos_banco as G


def gasto(cuenta, fecha, pesos, texto="IVA"):
    return {"lado": G.GASTO, "cuenta": cuenta, "fecha": fecha, "concepto": texto, "contraparte": "", "comprobante": "", "importe": -pesos * 100}


def tango(cuenta, fecha, pesos, texto, contraparte="BANCO X"):
    return {"lado": G.EN_TANGO, "cuenta": cuenta, "fecha": fecha, "concepto": texto, "contraparte": contraparte, "comprobante": "FPR 1", "importe": -pesos * 100}


NOV, FIN = dt.date(2026, 11, 12), dt.date(2026, 12, 9)


def estados(detalle, hoy=dt.date(2026, 12, 16), hasta=FIN):
    return {(x["banco"], x["mes"]): (x["estado"], x["diferencia"]) for x in G.comparar(detalle, hoy, {"Uno 123": hasta, "BBVA 9": hasta})}


def test_la_carga_unica_y_la_de_ingresos_brutos_cubren_el_mes():
    d = [gasto("Uno 123", NOV, 60000), gasto("Uno 123", NOV, 40000, "SIRCREB"),
         tango("BANCO UNO", dt.date(2026, 12, 1), 60000, "INT Y COMISIONES"), tango("BANCO UNO", dt.date(2026, 12, 1), 40000, "SIRCREB NOV", "")]
    assert estados(d) == {("Uno", "2026-11"): ("cargado", 0.0)}


def test_lo_que_falta_y_lo_que_sobra():
    d = [gasto("Uno 123", NOV, 100000), tango("BANCO UNO", dt.date(2026, 12, 1), 70000, "INT Y COMISIONES")]
    assert estados(d)[("Uno", "2026-11")] == ("falta", 30000.0)
    d[1]["importe"] = -15000000
    assert estados(d)[("Uno", "2026-11")] == ("de mas", -50000.0)


def test_una_cuota_o_una_venta_de_cheques_no_es_la_carga_del_mes():
    d = [gasto("Uno 123", NOV, 100000), tango("BANCO UNO", dt.date(2026, 12, 1), 100000, "PRESTAMO BCO UNO"),
         tango("BANCO UNO", dt.date(2026, 11, 20), 100000, "INT. VTA VALORES")]
    assert estados(d)[("Uno", "2026-11")][0] == "falta"


def test_mes_sin_terminar_o_sin_extracto():
    d = [gasto("Uno 123", NOV, 100000)]
    assert estados(d, hoy=dt.date(2026, 12, 9))[("Uno", "2026-11")][0] == "pendiente"
    assert estados(d, hasta=dt.date(2026, 11, 15))[("Uno", "2026-11")][0] == "sin extracto"


def test_un_banco_que_en_tango_se_llama_distinto():
    d = [gasto("BBVA 9", NOV, 100000), tango("BANCO FRANCES CTA", dt.date(2026, 12, 1), 100000, "COMISIONES")]
    assert estados(d)[("BBVA", "2026-11")][0] == "cargado"


def test_en_palabras():
    d = [gasto("Uno 123", NOV, 100000), gasto("BBVA 9", NOV, 50000), tango("BANCO UNO", dt.date(2026, 12, 1), 70000, "INT Y COMISIONES"),
         tango("BANCO FRANCES", dt.date(2026, 12, 1), 50000, "COMISIONES"), gasto("Uno 123", dt.date(2026, 12, 3), 9000)]
    frases, revisar = G.en_palabras(G.comparar(d, dt.date(2026, 12, 16), {"Uno 123": FIN, "BBVA 9": FIN}), lambda c: "$ %d" % (c // 100))
    assert frases == ["Noviembre: cargados en Tango y coinciden: BBVA; Uno: en Tango faltan $ 30000.", "Diciembre: van $ 9000, se cargan juntos a principio de enero."]
    assert revisar == ["Uno"]


def test_sin_ninguna_carga_en_tango_no_esta_cargado():
    d = [gasto("Uno 123", NOV, 3000)]                 # menos que la tolerancia, pero en Tango no hay nada
    assert estados(d)[("Uno", "2026-11")] == ("falta", 3000.0)


def test_si_en_el_banco_se_compensan_tampoco_esta_cargado():
    d = [gasto("Uno 123", NOV, 30000), gasto("Uno 123", NOV, -30000, "DEVOLUCION IVA")]
    assert estados(d)[("Uno", "2026-11")] == ("sin carga", 0.0)
    plata = lambda c: "$ %d" % (c // 100)
    frases, revisar = G.en_palabras(G.comparar(d, dt.date(2026, 12, 16), {"Uno 123": FIN}), plata)
    assert "no hay ninguna carga" in frases[0] and revisar == ["Uno"]
    # antes del 10 todavía no falta nada, y no se escribe "van $ 0"
    assert G.en_palabras(G.comparar(d, dt.date(2026, 12, 9), {"Uno 123": FIN}), plata) == ([], [])


def test_si_las_devoluciones_superan_a_los_gastos_dice_cuanto():
    d = [gasto("Uno 123", NOV, 30000), gasto("Uno 123", NOV, -40000, "DEVOLUCION IVA")]
    frases, revisar = G.en_palabras(G.comparar(d, dt.date(2026, 12, 16), {"Uno 123": FIN}), lambda c: "$ %d" % (c // 100))
    assert frases == ["Noviembre: Uno: en Tango no hay ninguna carga; en el banco las devoluciones superan a los gastos por $ 10000."]
    assert revisar == ["Uno"]
