# -*- coding: utf-8 -*-
"""Pruebas sin red y con datos inventados para la bajada de Tango Live."""

import io
import os
import json
import tempfile
import datetime
import unittest
from contextlib import redirect_stdout
from unittest import mock
from urllib.parse import urlparse, parse_qs

from ingestas import tango_live as live
from lector import tango
from lector import tesoreria_aa


class RespuestaInventada:
    def __init__(self, cuerpo, status=200):
        self.status = status
        self._cuerpo = cuerpo.encode("utf-8")

    def read(self):
        return self._cuerpo

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def cuerpo(filas, total=None, sigue=False, pagina=0, succeeded=True, exception=None):
    return json.dumps({
        "resultData": {
            "list": filas,
            "pageIndex": pagina,
            "pageSize": len(filas),
            "totalCount": len(filas) if total is None else total,
            "totalPages": 2 if sigue else 1,
            "hasPreviousPage": pagina > 0,
            "hasNextPage": sigue,
        },
        "message": None if succeeded else "consulta rechazada",
        "exceptionInfo": exception,
        "succeeded": succeeded,
    })


def venta(**cambios):
    fila = {"FECHA_DE_EMISION": "2026-09-01T00:00:00", "TIPO_COMPROBANTE": "FAC", "NRO_COMPROBANTE": "A0001",
            "COD_CLIENTE": "C1", "RAZON_SOCIAL": "Cliente inventado", "COD_VENDEDOR": "7",
            "NOMBRE_VENDEDOR": "Vendedor inventado", "COD_ARTICULO": "P1", "DESCRIPCION": "Producto inventado",
            "NOMBRE_PROVINCIA_CLIENTE": "Chaco", "CANTIDAD": 2, "TOTAL": 1000, "TOTAL_BONIFICADO": 100}
    fila.update(cambios)
    return fila


class VentasTest(unittest.TestCase):
    """Tarea 189: las ventas bajan aparte de las once y nunca les cambian el resultado."""

    HOY = "2026-09-28"

    def setUp(self):
        self.cfg = live.perfil("navar")
        self.pedidas = []

    def correr(self, raiz, args=(), ventas=None, resto=None, hora=None):
        """Corre la bajada entera con una Live inventada. Devuelve (código, partes, log)."""
        def bajar(cfg, tok, empresa, consulta, *_):
            self.pedidas.append((empresa, consulta))
            respuesta = ventas if consulta == "ventas" else resto
            if isinstance(respuesta, Exception):
                raise respuesta
            return list(respuesta or [])
        real = live._escribir_parte_tango

        def escribir(*a, **k):
            k["ahora"] = datetime.datetime(2026, 9, 28, 10, 31).astimezone()
            return real(*a, **k)
        with mock.patch.object(live, "token", return_value="ficticio"), \
                mock.patch.object(live, "bajar", side_effect=bajar), \
                mock.patch.object(live, "_escribir_parte_tango", side_effect=escribir), \
                redirect_stdout(io.StringIO()) as salida:
            rc = live.main(["--destino", raiz, "--hoy", self.HOY] + list(args))
        partes = {}
        for parte in (live.PARTE_DIARIO, live.PARTE_VENTAS):
            ruta = os.path.join(raiz, "_para la Sheet", parte)
            if os.path.exists(ruta):
                with open(ruta, encoding="utf-8") as f:
                    partes[parte] = f.read().splitlines()[1:]
        return rc, partes, salida.getvalue()

    def test_baja_las_dos_despues_de_las_once_y_con_los_nombres_del_export(self):
        with tempfile.TemporaryDirectory() as raiz:
            rc, partes, _ = self.correr(raiz, ventas=[venta(), venta(ID_GVA12=5)])
            self.assertEqual(0, rc)
            self.assertEqual({live.PARTE_DIARIO: ["11 de 11"], live.PARTE_VENTAS: ["2 de 2"]}, partes)
            self.assertEqual([("A", "ventas"), ("AA", "ventas")], self.pedidas[-2:])
            self.assertEqual(13, len(self.pedidas))
            import openpyxl
            for empresa in ("A", "AA"):
                ruta = os.path.join(raiz, "Ventas %s detalle" % empresa, "%s ventas detalle %s.xlsx" % (empresa, self.HOY))
                libro = openpyxl.load_workbook(ruta)
                filas = list(libro.active.iter_rows(values_only=True))
                libro.close()
                self.assertEqual([c for c, _, _ in live.COLUMNAS_EXPORT["ventas"]] + ["ID_GVA12"], list(filas[0]))
                self.assertEqual(datetime.datetime(2026, 9, 1), filas[1][0])
                self.assertEqual(3, len(filas))

    def test_si_fallan_las_ventas_el_parte_del_aviso_no_cambia(self):
        with tempfile.TemporaryDirectory() as raiz:
            rc, partes, _ = self.correr(raiz, ventas=RuntimeError("se cortó ficticio"))
            self.assertEqual(1, rc)
            self.assertEqual(["11 de 11"], partes[live.PARTE_DIARIO])
            self.assertEqual("0 de 2", partes[live.PARTE_VENTAS][0])
            self.assertNotIn("ficticio", " ".join(partes[live.PARTE_VENTAS]))

    def test_cada_tanda_se_reintenta_sola(self):
        with tempfile.TemporaryDirectory() as raiz:
            self.correr(raiz, ventas=RuntimeError("se cortó"))
            self.pedidas.clear()
            _, partes, _ = self.correr(raiz, ["--si-falta"], ventas=[venta()])
            self.assertEqual([("A", "ventas"), ("AA", "ventas")], self.pedidas)
            self.assertEqual({live.PARTE_DIARIO: ["11 de 11"], live.PARTE_VENTAS: ["2 de 2"]}, partes)
            self.pedidas.clear()
            self.assertEqual(0, self.correr(raiz, ["--si-falta"])[0])
            self.assertEqual([], self.pedidas)

    def test_las_ventas_esperan_a_las_once(self):
        with tempfile.TemporaryDirectory() as raiz:
            rc, partes, _ = self.correr(raiz, ventas=[venta()], resto=RuntimeError("se cortó"))
            self.assertEqual((1, 11), (rc, len(self.pedidas)))
            self.assertEqual([live.PARTE_DIARIO], list(partes))
            self.pedidas.clear()
            with mock.patch.object(live, "_bajada_completa_hoy", wraps=live._bajada_completa_hoy) as mirar:
                rc, partes, _ = self.correr(raiz, ["--si-falta"], ventas=[venta()])
            self.assertEqual((0, 13), (rc, len(self.pedidas)))
            self.assertEqual([live.PARTE_DIARIO, live.PARTE_VENTAS], [x.args[2] for x in mirar.call_args_list])

    def test_si_en_el_perfil_falta_una_empresa_no_se_da_por_completa(self):
        with tempfile.TemporaryDirectory() as raiz:
            with mock.patch.object(live, "pendientes_aparte", return_value=[("A", "ventas", 1)]):
                _, partes, _ = self.correr(raiz, ventas=[venta()])
                self.assertEqual(["1 de 2"], partes[live.PARTE_VENTAS])
                self.pedidas.clear()
                self.correr(raiz, ["--si-falta"], ventas=[venta()])
                self.assertEqual([("A", "ventas")], self.pedidas)

    def test_acepta_otros_nombres_y_dice_cuales_faltan(self):
        fila = venta()
        fila["NOMBRE_PROVINCIA"] = fila.pop("NOMBRE_PROVINCIA_CLIENTE")
        fila["DESCRIPCION_ARTICULO"] = fila.pop("DESCRIPCION")
        filas, columnas, _, _ = live.preparar_filas("ventas", "A", [fila])
        self.assertEqual([c for c, _, _ in live.COLUMNAS_EXPORT["ventas"]], columnas)
        self.assertEqual(("Chaco", "Producto inventado"), (filas[0]["Nombre provincia (cliente)"], filas[0]["Descripción"]))
        del fila["TOTAL"]
        fila["IMPORTE_RARO"] = 1
        with self.assertRaisesRegex(RuntimeError, r"faltan columnas \(TOTAL\).*IMPORTE_RARO"):
            live.preparar_filas("ventas", "A", [fila])
        with self.assertRaisesRegex(RuntimeError, r"faltan columnas \(TOTAL\)"):       # falta en un solo renglón
            live.preparar_filas("ventas", "A", [venta(), fila])
        mezcla = venta(DESCRIPCION_ARTICULO="Cheque inventado")
        del mezcla["DESCRIPCION"]
        self.assertEqual(["Producto inventado", "Cheque inventado"],
                         [f["Descripción"] for f in live.preparar_filas("ventas", "A", [venta(), mezcla])[0]])
        with self.assertRaisesRegex(RuntimeError, "dos columnas"):
            live.preparar_filas("ventas", "A", [dict(mezcla, DESC_ARTICULO="Otra")])
        with self.assertRaisesRegex(RuntimeError, "vacías"):
            live.preparar_filas("ventas", "A", [])

    def test_el_error_de_columnas_entra_entero_en_su_parte_y_sin_datos(self):
        fila = venta(RAZON_SOCIAL="NOMBRE QUE NO DEBE SALIR")
        del fila["TOTAL_BONIFICADO"]
        with tempfile.TemporaryDirectory() as raiz:
            _, partes, _ = self.correr(raiz, ventas=[fila])
        renglon = partes[live.PARTE_VENTAS][1]
        self.assertIn("faltan columnas (TOTAL_BONIFICADO)", renglon)
        self.assertTrue(renglon.endswith("CANTIDAD, TOTAL"), renglon)
        self.assertNotIn("NO DEBE SALIR", renglon)

    def test_la_plataforma_reconoce_los_nombres(self):
        ruta = os.path.join(live.BASE_REPO, "plataforma", "datos", "adaptadores", "tango_excel.py")
        with open(ruta, encoding="utf-8") as f:
            bloque = f.read().split("    'Tango_ventas': {")[1].split("},")[0]
        self.assertEqual({c for c, _, _ in live.COLUMNAS_EXPORT["ventas"]},
                         {par.split("': '")[1].rstrip("'") for par in __import__("re").findall(r"'\w+': '[^']+'", bloque)})


