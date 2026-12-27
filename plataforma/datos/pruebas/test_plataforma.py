import csv
import hashlib
import json
import shutil
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase

from datos.acceso import para_usuario
from datos.models import (
    Cambio, Cliente, Corrida, Cotizacion, Cuenta, Liberacion, Membresia, Movimiento,
    PublicidadDiaria, SaldoDiario, Venta, VentaItem,
)
from datos.verificacion import datos as datos_guardados, revisar_historial


class ImportacionPrueba(TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name) / "ejemplos"
        shutil.copytree(Path(__file__).parent / "ejemplos", self.carpeta)
        call_command("crear_cliente", cliente="prueba-a", nombre="Ejemplo A", stdout=StringIO())
        self.cliente = Cliente.objects.get(codigo="prueba-a")

    def importar(self):
        salida = StringIO()
        call_command("importar_csv", cliente=self.cliente.codigo, carpeta=self.carpeta, stdout=salida)
        return salida.getvalue()

    def editar_csv(self, nombre, editar):
        archivo = self.carpeta / nombre
        with archivo.open(newline="", encoding="utf-8") as entrada:
            lector = csv.DictReader(entrada)
            filas = list(lector)
            columnas = lector.fieldnames
        editar(filas)
        with archivo.open("w", newline="", encoding="utf-8") as salida:
            escritor = csv.DictWriter(salida, fieldnames=columnas)
            escritor.writeheader()
            escritor.writerows(filas)

    def test_dos_importaciones_sin_duplicados_ni_cambios_en_origen(self):
        def huellas():
            return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.carpeta.iterdir()}

        antes = huellas()
        salida = self.importar()
        self.assertEqual(salida.count("[ok]"), 11)
        self.assertEqual(Corrida.objects.filter(es_control=True).count(), 2)
        self.assertFalse(Corrida.objects.filter(mensaje__contains="texto que no debe quedar").exists())
        self.assertEqual(Movimiento.objects.filter(fuente="galicia_movimientos.csv").count(), 4)
        self.assertEqual(Movimiento.objects.filter(fuente="mp_movimientos.csv").count(), 4)
        self.assertEqual(Liberacion.objects.count(), 3)
        self.assertEqual(Cotizacion.objects.count(), 4)
        anteriores = list(Movimiento.objects.order_by("pk").values_list("corrida_id", flat=True))
        self.importar()
        ultimas = Corrida.objects.filter(es_control=False).order_by("-pk")[:11]
        self.assertTrue(all(c.nuevas == c.actualizadas == c.rechazadas == 0 for c in ultimas))
        self.assertTrue(all(c.leidas == c.repetidas and c.leidas for c in ultimas))
        self.assertEqual(huellas(), antes)
        self.assertEqual(list(Movimiento.objects.order_by("pk").values_list("corrida_id", flat=True)), anteriores)

    def test_cabecera_y_actualizacion_de_venta_e_items(self):
        self.importar()
        venta = Venta.objects.get(canal=Venta.Canal.ML)
        self.assertEqual(venta.items.count(), 3)
        self.assertEqual(venta.total, Decimal("75.00"))
        self.assertEqual(venta.cargos, Decimal("-12.00"))
        self.assertEqual(venta.descuentos, Decimal("-3.00"))
        self.assertEqual(venta.fecha.isoformat(), "2026-12-01T02:45:00+00:00")
        self.assertEqual(Venta.objects.get(id_externo="001").items.count(), 2)

        def editar(filas):
            filas[0]["estado"] = "Entregada"
            filas.pop()

        self.editar_csv("ml_ventas.csv", editar)
        self.importar()
        venta.refresh_from_db()
        self.assertEqual(venta.estado, "Entregada")
        self.assertEqual(list(venta.items.order_by("posicion").values_list("sku", flat=True)), ["AAA", "BBB"])
        self.assertEqual(Venta.objects.filter(canal=Venta.Canal.ML).count(), 1)
        self.assertEqual(Corrida.objects.filter(fuente="ml_ventas.csv").latest("pk").actualizadas, 3)

    def test_producto_cancelado_dentro_de_un_paquete(self):
        self.importar()
        venta = Venta.objects.get(canal=Venta.Canal.ML)
        # Mismo estado que la venta: no se repite en cada producto.
        self.assertEqual(set(venta.items.values_list("estado", flat=True)), {""})

        def cancelar(filas):
            filas[2]["estado"] = "Cancelada"

        self.editar_csv("ml_ventas.csv", cancelar)
        self.importar()
        self.assertEqual(list(venta.items.order_by("posicion").values_list("estado", flat=True)), ["", "Cancelada", ""])
        cambio = Cambio.objects.get(tipo="venta", registro=venta.pk)
        self.assertEqual([p.get("estado") for p in cambio.antes["productos"]], [None] * 3)
        self.assertEqual([p.get("estado") for p in cambio.despues["productos"]], [None, "Cancelada", None])
        self.importar()
        self.assertEqual(Corrida.objects.filter(fuente="ml_ventas.csv").latest("pk").actualizadas, 0)
        self.assertEqual(revisar_historial(venta.cliente, datos_guardados(venta.cliente, bajas=True)), set())

    def test_venta_incompleta_nueva_y_actualizacion_revertidas(self):
        def romper(filas):
            filas[0]["estado"] = "Entregada"
            filas[-1]["precio_unitario"] = "mal"

        original = (self.carpeta / "ml_ventas.csv").read_bytes()
        self.editar_csv("ml_ventas.csv", romper)
        self.importar()
        self.assertFalse(Venta.objects.filter(canal=Venta.Canal.ML).exists())
        self.assertTrue(Venta.objects.filter(canal=Venta.Canal.TN).exists())
        (self.carpeta / "ml_ventas.csv").write_bytes(original)
        self.importar()
        self.editar_csv("ml_ventas.csv", romper)
        self.importar()
        venta = Venta.objects.get(canal=Venta.Canal.ML)
        self.assertEqual(venta.estado, "En camino")
        self.assertEqual(venta.items.count(), 3)

    def test_movimientos_con_signo_y_fila_rota_entre_validas(self):
        def insertar(filas):
            filas.insert(2, dict(filas[0], importe="texto privado ficticio"))

        self.editar_csv("galicia_movimientos.csv", insertar)
        (self.carpeta / "galicia_saldo.csv").unlink()
        salida = self.importar()
        self.assertIn("galicia_saldo.csv [fallo]", salida)
        self.assertIn("Falta el archivo", salida)
        self.assertNotIn("texto privado ficticio", salida)
        corrida = Corrida.objects.get(fuente="galicia_movimientos.csv")
        self.assertEqual((corrida.estado, corrida.leidas, corrida.nuevas, corrida.rechazadas), ("fallo", 5, 0, 1))
        montos = list(Movimiento.objects.filter(corrida=corrida).order_by("monto").values_list("monto", flat=True))
        self.assertTrue(all(isinstance(monto, Decimal) for monto in montos))
        self.assertEqual(montos, [])
        self.assertIsNone(SaldoDiario.objects.get(fecha="2026-11-28").a_liberar)

    def test_control_conserva_solo_el_mas_reciente_por_fuente(self):
        self.importar()
        archivo = self.carpeta / "control.json"
        control = json.loads(archivo.read_text())
        control["fuentes"]["galicia"].update(actualizado="2026-11-30 07:00", filas=1)
        archivo.write_text(json.dumps(control))
        self.importar()
        self.assertEqual(Corrida.objects.get(es_control=True, fuente="galicia").leidas, 4)
        self.assertEqual(Corrida.objects.filter(es_control=True).count(), 2)

    def test_corrige_un_movimiento_sin_duplicar_el_pago(self):
        self.importar()
        anterior = Movimiento.objects.get(fuente="mp_movimientos.csv", monto=Decimal("3.00"))
        self.editar_csv(
            "mp_movimientos.csv",
            lambda filas: filas[1].update(monto_neto="4.25", fecha_liberacion="2026-12-06 13:00"),
        )
        self.importar()
        self.assertIsNotNone(Movimiento.todos.get(pk=anterior.pk).baja_en)
        posterior = Movimiento.objects.get(fuente="mp_movimientos.csv", monto=Decimal("4.25"))
        self.assertEqual(posterior.monto, Decimal("4.25"))
        self.assertNotEqual(posterior.corrida_id, anterior.corrida_id)
        self.assertEqual(Movimiento.objects.filter(fuente="mp_movimientos.csv").count(), 4)

    def test_resumen_con_totales_calculados_y_monedas_separadas(self):
        self.importar()
        PublicidadDiaria.objects.create(
            cliente=self.cliente, fuente="prueba", tienda="otra", fecha="2026-11-10",
            publicacion="USD-A", moneda="USD", costo=Decimal("2.00"), clics=3,
            ventas_atribuidas=Decimal(0),
        )
        salida = StringIO()
        call_command("resumen", cliente=self.cliente.codigo, mes="2026-11", formato="json", stdout=salida)
        datos = json.loads(salida.getvalue())
        indicadores = {(r["nombre"], r.get("moneda")): r["valor"] for r in datos["indicadores"]
                       if "canal" not in r}
        self.assertEqual(datos["mes"], "2026-11")
        self.assertTrue(all(r["criterio"] for r in datos["indicadores"]))
        esperado = {
            ("ml_cantidad_todos_los_estados", "ARS"): 1,
            ("ml_neto_tablero", "ARS"): "75.00",
            ("ml_neto_liquidaciones_referencia", "ARS"): "81.00",
            ("ml_cargos", "ARS"): "-12.00",
            ("ml_otros_cargos", "ARS"): "-2.00",
            ("tiendanube_neto", "ARS"): "30.00",
            ("publicidad_api", "ARS"): "4.55",
            ("publicidad_api", "USD"): "2.00",
            ("galicia_entradas", "ARS"): "44.50",
            ("galicia_salidas", "ARS"): "-2469.00",
            ("galicia_neto", "ARS"): "-2424.50",
            ("galicia_saldo_csv", "ARS"): "86.50",
            ("mp_entradas", "ARS"): "88.00",
            ("mp_salidas", "ARS"): "-88.00",
            ("mp_neto", "ARS"): "0.00",
            ("mp_saldo_csv", "ARS"): "208.20",
            ("mp_disponible_cierre", "ARS"): "120.20",
            ("mp_a_liberar", "ARS"): "91.00",
            ("dolar_oficial_comprador", None): "1000.1234",
        }
        self.assertEqual({clave: indicadores[clave] for clave in esperado}, esperado)

    def test_cliente_inexistente_no_importa(self):
        with self.assertRaises(CommandError):
            call_command("importar_csv", cliente="sin-alta", carpeta=self.carpeta, stdout=StringIO())
        self.assertFalse(Corrida.objects.exists())


