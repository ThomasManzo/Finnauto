"""Datos inventados: lo que calcula lector/cruce_mail.py para el mail nuevo de los miércoles (tarea 160)."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

import openpyxl
from lector import cruce_mail as cm
from lector.pruebas.test_cruce_semanal import CruceSemanal, D


def mov(dia, importe, texto="MOV", cuenta="X 1"):
    return {"cuenta": cuenta, "fecha": dt.date(2026, 9, dia), "c": importe, "texto": texto}


class Reglas(unittest.TestCase):
    def test_nombre_corto(self):
        self.assertEqual(cm.nombre_corto("Banco Uno".replace(" ", "") + " 001-234567/8"), "BancoUno ··5678")

    def test_anulaciones(self):
        m = [mov(10, -500, "TRANSF UNO"), mov(11, 500, "Anulacion de transf UNO"),       # se cancelan
             mov(12, -700, "PAGO"), mov(12, 700, "COBRO"),                            # nadie dice que sea anulación
             mov(1, -900, "PAGO"), mov(20, 900, "REVERSA"),                           # muy lejos
             mov(15, -300, "PAGO", "X 2"), mov(15, 300, "ANUL PAGO", "X 1")]          # otra cuenta
        self.assertEqual(cm.anulaciones(m), {0, 1})
        # mismo importe, pero nada dice que sea la misma operación: queda para cargar
        self.assertEqual(cm.anulaciones([mov(10, -500, "TRANSF UNO"), mov(11, 500, "Anulacion de transf DOS")]), set())
        self.assertEqual(cm.anulaciones([mov(10, -500, "DEBITO CUOTA 6"), mov(11, 500, "ANUL DEBITO CUOTA 7")]), set())
        self.assertEqual(cm.anulaciones([mov(10, -500, "PRESTAMO 123 CUOTA 7"), mov(11, 500, "ANUL DEBITO CUOTA 7")]), {0, 1})
        con = lambda cuit, *x: dict(mov(*x), cuit=cuit)
        self.assertEqual(cm.anulaciones([con("1", 10, -500, "PAGO UNO"), con("2", 11, 500, "ANUL PAGO UNO")]), set())
        self.assertEqual(len(cm.anulaciones([con("1", 10, -500, "PAGO"), con("1", 11, 500, "REVERSA")])), 2)
        self.assertEqual(cm.anulaciones([con("1", 10, -500, "DEBITO CUOTA 6"), con("1", 11, 500, "ANUL DEBITO CUOTA 7")]), set())     # mismo CUIT, otra cuota
        self.assertEqual(cm.anulaciones([con("1", 10, -500, "PRESTAMO 11 CUOTA 7"), con("1", 11, 500, "ANUL PRESTAMO 22 CUOTA 7")]), set())
        # tres débitos iguales y dos anulaciones: queda uno para cargar
        m = [mov(10, -5, "LUZ")] * 3 + [mov(10, 5, "ANULACION LUZ")] * 2
        self.assertEqual(len(cm.anulaciones(m)), 4)

    def test_errores_contestados_y_cancelados(self):
        def r(tipo, comp, c):
            return {"lado": "Tango", "motivo": "fecha imposible 01/01/2036", "tipo": tipo, "comprobante": comp, "c": c, "cod": 5}
        inf = [{"revisar": [r("REC", "A1/0", 100), r("REV", "A2/0", -100), r("REC", "A3/0", 200), r("REC", "A4/0", 300)],
                "solo_banco": []}]
        textos = cm.errores_nuevos(inf, {"A3/0"}, str, str)
        self.assertEqual(len(textos), 1)
        self.assertIn("A4/0", textos[0])

    def test_contestados_desde_drive(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(cm.leer_contestados(t), set())
            Path(t, cm.CONTESTADOS).write_text(json.dumps([{"comprobante": " A1/0 "}]), encoding="utf-8")
            self.assertEqual(cm.leer_contestados(t), {"A1/0"})

    def test_fecha_del_nombre(self):
        hoy = dt.date(2027, 1, 4)
        self.assertEqual(cm._fecha_del_nombre("Banco 28.12.1", hoy), dt.date(2026, 12, 28))
        self.assertEqual(cm._fecha_del_nombre("Movimientos 2027-01-03", hoy), dt.date(2027, 1, 3))
        self.assertEqual(cm._fecha_del_nombre("Banco 28.12.25", hoy), dt.date(2025, 12, 28))        # dice el año
        self.assertEqual(cm._fecha_del_nombre("Estado 30-11 AL 12-12-2026", hoy), dt.date(2026, 12, 12))
        self.assertEqual(cm._fecha_del_nombre("Del 2026-12-01 al 2026-12-16", hoy), dt.date(2026, 12, 16))
        self.assertIsNone(cm._fecha_del_nombre("Banco 28.12.27", hoy))                              # futuro: no es del año anterior
        self.assertIsNone(cm._fecha_del_nombre("Banco 31.02", hoy))
        self.assertIsNone(cm._fecha_del_nombre("Resumen", hoy))

    def test_cobertura(self):
        with tempfile.TemporaryDirectory() as t:
            sheet = str(Path(t, "para_pegar_bancos_2026-10-07.xlsx"))
            wb = openpyxl.Workbook()
            wb.active.title = "Saldos Bancarios"
            wb.active.append(["Fecha", "Banco", "Cuenta / Nro"])
            wb.active.append([D(2026, 10, 6), "UNO", "11-1"])
            wb.save(sheet)
            Path(t, "resumen_bancos_2026-10-07.md").write_text("- `Dos 30.09.xlsx` · cuenta 22 / 2 · 3 movimientos\n- `X 05.10.xlsx` · cuenta 444 · 1 movimientos\n", encoding="utf-8")
            hasta = cm.cobertura(t, sheet, ["UNO 111", "DOS 222", "TRES 333"], {"UNO 111": dt.date(2026, 9, 1)}, dt.date(2026, 10, 7))
            igual = cm.cobertura(t, sheet, ["CUATRO 444", "CINCO 444", "SEIS 111"], {}, dt.date(2026, 10, 7))
            self.assertEqual(set(igual.values()), {None})            # número repetido, o de otro banco: no se adivina
            # El mismo número en dos bancos: el resumen dice de cuál es cada archivo.
            Path(t, "resumen_bancos_2026-10-07.md").write_text("### CUATRO · 1 movimientos\n- `X 05.10.xlsx` · cuenta 444 · 1 movimientos\n### SIETE · 1 movimientos\n- `Y 06.10.xlsx` · cuenta 555 · 1 movimientos\n", encoding="utf-8")
            por_banco = cm.cobertura(t, sheet, ["CUATRO 444", "CINCO 444", "OCHO 555"], {}, dt.date(2026, 10, 7))
            self.assertEqual(por_banco, {"CUATRO 444": dt.date(2026, 10, 5), "CINCO 444": None, "OCHO 555": None})
            self.assertEqual(hasta, {"UNO 111": dt.date(2026, 10, 6), "DOS 222": dt.date(2026, 9, 30), "TRES 333": None})


class DePuntaAPunta(CruceSemanal):
    """Con el cruce completo. Hereda también las pruebas del mail de siempre: tienen que seguir dando igual."""

    def test_anulacion_afuera_y_viejo_intacto(self):
        self.banco(D(2026, 9, 28), "GALICIA 111", -24000.0, "CUOTA 7", "Prestamo")
        self.banco(D(2026, 9, 29), "GALICIA 111", 24000.0, "ANUL DEBITO CUOTA 7", "Prestamo")
        self.banco(D(2026, 9, 15), "GALICIA 111", -300.0, "PAGO SIN CARGAR", "Proveedores")
        _, d, _ = self.correr("2026-09-30")                                    # semana anterior
        rc, d, excel = self.correr()
        self.assertEqual(rc, 0)
        self.assertEqual(d["falta_total"]["cantidad"], 3)                      # el mail de siempre no cambia
        self.assertNotIn("Se anulan entre sí", excel.sheetnames)
        n = d["nuevo"]
        self.assertEqual(n["anuladas"], 2)
        self.assertEqual([(s["fecha"], s["cantidad"]) for s in n["semanas"]], [("2026-09-30", 1), ("2026-10-07", 1)])
        nuevo = openpyxl.load_workbook(Path(self.tmp.name, "salida", n["archivo"]))
        self.assertEqual(nuevo["Falta cargar en Tango"].max_row, 2)
        self.assertEqual(nuevo["Se anulan entre sí"].max_row, 3)


del CruceSemanal    # si no, unittest lo corre dos veces


if __name__ == "__main__":
    unittest.main()
