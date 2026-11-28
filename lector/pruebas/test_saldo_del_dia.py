"""Cierres y depósitos: ejemplos inventados, sin acceder a bancos."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lector import extractos as e


class SaldoDelDia(unittest.TestCase):
    def mov(self, importe, saldo, cuenta="cuenta-ejemplo"):
        return e._mov(dt.date(2026, 1, 5), "Ejemplo", importe, saldo, cuenta, "pdf")

    def procesar(self, grupos, explicito=None):
        with tempfile.TemporaryDirectory() as tmp:
            banco = Path(tmp) / "ejemplo"
            banco.mkdir()
            lecturas = {}
            for i, grupo in enumerate(grupos):
                ruta = banco / f"{i}.pdf"
                ruta.touch()
                lecturas[str(ruta)] = dict(cuenta="cuenta-ejemplo", movimientos=grupo,
                                          archivo=ruta.name, saldos_por_dia=explicito or {})
            cfg = {"ejemplo": dict(nombre="Banco ejemplo", pdf=lambda r: lecturas[r], planilla=None)}
            with patch.object(e, "BANCOS", cfg):
                return e.procesar(tmp)["saldos"]

    def test_inverso_mismo_dia(self):
        self.assertEqual(self.procesar([[self.mov(-20, 130), self.mov(50, 150),
                                        self.mov(100, 100)]])[0]["saldo"], 130)

    def test_dos_archivos_y_cierre_cero(self):
        self.assertEqual(self.procesar([[self.mov(-150, 0)],
                                       [self.mov(90, 100), self.mov(50, 150)]])[0]["saldo"], 0)

    def test_hueco_conserva_ultimo(self):
        self.assertEqual(self.procesar([[self.mov(-20, 130), self.mov(100, 100)]])[0]["saldo"], 100)

    def test_sin_saldo_conserva_ultimo(self):
        self.assertEqual(self.procesar([[self.mov(-20, 130), self.mov(5, None),
                                        self.mov(50, 150)]])[0]["saldo"], 150)

    def test_ida_y_vuelta_conserva_ultimo(self):
        self.assertEqual(self.procesar([[self.mov(-50, 100), self.mov(50, 150)]])[0]["saldo"], 150)

    def test_saldo_explicito_manda(self):
        self.assertEqual(self.procesar([[self.mov(100, 100), self.mov(50, 150)]],
                                      {dt.date(2026, 1, 5): 777})[0]["saldo"], 777)

    def test_centavos_y_cuentas_separadas(self):
        filas = self.procesar([[self.mov(.2, .3), self.mov(.1, .1),
                                self.mov(7, 7, "otra-cuenta")]])
        self.assertEqual({r["cuenta"]: r["saldo"] for r in filas},
                         {"cuenta-ejemplo": .3, "otra-cuenta": 7})

    def test_deposito(self):
        mov = dict(concepto="Dep.efvo.autoservicio Ticket: 123456", importe=100)
        self.assertEqual(e.clasificar(mov, None),
                         ("Ingreso", "Cobranza Facturas", "Efectivo", False, ""))
        mov["importe"] = -100
        self.assertNotEqual(e.clasificar(mov, None)[1], "Cobranza Facturas")


if __name__ == "__main__":
    unittest.main()