class TangoLiveTest(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "url": "http://tango-inventado:17000",
            "empresas": {"A": 13, "AA": 56},
            "consultas": {
                "cobranzas": 101,
                "pagos": 102,
                "cheques_terceros": 103,
                "cheques_propios": 104,
                "movimientos_tesoreria": 105,
                "detalle_tesoreria": 106,
            },
            "consultas_personalizadas": {
                "A": {"cobranzas": 10, "pagos": 11, "cheques_terceros": 12,
                      "cheques_propios": 13, "movimientos_tesoreria": 19,
                      "detalle_tesoreria": 21},
                "AA": {"cobranzas": 14, "pagos": 15, "cheques_terceros": 16,
                       "movimientos_tesoreria": 17, "detalle_tesoreria": 22},
            },
            "dias_atras": {"cheques_propios": 60, "movimientos_tesoreria_A": 400,
                           "detalle_tesoreria": 120},
        }

    def test_url_headers_timeout_y_paginacion(self):
        respuestas = [
            RespuestaInventada(cuerpo([{"N": 1}], total=2, sigue=True, pagina=0)),
            RespuestaInventada(cuerpo([{"N": 2}], total=2, sigue=False, pagina=1)),
        ]
        pedidos = []

        def abrir(req, timeout):
            pedidos.append((req, timeout))
            return respuestas.pop(0)

        with mock.patch.object(live.urllib.request, "urlopen", side_effect=abrir):
            filas = live.bajar(
                self.cfg, "token-inventado", "A", "cobranzas", 101, "", "")

        self.assertEqual([{"N": 1}, {"N": 2}], filas)
        self.assertEqual(2, len(pedidos))
        for indice, (req, timeout) in enumerate(pedidos):
            url = urlparse(req.full_url)
            query = parse_qs(url.query, keep_blank_values=True)
            self.assertEqual("/Api/GetApiLiveQueryData", url.path)
            self.assertEqual(["101"], query["process"])
            self.assertEqual([""], query["fromDate"])
            self.assertEqual([""], query["toDate"])
            self.assertEqual(["5000"], query["pageSize"])
            self.assertEqual([str(indice)], query["pageIndex"])
            self.assertEqual(["10"], query["customQuery"])
            headers = {k.lower(): v for k, v in req.headers.items()}
            self.assertEqual("token-inventado", headers["apiauthorization"])
            self.assertEqual("13", headers["company"])
            self.assertEqual(300, timeout)

    def test_custom_query_es_obligatoria_y_el_rango_propio_es_sesenta_dias(self):
        cfg = dict(self.cfg)
        cfg["consultas_personalizadas"] = {"A": {}}
        with self.assertRaisesRegex(RuntimeError, "falta la consulta personalizada"):
            live.armar_url(cfg, "A", "cobranzas", 101, "", "")
        desde, hasta = live.rango_fechas(
            self.cfg, datetime.date(2026, 9, 25), "cheques_propios")
        self.assertEqual("27/07/2026", desde)
        self.assertEqual("", hasta)
        self.assertEqual(("", ""), live.rango_fechas(
            self.cfg, datetime.date(2026, 9, 25), "cobranzas"))

    def test_tesorerias_rangos_y_destinos_separados(self):
        hoy = datetime.date(2026, 9, 29)
        self.assertEqual(("25/08/2025", ""), live.rango_fechas(
            self.cfg, hoy, "movimientos_tesoreria", "A"))
        self.assertEqual(("", ""), live.rango_fechas(
            self.cfg, hoy, "movimientos_tesoreria", "AA"))
        self.cfg["dias_atras"]["movimientos_tesoreria_A"] = 30
        self.assertEqual(("30/08/2026", ""), live.rango_fechas(
            self.cfg, hoy, "movimientos_tesoreria", "A"))
        with tempfile.TemporaryDirectory() as raiz:
            con_tilde = os.path.join(raiz, "Tesorería AA")
            os.makedirs(con_tilde)
            self.assertEqual(con_tilde, live.carpeta_consulta(raiz, "movimientos_tesoreria", "AA"))
            carpeta_a = live.carpeta_consulta(raiz, "movimientos_tesoreria", "A")
            self.assertEqual(os.path.join(raiz, "Tesoreria A"), carpeta_a)
            ruta = os.path.join(carpeta_a, "A movimientos tesoreria 2026-09-29.xlsx")
            with mock.patch.object(live, "bajar", return_value=[]):
                live.bajar_y_escribir(self.cfg, "ficticio", "A", "movimientos_tesoreria",
                                     105, ruta, "30/08/2026", "")
            self.assertTrue(os.path.isfile(ruta))
            self.assertEqual([], os.listdir(con_tilde))

    def test_total_incompleto_no_escribe_archivo(self):
        respuesta = RespuestaInventada(cuerpo([{"RAZON_SOCIAL": "Ejemplo"}], total=2))
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "salida.xlsx")
            with mock.patch.object(live.urllib.request, "urlopen", return_value=respuesta):
                with self.assertRaisesRegex(RuntimeError, "descarga incompleta"):
                    live.bajar_y_escribir(
                        self.cfg, "token", "A", "cobranzas", 101, ruta,
                        "", "")
            self.assertFalse(os.path.exists(ruta))

    def test_html_y_error_de_live_son_claros(self):
        with self.assertRaisesRegex(RuntimeError, "dirección no es la de la API"):
            live._respuesta("<html><body>Iniciando...</body></html>", "http://ejemplo")
        with self.assertRaisesRegex(RuntimeError, "succeeded=false"):
            live._respuesta(cuerpo([], succeeded=False), "http://ejemplo")
        with self.assertRaisesRegex(RuntimeError, "exceptionInfo"):
            live._respuesta(cuerpo([], exception="error inventado"), "http://ejemplo")

    def test_encabezados_y_codigos_de_las_cinco_consultas(self):
        casos = {
            "cobranzas": (
                {"TIPO_COMPROBANTE": "FAC", "NRO_COMPROBANTE": "0001",
                 "FECHA_DE_EMISION": "2026-09-01T00:00:00",
                 "FECHA_DE_VENCIMIENTO": "2026-10-01T00:00:00", "COD_CLIENTE": "C1",
                 "RAZON_SOCIAL": "Cliente ejemplo", "DESCRIPCION_CONDICION_DE_VENTA": "Contado",
                 "IMPORTE_AL_VENCIMIENTO_CTE": 1500, "IMPORTE_PENDIENTE_CTE": 1200,
                 "CAMPO_EXTRA": "se conserva"},
                {"Tipo comprobante": "FAC", "Nro. comprobante": "0001",
                 "Fecha de emisión": "2026-09-01T00:00:00", "Cód. cliente": "C1",
                 "Fecha de vencimiento": "2026-10-01T00:00:00", "Razón social": "Cliente ejemplo",
                 "Descripción condición de venta": "Contado",
                 "Importe al Vencimiento (CTE)": 1500,
                 "Importe Pendiente (CTE)": 1200, "CAMPO_EXTRA": "se conserva"}),
            "pagos": (
                {"TIPO_DE_COMPROBANTE": "FAC", "NRO_COMPROBANTE": "0099",
                 "FECHA_DE_EMISION": "2026-09-02T00:00:00",
                 "FECHA_DE_VENCIMIENTO": "2026-10-02T00:00:00", "COD_PROVEEDOR": "P1",
                 "RAZON_SOCIAL": "Proveedor ejemplo", "TOTAL_AL_VENCIMIENTO_CTE": 2500,
                 "TOTAL_PENDIENTE_CTE": 2300},
                {"Tipo de comprobante": "FAC", "Nro. comprobante": "0099",
                 "Fecha de emisión": "2026-09-02T00:00:00", "Cód. proveedor": "P1",
                 "Fecha de vencimiento": "2026-10-02T00:00:00", "Razón social": "Proveedor ejemplo",
                 "Total al vencimiento (CTE)": 2500, "Total pendiente (CTE)": 2300}),
            "cheques_terceros": (
                {"NRO_DE_CHEQUE": "123", "BANCO": "Banco ejemplo", "COD_CLIENTE": "C1",
                 "CLIENTE": "Cliente ejemplo", "FECHA_DEL_CHEQUE": "2026-10-03T00:00:00",
                 "IMPORTE_CTE": 3400, "SUBESTADO": "N", "DESC_SUBESTADO": "Normal",
                 "COD_ESTADO": "C", "ESTADO": "C", "ORIGEN": "Recibo"},
                {"Nro. de cheque": "123", "Estado": "En Cartera", "Cód. estado": "C"}),
            "cheques_propios": (
                {"NRO_DE_CHEQUE": "456", "BANCO": "Banco ejemplo", "COD_PROVEEDOR": "P1",
                 "RAZON_SOCIAL": "Proveedor ejemplo", "FECHA_DE_EMISION": "2026-09-01T00:00:00",
                 "FECHA_DEL_CHEQUE": "2026-10-04T00:00:00", "IMPORTE": 4500,
                 "ESTADO": "E", "CUENTA_EMISION": "Cuenta ejemplo"},
                {"Nro. de cheque": "456", "Estado": "Al Cobro", "Cód. estado": "E"}),
            "movimientos_tesoreria": (
                {"TIPO": "REC", "COMPROBANTE": "10", "FECHA": "2026-09-20T00:00:00",
                 "FECHA_DE_EMISION": "2026-09-20T00:00:00",
                 "CONCEPTO": "Cobro inventado", "CLASE": 1, "TOTAL_CTE": 5600,
                 "COD_RELACIONADO": "C1", "DESC_RELACIONADO": "Cliente ejemplo",
                 "CLASIFICACION": "Caja"},
                {"Tipo": "REC", "Clase": "Cobros", "Total (cte)": 5600}),
        }
        for consulta, (original, esperado) in casos.items():
            with self.subTest(consulta=consulta):
                traducidas, columnas = live.traducir_filas(consulta, [original])
                for clave, valor in esperado.items():
                    self.assertEqual(valor, traducidas[0][clave])
                    self.assertIn(clave, columnas)
        desconocido, _ = live.traducir_filas("cheques_propios", [{"ESTADO": "Z"}])
        self.assertEqual("(código Z sin traducir)", desconocido[0]["Estado"])
        self.assertEqual("Z", desconocido[0]["Cód. estado"])

    def test_tesoreria_a_exporta_otros_sin_contarlos_como_ultimos_pagos(self):
        from lector import ultimos_pagos
        import openpyxl
        filas = [{"TIPO": tipo, "CLASE": 4, "TOTAL_CTE": 100,
                  "COMPROBANTE": "0009", "FECHA": "2026-09-29T00:00:00",
                  "COD_RELACIONADO": "001", "DESC_RELACIONADO": "Relacionado inventado"}
                 for tipo in ("REC", "OPF")]
        with tempfile.TemporaryDirectory() as raiz:
            ruta = os.path.join(raiz, "A movimientos tesoreria 2026-09-29.xlsx")
            with mock.patch.object(live, "bajar", return_value=filas), redirect_stdout(io.StringIO()):
                self.assertEqual(live.bajar_y_escribir(
                    self.cfg, "ficticio", "A", "movimientos_tesoreria", 105, ruta, "", ""), (2, 2))
            wb = openpyxl.load_workbook(ruta)
            try:
                self.assertEqual(wb.active.max_row, 3)
            finally:
                wb.close()
            pagos, control = ultimos_pagos.leer(ruta, "A")
            self.assertEqual(pagos, [])
            self.assertEqual(control["ignorados"]["tipo o clase fuera de alcance"], 2)

    def test_tesoreria_frena_tipo_clase_incompatible(self):
        filas = [{"TIPO": "REC", "CLASE": 2, "TOTAL_CTE": 100}]
        for empresa in ("A", "AA"):
            with self.subTest(empresa=empresa), tempfile.TemporaryDirectory() as raiz:
                ruta = os.path.join(raiz, "tesoreria.xlsx")
                with mock.patch.object(live, "bajar", return_value=filas):
                    with self.assertRaisesRegex(RuntimeError, "Tipo/Clase incompatibles"):
                        live.bajar_y_escribir(self.cfg, "ficticio", empresa,
                                             "movimientos_tesoreria", 105, ruta, "", "")
                self.assertFalse(os.path.exists(ruta))

    def test_tesoreria_no_publica_clase_desconocida(self):
        filas = [{"TIPO": "REV", "CLASE": 9, "TOTAL_CTE": 100}]
        preparadas, _, conteo, pares = live.preparar_filas("movimientos_tesoreria", "AA", filas)
        self.assertEqual([], preparadas)
        self.assertIn("9→(código 9 sin traducir)", conteo)
        self.assertIn("REV→(código 9 sin traducir)", pares)

    def test_cheques_terceros_escribe_solo_en_cartera(self):
        filas = [
            {"NRO_DE_CHEQUE": "1", "COD_ESTADO": "C", "ESTADO": "C", "IMPORTE_CTE": 10},
            {"NRO_DE_CHEQUE": "2", "COD_ESTADO": "A", "ESTADO": "A", "IMPORTE_CTE": 20},
            {"NRO_DE_CHEQUE": "3", "COD_ESTADO": "R", "ESTADO": "R", "IMPORTE_CTE": 30},
            {"NRO_DE_CHEQUE": "4", "COD_ESTADO": "X", "ESTADO": "X", "IMPORTE_CTE": 40},
        ]
        traducidas, _, conteo, _ = live.preparar_filas("cheques_terceros", "A", filas)
        self.assertEqual(["1"], [f["Nro. de cheque"] for f in traducidas])
        for codigo in ("C→En Cartera", "A→Aplicado", "R→Rechazado", "X→(código X sin traducir)"):
            self.assertIn(codigo, conteo)

    def test_eleccion_de_carpeta_tesoreria(self):
        with tempfile.TemporaryDirectory() as raiz:
            self.assertEqual(os.path.join(raiz, "Tesoreria AA"),
                             live.carpeta_consulta(raiz, "movimientos_tesoreria"))
            os.mkdir(os.path.join(raiz, "Tesorería AA"))
            self.assertEqual(os.path.join(raiz, "Tesorería AA"),
                             live.carpeta_consulta(raiz, "movimientos_tesoreria"))
            os.mkdir(os.path.join(raiz, "Tesoreria AA"))
            self.assertEqual(os.path.join(raiz, "Tesoreria AA"),
                             live.carpeta_consulta(raiz, "movimientos_tesoreria"))

    def test_excel_traducido_lo_entienden_los_dos_lectores(self):
        hoy = datetime.date(2026, 9, 25)
        ejemplos = {
            "cobranzas": [{
                "TIPO_COMPROBANTE": "FAC", "NRO_COMPROBANTE": "000123",
                "FECHA_DE_VENCIMIENTO": "2026-10-01T00:00:00",
                "RAZON_SOCIAL": "Cliente inventado", "IMPORTE_PENDIENTE_CTE": 12100,
            }],
            "pagos": [{
                "TIPO_DE_COMPROBANTE": "FAC", "NRO_COMPROBANTE": "000456",
                "FECHA_DE_VENCIMIENTO": "2026-10-02T00:00:00",
                "RAZON_SOCIAL": "Proveedor inventado", "TOTAL_PENDIENTE_CTE": 23200,
            }],
            "cheques_terceros": [{
                "NRO_DE_CHEQUE": "777", "BANCO": "Banco inventado", "CLIENTE": "Cliente cheque",
                "FECHA_DEL_CHEQUE": "2026-10-03T00:00:00", "IMPORTE_CTE": 34300,
                "COD_ESTADO": "C", "ESTADO": "C", "DESC_SUBESTADO": "Normal",
            }],
            "cheques_propios": [{
                "NRO_DE_CHEQUE": "888", "BANCO": "Banco inventado", "COD_PROVEEDOR": "P1",
                "RAZON_SOCIAL": "Proveedor cheque", "FECHA_DE_EMISION": "2026-09-20T00:00:00",
                "FECHA_DEL_CHEQUE": "2026-10-04T00:00:00", "IMPORTE": 45400,
                "ESTADO": "E", "TIPO_DE_CHEQUE": "Diferido",
            }],
        }
        nombres = {
            "cobranzas": "A cobranzas 2026-09-25.xlsx",
            "pagos": "A pagos 2026-09-25.xlsx",
            "cheques_terceros": "A cheques terceros 2026-09-25.xlsx",
            "cheques_propios": "A cheques propios 2026-09-25.xlsx",
        }
        with tempfile.TemporaryDirectory() as carpeta:
            for consulta, filas in ejemplos.items():
                preparadas, columnas, _, _ = live.preparar_filas(consulta, "A", filas)
                live.escribir_xlsx(preparadas, os.path.join(carpeta, nombres[consulta]), columnas)

            resultado = tango.procesar(carpeta, "navar", hoy)
            cobrar = resultado["listas"]["cobrar"][0]
            pagar = resultado["listas"]["pagar"][0]
            cheques = resultado["listas"]["cheques"]
            self.assertEqual("Cliente inventado", cobrar["Cliente"])
            self.assertEqual("FAC 000123", cobrar["Nro Factura"])
            self.assertEqual(datetime.date(2026, 10, 1), cobrar["Fecha Vencimiento"])
            self.assertEqual(12100, cobrar["Saldo Pendiente"])
            self.assertEqual("Proveedor inventado", pagar["Proveedor"])
            self.assertTrue(any(c["Nro Cheque"] == "777" and c["Estado"] == "En Cartera" for c in cheques))
            # El export dice Al Cobro; el lector lo convierte al estado común de la
            # solapa y lo distingue por Tipo = Propio Emitido.
            self.assertTrue(any(c["Nro Cheque"] == "888" and c["Tipo"] == "Propio Emitido"
                                and c["Estado"] == "En Cartera" for c in cheques))

            tes_filas = [
                {"TIPO": "REC", "COMPROBANTE": "1", "FECHA": "2026-09-23T00:00:00",
                 "CONCEPTO": "Cobro de prueba", "CLASE": 1, "TOTAL_CTE": 1000,
                 "DESC_RELACIONADO": "Cliente de caja"},
                {"TIPO": "O/P", "COMPROBANTE": "2", "FECHA": "2026-09-24T00:00:00",
                 "CONCEPTO": "Pago de prueba", "CLASE": 2, "TOTAL_CTE": 600,
                 "DESC_RELACIONADO": "Proveedor de caja"},
            ]
            preparadas, columnas, _, _ = live.preparar_filas("movimientos_tesoreria", "AA", tes_filas)
            ruta_tes = os.path.join(carpeta, "AA movimientos tesoreria 2026-09-25.xlsx")
            live.escribir_xlsx(preparadas, ruta_tes, columnas)
            movimientos = tesoreria_aa.leer(ruta_tes, datetime.date(2026, 6, 1))
            self.assertEqual(["Cobranza AA", "Proveedores AA"], [m["Categoria"] for m in movimientos])
            self.assertEqual([1000, -600], [m["Importe"] for m in movimientos])

    def test_simular_lista_once_y_ventas_sin_leer_token(self):
        with tempfile.TemporaryDirectory() as carpeta, \
                mock.patch.object(live, "token", side_effect=AssertionError("no debe leer token")), \
                redirect_stdout(io.StringIO()) as salida:
            rc = live.main(["--cliente", "navar", "--simular", "--destino", carpeta,
                            "--hoy", "2026-09-25"])
        texto = salida.getvalue()
        self.assertEqual(0, rc)
        self.assertEqual(13, texto.count("bajaría"))
        self.assertEqual(13, texto.count("/Api/GetApiLiveQueryData?"))
        self.assertEqual(7, texto.count("fromDate=&toDate="))
        self.assertIn("fromDate=27%2F07%2F2026&toDate=", texto)
        self.assertEqual(13, texto.count("customQuery="))
        for empresa, consulta in (("A", 32), ("AA", 33)):
            linea = next(l for l in texto.splitlines() if "Ventas %s detalle/" % empresa in l)
            self.assertIn("%s ventas detalle 2026-09-25.xlsx" % empresa, linea)
            self.assertIn("process=17943", linea)
            self.assertIn("customQuery=%d" % consulta, linea)
            self.assertIn("fromDate=21%2F08%2F2025&toDate=&", linea)       # 400 días antes del 25/09
        linea_det = next(l for l in texto.splitlines() if "Tesoreria A detalle/" in l)
        self.assertIn("process=12480", linea_det)
        self.assertIn("customQuery=21", linea_det)
        self.assertIn("fromDate=29%2F03%2F2026", linea_det)       # 180 días antes del 25/09
        self.assertIn("A tesoreria detalle 2026-09-25.xlsx", linea_det)
        # Tarea 48: AA también baja su detalle (de ahí salen los movimientos de su caja),
        # en su propia carpeta y con su consulta, nunca mezclado con el de A.
        linea_det_aa = next(l for l in texto.splitlines() if "Tesoreria AA detalle/" in l)
        self.assertIn("customQuery=22", linea_det_aa)
        self.assertIn("process=12480", linea_det_aa)
        self.assertIn("fromDate=29%2F03%2F2026", linea_det_aa)
        self.assertIn("AA tesoreria detalle 2026-09-25.xlsx", linea_det_aa)
        self.assertNotIn("Tesoreria A detalle/AA", texto)
        linea_a = next(l for l in texto.splitlines() if "Tesoreria A/" in l)
        self.assertIn("customQuery=19", linea_a)
        self.assertIn("fromDate=21%2F08%2F2025", linea_a)
        linea_aa = next(l for l in texto.splitlines() if "Tesoreria AA/" in l)
        self.assertIn("fromDate=&toDate=", linea_aa)

    def test_detalle_tesoreria_lo_entiende_el_cruce(self):
        """La foto del detalle sale con los encabezados del export manual y lector/cruce la lee."""
        from lector import cruce
        filas = [
            {"FECHA": "2026-08-05T00:00:00", "FECHA_DE_EMISION": "2036-08-05T00:00:00",
             "COD_COMPROBANTE": "REC", "DESC_COMPROBANTE": "RECIBO",
             "COMPROBANTE": " 0000000000001/0", "NRO_INTERNO": 7, "RENGLON": 1, "COD_CUENTA": 5,
             "DESC_CONTABLE": "BANCO INVENTADO", "DESC_CUENTA": "BANCO", "BANCO": "INVENTADO",
             "DEBE_CTE_RENGLON": 1000.5, "HABER_CTE_RENGLON": 0, "TOTAL_COMP_CTE": 1000.5,
             "CUIT_ENCAB": "20-11111111-2", "CUIT_PROVEEDOR_ENCAB": None, "RAZON_SOCIAL_ENCAB": "CLIENTE EJEMPLO",
             "PROVEEDOR_ENCAB": None, "LEYENDA": "COBRANZA", "COLUMNA_NUEVA": "x"},
        ]
        preparadas, columnas, _, _ = live.preparar_filas("detalle_tesoreria", "A", filas)
        self.assertEqual(["Fecha", "Fecha de emisión"], columnas[:2])
        self.assertIn("COLUMNA_NUEVA", columnas)          # lo que no se conoce se conserva al final
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "A tesoreria detalle 2026-09-25.xlsx")
            live.escribir_xlsx(preparadas, ruta, columnas)
            renglones, _ = cruce.leer_tango(carpeta, {})
        self.assertEqual(1, len(renglones))
        r = renglones[0]
        self.assertEqual((datetime.date(2026, 8, 5), 5, "REC", 100050, "20111111112"),
                         (r["fecha"], r["cod"], r["tipo"], r["c"], r["cuit"]))
        self.assertEqual("BANCO INVENTADO", r["desc_cuenta"])

    def _live_inventada(self, renglones, desordena=False):
        """Live de mentira: filtra por fromDate/toDate (incluidos) y pagina como la real. Con
        `desordena`, cada página sale de un orden distinto (lo que pasó el 07/10/2026)."""
        pedidos = []

        def a_fecha(texto):
            return datetime.datetime.strptime(texto, "%d/%m/%Y").date() if texto else None

        def llamar(cfg, tok, empresa, consulta, proceso, desde, hasta, pagina=0, tam=live.PAGINA):
            pedidos.append((desde, hasta, pagina))
            d, h = a_fecha(desde), a_fecha(hasta)
            filas = [r for r in renglones if (not d or r["F"] >= d) and (not h or r["F"] <= h)]
            if desordena and pagina % 2:
                filas = list(reversed(filas))
            hoja = filas[pagina * tam:(pagina + 1) * tam]
            hoja = [dict(r, F=r["F"].isoformat()) for r in hoja]
            return 200, "http://ejemplo", cuerpo(hoja, total=len(filas),
                                                 sigue=(pagina + 1) * tam < len(filas), pagina=pagina)
        return llamar, pedidos

    def test_mas_de_una_pagina_se_baja_por_tramos_de_fechas(self):
        """Live no respeta el orden entre páginas: con fecha desde, la bajada parte el rango
        hasta que cada tramo entre en una página, y no pasa páginas."""
        hoy = datetime.date(2026, 10, 7)
        renglones = [{"N": i, "F": hoy - datetime.timedelta(days=i % 40)} for i in range(25)]
        renglones.append({"N": 99, "F": datetime.date(2036, 8, 5)})  # fecha futura mal cargada
        llamar, pedidos = self._live_inventada(renglones, desordena=True)
        with mock.patch.object(live, "PAGINA", 4), mock.patch.object(live, "llamar", side_effect=llamar):
            filas = live.bajar(self.cfg, "t", "A", "detalle_tesoreria", 106,
                               (hoy - datetime.timedelta(days=40)).strftime("%d/%m/%Y"), "", hoy)
        self.assertEqual(sorted(r["N"] for r in renglones), sorted(f["N"] for f in filas))
        self.assertTrue(all(p == 0 for _, _, p in pedidos))     # nunca pidió la página 2
        self.assertEqual("", pedidos[-1][1])                      # el último tramo queda abierto

    def test_paginas_desordenadas_sin_fechas_frenan_la_bajada(self):
        renglones = [{"N": i, "F": datetime.date(2026, 9, 1)} for i in range(10)]
        llamar, _ = self._live_inventada(renglones, desordena=True)
        with mock.patch.object(live, "PAGINA", 4), mock.patch.object(live, "llamar", side_effect=llamar):
            with self.assertRaisesRegex(RuntimeError, "repitió"):
                live.bajar(self.cfg, "t", "AA", "movimientos_tesoreria", 105, "", "")

    def test_un_dia_que_no_entra_en_una_pagina_pasa_paginas_con_control(self):
        dia = datetime.date(2026, 10, 1)
        renglones = [{"N": i, "F": dia} for i in range(6)]
        llamar, _ = self._live_inventada(renglones)
        with mock.patch.object(live, "PAGINA", 4), mock.patch.object(live, "llamar", side_effect=llamar):
            filas = live.bajar(self.cfg, "t", "A", "detalle_tesoreria", 106, "01/10/2026", "01/10/2026")
        self.assertEqual(list(range(6)), [f["N"] for f in filas])

    def test_el_cruce_no_corre_con_un_detalle_con_renglones_repetidos(self):
        from lector import cruce
        fila = {"FECHA": "2026-08-05T00:00:00", "COD_COMPROBANTE": "REC", "NRO_INTERNO": 7,
                "RENGLON": 1, "COD_CUENTA": 5, "DESC_CUENTA": "BANCO",
                "DEBE_CTE_RENGLON": 10, "HABER_CTE_RENGLON": 0}
        preparadas, columnas, _, _ = live.preparar_filas("detalle_tesoreria", "A", [fila, dict(fila)])
        with tempfile.TemporaryDirectory() as carpeta:
            live.escribir_xlsx(preparadas, os.path.join(carpeta, "A tesoreria detalle 2026-10-07.xlsx"), columnas)
            with self.assertRaisesRegex(SystemExit, "repetidos"):
                cruce.leer_tango(carpeta, {})

    def test_detalle_tesoreria_sin_columnas_del_cruce_no_se_publica(self):
        filas = [{"FECHA_DE_EMISION": "2026-08-05T00:00:00", "COD_COMPROBANTE": "REC", "COMPROBANTE": "1",
                  "COD_CUENTA": 5, "DEBE_CTE_RENGLON": 1, "HABER_CTE_RENGLON": 0}]   # falta FECHA
        with self.assertRaisesRegex(RuntimeError, "faltan columnas que usa el cruce"):
            live.preparar_filas("detalle_tesoreria", "A", filas)

    def test_detalle_tesoreria_para_las_dos_y_con_ventana(self):
        trabajos = live.pendientes(self.cfg)
        self.assertIn(("A", "detalle_tesoreria", 106), trabajos)
        self.assertIn(("AA", "detalle_tesoreria", 106), trabajos)
        self.assertNotIn(("AA", "cheques_propios", 104), trabajos)
        with tempfile.TemporaryDirectory() as raiz:
            self.assertTrue(live.carpeta_consulta(raiz, "detalle_tesoreria", "A").endswith("Tesoreria A detalle"))
            self.assertTrue(live.carpeta_consulta(raiz, "detalle_tesoreria", "AA").endswith("Tesoreria AA detalle"))
        self.assertEqual(live.TOTAL_BAJADAS_DIARIAS, len(trabajos))
        self.assertEqual(("28/05/2026", ""), live.rango_fechas(
            self.cfg, datetime.date(2026, 9, 25), "detalle_tesoreria", "A"))

    def test_probar_no_imprime_datos(self):
        dato_sensible_inventado = "NOMBRE QUE NO DEBE SALIR"
        respuesta = cuerpo([{
            "RAZON_SOCIAL": dato_sensible_inventado,
            "TIPO_COMPROBANTE": "FAC",
            "NRO_COMPROBANTE": "123",
        }], total=1)
        with mock.patch.object(live, "llamar", return_value=(200, "http://ejemplo?process=1", respuesta)), \
                redirect_stdout(io.StringIO()) as salida:
            live._mostrar_prueba(
                self.cfg, "token", "cobranzas", "A", 101,
                "", "")
        self.assertNotIn(dato_sensible_inventado, salida.getvalue())

    def test_parte_tango_nueve_de_nueve_es_atomico(self):
        marca = datetime.datetime(2026, 9, 28, 10, 31, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as raiz:
            live._escribir_parte_tango(raiz, 9, 9, [], "token-secreto", marca)
            carpeta = os.path.join(raiz, "_para la Sheet")
            archivos = os.listdir(carpeta)
            with open(os.path.join(carpeta, "tango_ultima_bajada.txt"),
                      encoding="utf-8") as archivo:
                texto = archivo.read()
        self.assertEqual(["tango_ultima_bajada.txt"], archivos)
        self.assertEqual("2026-09-28T10:31:00+00:00\n9 de 9\n", texto)

    def test_parte_tango_informa_fallas_sin_token(self):
        marca = datetime.datetime(2026, 9, 28, 10, 31, tzinfo=datetime.timezone.utc)
        secreto = "token-muy-secreto"
        error_largo = RuntimeError("falló la consulta con %s " % secreto + "x" * 300)
        with tempfile.TemporaryDirectory() as raiz:
            live._escribir_parte_tango(
                raiz, 7, 9,
                [("A pagos 2026-09-28.xlsx", error_largo),
                 ("AA cobranzas 2026-09-28.xlsx", "timeout")],
                secreto, marca)
            with open(os.path.join(raiz, "_para la Sheet", "tango_ultima_bajada.txt"),
                      encoding="utf-8") as archivo:
                texto = archivo.read()
        self.assertIn("7 de 9", texto)
        self.assertIn("A pagos 2026-09-28.xlsx:", texto)
        self.assertIn("AA cobranzas 2026-09-28.xlsx: timeout", texto)
        self.assertNotIn(secreto, texto)
        self.assertLessEqual(len(texto.splitlines()[2].split(": ", 1)[1]), 200)

    def test_si_falta_completo_no_toca_nada(self):
        with tempfile.TemporaryDirectory() as raiz:
            marca = datetime.datetime(2026, 9, 28, 10, 31).astimezone()
            live._escribir_parte_tango(raiz, 11, 11, [], ahora=marca)
            ruta = os.path.join(raiz, "_para la Sheet", "tango_ultima_bajada.txt")
            with open(ruta, "rb") as f:
                antes = f.read()
            fecha = os.stat(ruta).st_mtime_ns
            with mock.patch.object(live, "perfil", return_value=self.cfg), \
                    mock.patch.object(live, "token") as cred, \
                    mock.patch.object(live, "llamar") as red, \
                    mock.patch.object(live, "bajar_y_escribir") as bajar, \
                    mock.patch.object(live, "_escribir_parte_tango") as escribir, \
                    mock.patch.object(live.os, "makedirs") as carpetas, \
                    redirect_stdout(io.StringIO()) as salida:
                rc = live.main(["--destino", raiz, "--hoy", "2026-09-28", "--si-falta"])
            self.assertEqual(rc, 0)
            for accion in (cred, red, bajar, escribir, carpetas):
                accion.assert_not_called()
            self.assertIn("ya bajó hoy completo a las 10:31; no hago nada", salida.getvalue())
            with open(ruta, "rb") as f:
                self.assertEqual(f.read(), antes)
            self.assertEqual(os.stat(ruta).st_mtime_ns, fecha)

    def test_reintentos_y_bajada_manual(self):
        hoy = datetime.datetime(2026, 9, 28, 10, 31).astimezone().isoformat()
        ayer = datetime.datetime(2026, 9, 27, 10, 31).astimezone().isoformat()
        casos = [
            ("ayer", ayer + "\n11 de 11\n", True),
            ("falló todo", hoy + "\n0 de 11\n", True),
            ("parcial", hoy + "\n10 de 11\n", True),
            ("sin parte", None, True),
            ("ilegible", "no es un parte", True),
            ("sin permiso", None, True),
            ("otro total", hoy + "\n7 de 7\n", True),
            ("parte anterior a tarea 34", hoy + "\n8 de 8\n", True),
            ("parte anterior a tarea 44", hoy + "\n9 de 9\n", True),
            ("parte anterior a tarea 48", hoy + "\n10 de 10\n", True),
            ("sin zona", "2026-09-28T10:31:00\n11 de 11\n", True),
            ("manual", hoy + "\n11 de 11\n", False),
        ]
        for nombre, parte, automatico in casos:
            with self.subTest(nombre=nombre), tempfile.TemporaryDirectory() as raiz:
                carpeta = os.path.join(raiz, "_para la Sheet")
                os.makedirs(carpeta)
                ruta = os.path.join(carpeta, "tango_ultima_bajada.txt")
                if parte is not None:
                    with open(ruta, "w", encoding="utf-8") as f:
                        f.write(parte)
                abrir_real = open

                def abrir(*args, **kwargs):
                    if nombre == "sin permiso" and args[0] == ruta:
                        raise PermissionError("parte bloqueado")
                    return abrir_real(*args, **kwargs)

                with mock.patch.object(live, "perfil", return_value=self.cfg), \
                        mock.patch.object(live, "token", return_value="ficticio") as cred, \
                        mock.patch.object(live, "bajar_y_escribir", return_value=(1, 1)) as bajar, \
                        mock.patch("builtins.open", side_effect=abrir), \
                        redirect_stdout(io.StringIO()) as salida:
                    args = ["--destino", raiz, "--hoy", "2026-09-28"]
                    rc = live.main(args + (["--si-falta"] if automatico else []))
                self.assertEqual(rc, 0)
                cred.assert_called_once()
                self.assertEqual(bajar.call_count, 11)
                with open(ruta, encoding="utf-8") as f:
                    self.assertEqual(f.read().splitlines()[1], "11 de 11")
                if nombre in ("ilegible", "sin permiso", "sin zona"):
                    self.assertIn("parte de Tango ilegible", salida.getvalue())

    @unittest.skipUnless(hasattr(__import__("time"), "tzset"), "requiere tzset")
    def test_parte_usa_dia_local_no_dia_utc(self):
        import time
        with tempfile.TemporaryDirectory() as raiz:
            live._escribir_parte_tango(raiz, 11, 11, [], ahora=datetime.datetime(
                2026, 9, 29, 1, 30, tzinfo=datetime.timezone.utc))
            try:
                with mock.patch.dict(os.environ, {"TZ": "UTC+3"}):
                    time.tzset()
                    with redirect_stdout(io.StringIO()) as salida:
                        self.assertTrue(live._bajada_completa_hoy(
                            raiz, datetime.date(2026, 9, 28)))
                        self.assertFalse(live._bajada_completa_hoy(
                            raiz, datetime.date(2026, 9, 29)))
                    self.assertIn("22:30", salida.getvalue())
            finally:
                time.tzset()

    def test_error_al_escribir_parte_no_rompe_bajada(self):
        with tempfile.TemporaryDirectory() as raiz, \
                mock.patch.object(live, "perfil", return_value=self.cfg), \
                mock.patch.object(live, "token", return_value="token-inventado"), \
                mock.patch.object(live, "bajar_y_escribir", return_value=(1, 1)), \
                mock.patch.object(live, "_escribir_parte_tango",
                                  side_effect=OSError("Drive no disponible")), \
                redirect_stdout(io.StringIO()) as salida:
            rc = live.main([
                "--cliente", "navar", "--destino", raiz, "--hoy", "2026-09-28"])
        self.assertEqual(0, rc)
        self.assertIn("no pude escribir el parte de Tango", salida.getvalue())


if __name__ == "__main__":
    unittest.main()
