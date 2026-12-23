"""Cambio de año: una factura impaga no puede dejar de sumar porque pasó el 31/12.

Datos inventados, sin Drive ni nada del cliente. Se leen las MISMAS listas con fecha
31/12 y con fecha 04/01: lo que se debe tiene que dar igual en las dos corridas.
"""
import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import openpyxl
from lector import tango


# (número, vencimiento, importe). Solo la primera es "deuda vieja" para el catálogo de NAVAR.
FACTURAS = [("1", "2025-12-31", 1000), ("2", "2026-01-01", 200), ("3", "2026-03-10", 30), ("4", "2027-02-15", 4)]


class CorteDeudaVieja(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.carpeta = Path(tmp.name)
        for empresa in ("A", "AA"):
            self.export(empresa + " cobranzas.xlsx", "Cód. cliente")
            self.export(empresa + " pagos.xlsx", "Cód. proveedor")

    def export(self, nombre, columna_codigo):
        wb = openpyxl.Workbook()
        wb.active.append([columna_codigo, "Razón social", "Fecha de emisión", "Fecha de vencimiento",
                          "Total al vencimiento", "Total pendiente", "Nro. comprobante"])
        for nro, venc, importe in FACTURAS:
            v = dt.date.fromisoformat(venc)
            wb.active.append(["X", "Inventado", v - dt.timedelta(days=30), v, importe, importe, nro])
        wb.save(self.carpeta / nombre)
        wb.close()

    def suma(self, lista, hoy):
        """Lo que entra a los números (sin REVISAR), por empresa."""
        filas = tango.procesar(str(self.carpeta), "navar", hoy)["listas"][lista]
        return {e: sum(f["Saldo Pendiente"] for f in filas if f["Empresa"] == e
                       and not f["Observaciones"].startswith("REVISAR:")) for e in ("A", "AA")}

    def test_cambiar_de_anio_no_borra_deuda(self):
        for lista in ("cobrar", "pagar"):
            for hoy in ("2026-12-31", "2027-01-01", "2027-01-04", "2027-12-31", "2028-01-03"):
                with self.subTest(lista=lista, hoy=hoy):
                    self.assertEqual({"A": 234, "AA": 234}, self.suma(lista, hoy))

    def test_lo_anterior_a_la_fecha_sigue_marcado(self):
        filas = tango.procesar(str(self.carpeta), "navar", "2027-01-04")["listas"]["pagar"]
        marcadas = [f for f in filas if f["Observaciones"].startswith("REVISAR: deuda vieja")]
        self.assertEqual([1000, 1000], [f["Saldo Pendiente"] for f in marcadas])

    def test_sin_fecha_en_el_catalogo_cuenta_un_anio(self):
        self.assertEqual(dt.date(2026, 1, 4), tango.corte_deuda_vieja({}, dt.date(2027, 1, 4)))

    def test_fecha_mal_escrita_avisa(self):
        with self.assertRaisesRegex(ValueError, "deuda_vieja_antes_de"):
            tango.corte_deuda_vieja({"deuda_vieja_antes_de": "01/01/2026"}, dt.date(2027, 1, 4))


if __name__ == "__main__":
    unittest.main()