class SeparacionPrueba(TestCase):
    def setUp(self):
        self.a = Cliente.objects.create(codigo="a", nombre="Ejemplo A")
        self.b = Cliente.objects.create(codigo="b", nombre="Ejemplo B")
        self.cuenta_b = Cuenta.objects.create(
            cliente=self.b, identificador="cuenta-b", clase="banco", entidad="Banco de prueba", moneda="ARS",
        )
        self.usuario = get_user_model().objects.create_user(username="operador", is_staff=True)
        Membresia.objects.create(cliente=self.a, usuario=self.usuario, rol="operativo")

    def test_lectura_escritura_y_permiso_explicito(self):
        acceso = para_usuario(self.usuario)
        self.assertEqual([fila["id"] for fila in acceso.consultar(Cliente)], [self.a.pk])
        self.assertEqual(acceso.consultar(Cuenta, cliente_id=self.b.pk), [])
        with self.assertRaises(PermissionDenied):
            acceso.guardar(Cuenta(cliente=self.a, identificador="rechazada", clase="caja", moneda="ARS"))
        Membresia.objects.filter(cliente=self.a, usuario=self.usuario).update(rol="dueno")
        cuenta_a = acceso.guardar(Cuenta(
            cliente=self.a, identificador="cuenta-a", clase="caja", entidad="Caja de prueba", moneda="ARS",
        ))
        self.assertEqual([fila["id"] for fila in acceso.consultar(Cuenta)], [cuenta_a.pk])
        with self.assertRaises(PermissionDenied):
            acceso.guardar(self.cuenta_b)
        with self.assertRaises(PermissionDenied):
            acceso.guardar(Cuenta(
                pk=self.cuenta_b.pk, cliente=self.a, identificador="copia", clase="caja",
                entidad="Caja de prueba", moneda="ARS",
            ))
        with self.assertRaises(PermissionDenied):
            acceso.guardar(Membresia(cliente=self.b, usuario=self.usuario, rol="dueno"))
        self.usuario.is_superuser = True
        self.assertEqual(acceso.consultar(Cuenta, cliente_id=self.b.pk), [])
        permiso = Permission.objects.get(content_type__app_label="datos", codename="ver_todos_los_clientes")
        self.usuario.user_permissions.add(permiso)
        self.assertEqual(len(acceso.consultar(Cuenta, cliente_id=self.b.pk)), 1)
        with self.assertRaises(PermissionDenied):
            acceso.guardar(self.cuenta_b)
        Membresia.objects.create(cliente=self.b, usuario=self.usuario, rol="operativo")
        with self.assertRaises(PermissionDenied):
            acceso.guardar(self.cuenta_b)
        Membresia.objects.filter(cliente=self.b, usuario=self.usuario).update(rol="dueno")
        acceso.guardar(self.cuenta_b)

    def test_movimiento_cruzado_falla_en_modelo_y_en_base(self):
        from django.utils import timezone

        corrida = Corrida.objects.create(
            cliente=self.a, fuente="prueba", estado="ok", inicio=timezone.now(), fin=timezone.now(),
        )
        movimiento = Movimiento(
            cliente=self.a, cuenta=self.cuenta_b, corrida=corrida, fuente="prueba", fecha="2026-11-13",
            moneda="ARS", clave="inventada", descripcion="Prueba", monto=Decimal("-1.01"), tipo="otro",
        )
        with self.assertRaises(ValidationError):
            movimiento.save()
        with self.assertRaises(PermissionDenied):
            para_usuario(self.usuario).guardar(movimiento)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Movimiento.objects.bulk_create([movimiento])
        self.assertFalse(Movimiento.objects.exists())
