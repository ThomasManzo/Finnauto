import json
from datetime import UTC, date, datetime
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from openpyxl import Workbook

from datos.acceso import para_usuario
from datos.adaptadores.csv_ecommerce import instante
from datos.models import (
    Cliente, Corrida, Cuenta, FlexMensual, Liberacion, Membresia, Movimiento, PublicidadDiaria,
    PublicidadMensual, SaldoDiario, Venta, VentaItem,
)


class CriteriosTableroPrueba(TestCase):
    def setUp(self):
        self.cliente = Cliente.objects.create(codigo="ejemplo", nombre="Comercio de prueba")

    def comando(self, comando, cliente=None, **opciones):
        salida = StringIO()
        call_command(comando, cliente=(cliente or self.cliente).codigo, stdout=salida, **opciones)
        return salida.getvalue()

    def resumen(self, cliente=None, mes="2026-11"):
        salida = self.comando("resumen", cliente=cliente, mes=mes, formato="json")
        return json.loads(salida)["indicadores"]

    def indicador(self, resumen, nombre, **dimensiones):
        return next(fila for fila in resumen if fila["nombre"] == nombre
                    and all(fila.get(campo) == valor for campo, valor in dimensiones.items()))

    def valores(self, resumen, *nombres):
        return [self.indicador(resumen, nombre)["valor"] for nombre in nombres]

    def cuenta(self, entidad):
        if entidad == "Galicia":
            codigo, clase = "galicia", Cuenta.Clase.BANCO
        else:
            codigo, clase = "mp", Cuenta.Clase.BILLETERA
        return Cuenta.objects.create(
            cliente=self.cliente, moneda="ARS", entidad=entidad, clase=clase, identificador=codigo,
        )

    def saldo(self, cuenta, fecha, **valores):
        fuente = "galicia_saldo.csv" if cuenta.entidad == "Galicia" else "mp_saldo.csv"
        return SaldoDiario.objects.create(
            cliente=self.cliente, cuenta=cuenta, moneda="ARS", fuente=fuente, fecha=fecha, **valores,
        )

    def liberar(self, cuenta, clave, fecha, credito, debito, descripcion="payment"):
        momento = instante(fecha)
        return Liberacion.objects.create(
            cliente=self.cliente, cuenta=cuenta, moneda="ARS", fuente="mp_liberaciones.csv",
            clave=clave, id_externo=clave, fecha=timezone.localdate(momento),
            instante=momento, credito=credito, debito=debito, descripcion=descripcion, saldo=0,
        )

    def movimiento(self, cuenta, clave, fecha, monto, **valores):
        fuente = "galicia_movimientos.csv" if cuenta.entidad == "Galicia" else "mp_movimientos.csv"
        momento = instante("2026-11-01")
        corrida = Corrida.objects.create(
            cliente=self.cliente, fuente=fuente, inicio=momento, fin=momento, estado="ok",
        )
        return Movimiento.objects.create(
            cliente=self.cliente, cuenta=cuenta, moneda="ARS", fuente=fuente, fecha=fecha,
            clave=clave, monto=monto, descripcion="Movimiento de prueba", corrida=corrida,
            tipo=Movimiento.Tipo.OTRO, **valores,
        )

    def venta(self, canal, clave, estado, bruto, total, **valores):
        return Venta.objects.create(
            cliente=self.cliente, fecha=instante("2026-11-12"), moneda="ARS", canal=canal,
            tienda="ejemplo", fuente="prueba", id_externo=clave, estado=estado, bruto=bruto, total=total,
            **valores,
        )

    def publicidad_api(self, fecha, costo, publicacion="anuncio", moneda="ARS"):
        return PublicidadDiaria.objects.create(
            cliente=self.cliente, fuente="ml_publicidad.csv", tienda="ejemplo",
            fecha=fecha, publicacion=publicacion, moneda=moneda, costo=costo,
            clics=0, ventas_atribuidas=0,
        )

    def publicidad_planilla(self, plataforma, importe, periodo="2026-11-01"):
        return PublicidadMensual.objects.create(
            cliente=self.cliente, clave=plataforma, periodo=periodo, plataforma=plataforma, importe=importe,
        )

    def test_liberaciones_con_retiro_hora_local_y_control_de_saldo(self):
        cuenta = self.cuenta("Mercado Pago")
        self.saldo(cuenta, "2026-10-31", disponible=100)
        cierre = self.saldo(cuenta, "2026-11-30", disponible=120)
        self.liberar(cuenta, "cobro", "2026-12-01 02:00:00+00:00", 40, 0)
        self.liberar(cuenta, "retiro", "2026-11-29 19:30", 0, 20, "payout")
        self.liberar(cuenta, "diciembre", "2026-12-01 03:00:00+00:00", 99, 0)
        datos = self.resumen()
        self.assertEqual(self.valores(datos, "mp_entradas", "mp_salidas", "mp_neto"), ["40.00", "-20.00", "20.00"])
        control = "mp_control_diferencia_calculado_menos_informado"
        self.assertEqual(self.indicador(datos, control)["estado"], "cierra")
        cierre.disponible = 117
        cierre.save()
        control = self.indicador(self.resumen(), control)
        self.assertEqual((control["estado"], control["valor"]), ("no cierra", "3.00"))

    def test_lo_que_aparta_y_devuelve_no_es_entrada_ni_salida(self):
        mp = self.cuenta("Mercado Pago")
        self.liberar(mp, "cobro", "2026-11-05", 100, 0)
        self.liberar(mp, "aparta", "2026-11-06", 0, 80, "reserve_for_payout")
        self.liberar(mp, "suelta", "2026-11-06", 80, 0, "reserve_for_payout")
        self.liberar(mp, "reclamo", "2026-11-07", 0, 30, "reserve_for_dispute")
        self.liberar(mp, "parte", "2026-11-09", 10, 0, "reserve_for_dispute")
        datos = self.resumen()
        for que in ("mp", "caja_consolidada"):
            self.assertEqual(self.valores(datos, f"{que}_entradas", f"{que}_salidas", f"{que}_neto"), ["100.00", "-20.00", "80.00"])

    def test_pase_unico_cruza_el_mes_y_pase_ambiguo_queda_en_caja(self):
        banco, mp = self.cuenta("Galicia"), self.cuenta("Mercado Pago")
        self.liberar(mp, "pase", "2026-11-30", 0, 60, "payout")
        self.movimiento(banco, "pase", "2026-12-02", 60)
        self.liberar(mp, "ambiguo", "2026-11-20", 0, 30, "payout")
        self.movimiento(banco, "opcion-a", "2026-11-21", 30)
        self.movimiento(banco, "opcion-b", "2026-11-22", 30)
        datos = self.resumen()
        self.assertEqual(self.valores(datos, "mp_salidas", "caja_consolidada_salidas", "pases_neto_mes"),
                         ["-90.00", "-30.00", "-60.00"])
        pase = self.indicador(datos, "pase_mp_galicia")
        self.assertEqual((pase["valor"], pase["fecha_mp"], pase["fecha_galicia"]),
                         ("60.00", "2026-11-30", "2026-12-02"))

    def test_anulaciones_bruto_neto_informado_y_estimado(self):
        self.venta(Venta.Canal.ML, "ml-1", "Entregada", 100, 80, forma_entrega="flex")
        self.venta(Venta.Canal.ML, "ml-2", "Cancelada", 20, 1)
        self.venta(Venta.Canal.ML, "ml-3", "Devuelta", 30, -2)
        self.venta(Venta.Canal.TN, "tn-1", "pagada", 120, 100)
        self.venta(Venta.Canal.TN, "tn-2", "pagada", 50, 50, neto_cobrado=0)
        self.venta(Venta.Canal.TN, "tn-3", "anulada", 20, 20)
        self.venta(Venta.Canal.TN, "tn-4", "pendiente", 10, 10)
        tercera = self.venta(Venta.Canal.TN, "tn-5", "pagada", 1, Decimal("0.10"))
        for posicion in (1, 2):
            VentaItem.objects.create(cliente=self.cliente, venta=tercera, posicion=posicion,
                                     unidades=1, precio_unitario=Decimal("0.05"), moneda="ARS")
        self.venta(Venta.Canal.MOSTRADOR, "m-1", "registrada", 10, 10)
        FlexMensual.objects.create(
            cliente=self.cliente, clave="flex", periodo="2026-11-01", proveedor="De prueba", importe=12,
        )
        self.comando("parametro", nombre="comision_tiendanube", valor="0.1")
        datos = self.resumen()
        self.assertEqual(self.valores(datos, "venta_bruta", "venta_sin_canceladas_ni_devueltas", "ml_neto_tablero",
                                      "tiendanube_neto", "neto_cobrado_total", "flex"),
                         ["330.10", "280.10", "79.00", "90.08", "179.08", "-12.00"])
        for canal, cantidad in (("mercadolibre", 1), ("tiendanube", 3)):
            self.assertEqual(self.indicador(datos, "ventas_cantidad", canal=canal)["valor"], cantidad)
            anuladas = self.indicador(datos, "ventas_excluidas_bruto", canal=canal, estado="anuladas")
            self.assertEqual(anuladas["valor"], "20.00")
        neto = self.indicador(datos, "tiendanube_neto")
        self.assertEqual((neto["ordenes_informadas"], neto["ordenes_estimadas"]), (1, 2))

    def test_paquete_con_productos_cancelados(self):
        # El renglón del paquete no dice que se canceló: lo dice cada producto. El precio se reparte por precio × unidades.
        for clave, bruto, productos in (
            ("entero", 100, ((1, 40, ""), (2, 30, ""))),
            ("parte", 90, ((1, 40, "Cancelada"), (2, 30, "Entregada"), (1, 20, "Devuelta"))),
            ("todo", 50, ((1, 10, "Cancelada"), (1, 40, "Cancelada"))),
        ):
            venta = self.venta(Venta.Canal.ML, clave, f"Paquete de {len(productos)} productos", bruto, 10, forma_entrega="correo")
            for posicion, (unidades, precio, estado) in enumerate(productos, 1):
                VentaItem.objects.create(cliente=self.cliente, venta=venta, posicion=posicion, unidades=unidades,
                                         precio_unitario=precio, moneda="ARS", estado=estado)
        datos = self.resumen()
        # Del segundo quedan 60 de 120 partes: 45. Del tercero, nada.
        self.assertEqual(self.valores(datos, "venta_bruta", "venta_sin_canceladas_ni_devueltas", "ml_neto_tablero"),
                         ["240.00", "145.00", "30.00"])
        ml = dict(canal="mercadolibre")
        self.assertEqual(self.indicador(datos, "ventas_cantidad", **ml)["valor"], 2)
        for estado, cantidad, importe in (("anuladas", 1, "80.00"), ("devueltas", 0, "15.00")):
            self.assertEqual(self.indicador(datos, "ventas_excluidas_cantidad", estado=estado, **ml)["valor"], cantidad)
            self.assertEqual(self.indicador(datos, "ventas_excluidas_bruto", estado=estado, **ml)["valor"], importe)

    def test_pendientes_de_liberar_segun_fecha_del_saldo_y_de_liquidacion(self):
        cuenta = self.cuenta("Mercado Pago")
        self.saldo(cuenta, "2026-11-29", disponible=30)
        for clave, acreditacion, liberacion, monto in [
            ("pendiente", "2026-11-30", "2026-11-30", 30),
            ("reintegro", "2026-11-29", "2026-12-06", -5),
            ("ya_libero", "2026-11-29", "2026-11-29", 10),
            ("sin_liquidar_al_cierre", "2026-12-01", "2026-12-06", 15),
        ]:
            self.movimiento(cuenta, clave, "2026-11-28", monto, fecha_acreditacion=acreditacion,
                            liberado_en=instante(liberacion))
        self.assertEqual(self.valores(self.resumen(), "mp_a_liberar"), ["25.00"])

    def test_publicidad_y_saldos_de_galicia_muestran_ambas_fuentes(self):
        self.publicidad_api("2026-11-02", 9)
        self.publicidad_planilla("Mercado Libre", 12)
        cuenta = self.cuenta("Galicia")
        self.saldo(cuenta, "2026-11-30", saldo=40)
        self.movimiento(cuenta, "ultimo", "2026-11-30", -2, saldo=38, orden_origen=3)
        self.movimiento(cuenta, "primero", "2026-11-30", 40, saldo=40, orden_origen=2)
        datos = self.resumen()
        self.assertEqual(self.valores(datos, "publicidad_api", "publicidad_planilla_ml",
                                      "publicidad_diferencia_api_menos_planilla_ml"), ["9.00", "12.00", "-3.00"])
        self.assertEqual(self.valores(datos, "galicia_saldo_csv", "galicia_saldo_extracto",
                                      "galicia_saldo_diferencia_extracto_menos_csv"), ["40.00", "38.00", "-2.00"])

    def test_publicidad_api_completa_manda_y_se_suma_meta(self):
        for dia in range(1, 31):
            self.publicidad_api(date(2026, 11, dia), 0 if dia == 1 else 1)
        self.publicidad_api("2026-11-02", 2, publicacion="segundo-anuncio")
        self.publicidad_api("2026-11-02", 4, publicacion="anuncio-usd", moneda="USD")
        self.publicidad_planilla("Mercado Libre", 12)
        self.publicidad_planilla("Meta", 5)

        datos = self.resumen()
        elegida = self.indicador(datos, "publicidad_ml_elegida", moneda="ARS")
        self.assertEqual((elegida["valor"], elegida["fuente"]), ("31.00", "api"))
        self.assertNotIn("dias_faltantes_api", elegida)
        self.assertEqual(self.valores(datos, "publicidad_mes", "publicidad_planilla_total"), ["36.00", "17.00"])
        self.assertEqual(self.indicador(datos, "publicidad_mes", moneda="USD")["valor"], "4.00")

    def test_publicidad_api_con_un_dia_faltante_usa_planilla_y_avisa_en_ambos_formatos(self):
        for dia in range(1, 31):
            if dia != 14:
                self.publicidad_api(date(2026, 11, dia), 1)
        self.publicidad_api("2026-11-15", 1, publicacion="segundo-anuncio")
        self.publicidad_planilla("Mercado Libre", 0)
        self.publicidad_planilla("Meta", 5)

        datos = self.resumen()
        elegida = self.indicador(datos, "publicidad_ml_elegida")
        self.assertEqual((elegida["valor"], elegida["fuente"]), ("0.00", "planilla"))
        self.assertEqual(elegida["dias_faltantes_api"], ["2026-11-14"])
        self.assertEqual(self.valores(datos, "publicidad_mes"), ["5.00"])
        salida = self.comando("resumen", mes="2026-11", formato="texto")
        self.assertIn("publicidad_ml_elegida | 0.00 | moneda ARS | fuente planilla | dias_faltantes_api 2026-11-14",
                      salida)
        self.assertIn("publicidad_mes | 5.00 | moneda ARS | Suma", salida)

    def test_publicidad_sin_api_ni_planilla_queda_sin_dato(self):
        datos = self.resumen()
        elegida = self.indicador(datos, "publicidad_ml_elegida")
        self.assertIsNone(elegida["valor"])
        self.assertIsNone(elegida["fuente"])
        self.assertEqual(elegida["dias_faltantes_api"], [f"2026-11-{dia:02d}" for dia in range(1, 31)])
        self.assertEqual(self.valores(datos, "publicidad_mes"), [None])

        self.publicidad_planilla("Meta", 5)
        datos = self.resumen()
        self.assertEqual(self.valores(datos, "publicidad_ml_elegida", "publicidad_mes"), [None, "5.00"])
        self.assertEqual(self.indicador(datos, "publicidad_mes")["incompleto"], "falta Mercado Libre")

    @patch("datos.resumen_mes.timezone.now", return_value=datetime(2026, 12, 4, 1, tzinfo=UTC))
    def test_publicidad_del_mes_en_curso_cuenta_hasta_ayer_en_buenos_aires(self, _ahora):
        self.publicidad_api("2026-12-01", 3)
        self.publicidad_api("2026-12-02", 5)
        self.publicidad_api("2026-12-03", 99)
        self.publicidad_planilla("Mercado Libre", 12, periodo="2026-12-01")

        datos = self.resumen(mes="2026-12")
        elegida = self.indicador(datos, "publicidad_ml_elegida")
        self.assertEqual((elegida["valor"], elegida["fuente"]), ("8.00", "api"))
        self.assertNotIn("dias_faltantes_api", elegida)
        self.assertEqual(self.valores(datos, "publicidad_api", "publicidad_mes"), ["8.00", "8.00"])

    def test_cargas_idempotentes_rechazos_y_acceso_por_cliente(self):
        libro = Workbook()
        mostrador = libro.active
        mostrador.title = "Ventas_mostrador"
        mostrador.append(["fecha", "id_venta", "estado", "ingresos_productos", "total_neto", "sku"])
        mostrador.append([date(2026, 11, 1), "m-1", "registrada", 30, 25, "A"])
        mostrador.append(["fecha mal escrita", "m-2", "registrada", 40, 35, "B"])
        flex = libro.create_sheet("Logistica_flex")
        flex.append(["Ayuda"])
        flex.append(["periodo", "proveedor", "importe"])
        flex.append(["2026-11", "Operador de prueba", 8])
        publicidad = libro.create_sheet("Publicidad")
        publicidad.append(["periodo", "plataforma", "importe"])
        publicidad.append([date(2026, 11, 1), "Mercado Libre", 10])
        otro = Cliente.objects.create(codigo="otro", nombre="Otro comercio")
        with TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / "cargas.xlsx"
            libro.save(archivo)
            original = archivo.read_bytes()
            primera = self.comando("importar_cargas", archivo=archivo)
            segunda = self.comando("importar_cargas", archivo=archivo)
            self.assertIn("1 rechazadas", primera)
            self.assertIn("1 repetidas", segunda)
            self.assertEqual(archivo.read_bytes(), original)
            self.comando("importar_cargas", cliente=otro, archivo=archivo)
        for modelo in (Venta, FlexMensual, PublicidadMensual):
            self.assertEqual(modelo.objects.filter(cliente=self.cliente).count(), 0 if modelo is Venta else 1)
            self.assertEqual(modelo.objects.filter(cliente=otro).count(), 0 if modelo is Venta else 1)
        self.assertEqual(Corrida.objects.filter(cliente=self.cliente).count(), 6)
        usuario = get_user_model().objects.create_user(username="operador")
        Membresia.objects.create(cliente=otro, usuario=usuario, rol=Membresia.Rol.OPERATIVO)
        for modelo in (Venta, FlexMensual, PublicidadMensual, Corrida):
            acceso = para_usuario(usuario)
            self.assertEqual({r["cliente_id"] for r in acceso.consultar(modelo)}, set() if modelo is Venta else {otro.pk})
            self.assertEqual(acceso.consultar(modelo, cliente_id=self.cliente.pk), [])
        sin_cargas = Cliente.objects.create(codigo="sin-cargas", nombre="Sin cargas")
        self.assertEqual(self.valores(self.resumen(sin_cargas), "mostrador_neto", "flex", "publicidad_planilla_ml"),
                         [None, None, None])

    def test_rangos_de_mostrador_historico_y_solapa_conviven(self):
        libro = Workbook()
        mostrador = libro.active
        mostrador.title = "Ventas_mostrador"
        mostrador.append(["fecha", "id_venta", "estado", "ingresos_productos", "total_neto", "sku"])
        mostrador.append([date(2026, 11, 1), "m-1", "registrada", 30, 25, "A"])
        historico = libro.create_sheet("Archivo de prueba")
        for numero, bruto, neto in ((4, 90, 85), (5, 10, 8), (6, "mal", 12), (8, 20, 16), (9, 90, 85)):
            valores = {1: date(2026, 11, 1), 2: "registrada", 3: "A", 5: "otro canal",
                       8: "m-1", 10: bruto, 17: neto, 18: "retiro"}
            for columna, valor in valores.items():
                historico.cell(row=numero, column=columna + 1, value=valor)

        with TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / "cargas.xlsx"
            libro.save(archivo)
            opciones = (
                "--rango-mostrador", "Archivo de prueba!B5:Y7",
                "--rango-mostrador", "'Archivo de prueba'!$B$5:$Y$8",
                "--rango-mostrador", "Falta esta solapa!B5:Y5",
                "--rango-mostrador", "Archivo de prueba!B5:X8",
            )
            primera = StringIO()
            segunda = StringIO()
            for salida in (primera, segunda):
                call_command(
                    "importar_cargas", *opciones, cliente=self.cliente.codigo, archivo=archivo, stdout=salida,
                )
            for salida in (primera, segunda):
                self.assertIn("[fallo] 2 leídas, 0 nuevas", salida.getvalue())
                self.assertIn("[fallo] 3 leídas, 0 nuevas", salida.getvalue())
                self.assertIn("Filas inválidas en el Excel: 6", salida.getvalue())
                self.assertIn("Falta la solapa del rango.", salida.getvalue())
                self.assertIn("Indicá un rango de 24 columnas", salida.getvalue())

        ventas = Venta.objects.filter(cliente=self.cliente)
        self.assertEqual(set(ventas.values_list("canal", flat=True)), {Venta.Canal.MOSTRADOR})
        self.assertEqual(ventas.values("id_externo").distinct().count(), 1)
        self.assertEqual(list(ventas.order_by("bruto").values_list("fuente", "bruto", "neto_cobrado")), [
            ("Ventas_mostrador", Decimal(30), Decimal(25)),
        ])
        self.assertEqual(self.valores(self.resumen(), "venta_bruta", "venta_sin_canceladas_ni_devueltas",
                                      "neto_cobrado_total"), ["30.00", "30.00", "25.00"])
