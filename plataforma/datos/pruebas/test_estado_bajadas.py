import json
from datetime import date, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from datos.adaptadores.csv_ecommerce import importar_archivo
from datos.estado_bajadas import Archivo, panel_bajadas, semaforo
from datos.models import Cliente, Corrida, Membresia, PublicidadDiaria

AHORA = datetime(2026, 12, 8, 9, tzinfo=ZoneInfo("America/Argentina/Buenos_Aires"))


class SemaforoPrueba(SimpleTestCase):
    def test_reglas_y_umbrales(self):
        # Hoy es martes. El jueves anterior queda a tres días hábiles.
        jueves = date(2026, 12, 3)
        viernes = date(2026, 12, 4)
        casos = (
            ("normal", "galicia", "ok", 2, viernes, "ok", 0, "verde", ""),
            ("falló la bajada", "galicia", "fallo", 2, viernes, "ok", 0, "rojo", "Sin conexión"),
            ("falló la importación", "galicia", "ok", 2, viernes, "fallo", 0, "rojo", "Falló la importación"),
            ("importación parcial", "galicia", "ok", 2, viernes, "parcial", 0, "amarillo", "revisar la importación"),
            ("rechazos", "galicia", "ok", 2, viernes, "ok", 1, "amarillo", "revisar la importación"),
            ("menos de 26 h", "dolar", "ok", 25.99, viernes, "ok", 0, "verde", ""),
            ("26 h", "dolar", "ok", 26, viernes, "ok", 0, "amarillo", "26 h"),
            ("50 h", "dolar", "ok", 50, viernes, "ok", 0, "amarillo", "50 h"),
            ("más de 50 h", "dolar", "ok", 50.5, viernes, "ok", 0, "rojo", "50 h 30 min"),
            ("cobertura diaria vieja", "mercadopago", "ok", 2, jueves, "ok", 0, "amarillo", "3 días hábiles"),
            ("saldo viejo", "mercadopago_saldo", "ok", 2, jueves, "ok", 0, "amarillo", "3 días hábiles"),
            ("venta vieja", "tiendanube", "ok", 2, jueves, "ok", 0, "verde", ""),
            ("publicidad vieja", "mercadolibre_publicidad", "ok", 2, jueves, "ok", 0, "verde", ""),
            ("publicidad sin bajar", "mercadolibre_publicidad", "ok", 72, jueves, "ok", 0, "rojo", "72 h"),
            ("rojo antes que amarillo", "galicia", "ok", 26, jueves, "fallo", 0, "rojo", "Falló la importación"),
        )
        for caso, clave, bajada, horas, hasta, importacion, rechazadas, color, motivo in casos:
            with self.subTest(caso=caso):
                control = Corrida(
                    estado=bajada, fin=AHORA - timedelta(hours=horas),
                    detalle_control={"motivo": "Sin conexión" if bajada == "fallo" else ""},
                )
                archivo = Archivo("ejemplo.csv", Corrida(estado=importacion, rechazadas=rechazadas), None)
                resultado, razon = semaforo(clave, control, hasta, [archivo], AHORA)
                self.assertEqual(resultado, color)
                self.assertIn(motivo, razon)
                self.assertEqual(bool(razon), color != "verde")


class PanelPrueba(TestCase):
    def setUp(self):
        self.a = Cliente.objects.create(codigo="a", nombre="Comercio de ejemplo A")
        self.b = Cliente.objects.create(codigo="b", nombre="Comercio de ejemplo B")
        self.usuario = get_user_model().objects.create_user(username="operador", is_staff=True)
        Membresia.objects.create(cliente=self.a, usuario=self.usuario, rol=Membresia.Rol.OPERATIVO)

    def corrida(self, cliente, fuente, *, estado="ok", fin=AHORA, **datos):
        return Corrida.objects.create(cliente=cliente, fuente=fuente, estado=estado, inicio=fin, fin=fin, **datos)

    def test_control_guarda_todo_y_conserva_fuente_que_desaparece(self):
        datos = {
            "ok": False, "filas": 0, "motivo": "Sin conexión", "desde": "2026-12-01",
            "hasta": "2026-12-07", "actualizado": "2026-12-08 06:00",
            "ultima_descarga": "2026-12-07 20:00", "campo_nuevo": {"ejemplo": [1, 2]},
        }
        with TemporaryDirectory() as carpeta:
            archivo = Path(carpeta) / "control.json"
            control = {"corrida": "2026-12-08 07:15", "fuentes": {"galicia": datos}}
            archivo.write_text(json.dumps(control))
            importar_archivo(self.a, archivo)
            control.update(corrida="2026-12-09 08:00", fuentes={"dolar": {"ok": True, "filas": 1}})
            archivo.write_text(json.dumps(control))
            importar_archivo(self.a, archivo)

        bajada = Corrida.objects.get(cliente=self.a, es_control=True, fuente="galicia")
        self.assertEqual(bajada.detalle_control, datos)
        self.assertEqual(bajada.estado, "fallo")
        fuentes = panel_bajadas(list(Cliente.objects.filter(pk=self.a.pk).values()), ahora=AHORA)[0]["fuentes"]
        self.assertEqual([fuente.color for fuente in fuentes], ["rojo", "verde"])
        self.assertEqual(fuentes[0].motivo, "La bajada falló (Sin conexión)")
        self.assertEqual(fuentes[0].hasta, date(2026, 12, 7))

    def test_panel_toma_la_ultima_importacion_por_archivo_y_fecha_local(self):
        carpeta = Path(__file__).parent / "ejemplos"
        call_command("importar_csv", cliente="a", carpeta=carpeta, stdout=StringIO())
        ahora = max(Corrida.objects.filter(cliente=self.a, es_control=False).values_list("fin", flat=True))
        fallo = self.corrida(
            self.a, "galicia_saldo.csv", estado="fallo", fin=ahora + timedelta(minutes=1), rechazadas=2,
        )
        exitoso = self.corrida(self.a, "galicia_saldo.csv", fin=ahora)
        panel = panel_bajadas(list(Cliente.objects.filter(pk=self.a.pk).values()), ahora=exitoso.fin)
        fuentes = {fuente.nombre: fuente for fuente in panel[0]["fuentes"]}
        galicia = fuentes["Galicia"]
        self.assertEqual(galicia.color, "rojo")
        self.assertIn("Falló la importación de galicia_saldo.csv", galicia.motivo)
        saldo = galicia.archivos[1]
        self.assertEqual(saldo.importacion, fallo)
        self.assertEqual(saldo.ultimo_dato, date(2026, 12, 1))
        self.assertIn("2 rechazadas", saldo.resultado)
        self.assertEqual(fuentes["Ventas de Mercado Libre"].archivos[0].ultimo_dato, date(2026, 11, 30))

    def test_sin_control_mide_el_atraso_desde_la_importacion_mas_nueva(self):
        self.corrida(self.a, "galicia_saldo.csv", fin=AHORA - timedelta(days=3))
        self.corrida(self.a, "galicia_movimientos.csv", fin=AHORA)
        clientes = list(Cliente.objects.filter(pk=self.a.pk).values())
        casos = (
            (timedelta(hours=25, minutes=59), "verde", ""),
            (timedelta(hours=26), "amarillo", "26 h 00 min"),
            (timedelta(hours=50), "amarillo", "50 h 00 min"),
            (timedelta(hours=50, minutes=1), "rojo", "50 h 01 min"),
        )
        for edad, color, tiempo in casos:
            with self.subTest(edad=edad):
                fuente, = panel_bajadas(clientes, ahora=AHORA + edad)[0]["fuentes"]
                self.assertIsNone(fuente.bajada)
                self.assertEqual(fuente.color, color)
                motivo = f"No hay control de la bajada y la última importación fue hace {tiempo}" if tiempo else ""
                self.assertEqual(fuente.motivo, motivo)

    def test_sin_control_ni_importacion_pero_con_datos_queda_amarillo(self):
        dato = PublicidadDiaria.objects.create(
            cliente=self.a, fuente="ml_publicidad.csv", tienda="ejemplo", fecha=AHORA.date(),
            publicacion="anuncio-ejemplo", moneda="ARS", costo=4, clics=2, ventas_atribuidas=0,
        )
        clientes = list(Cliente.objects.filter(pk=self.a.pk).values())
        fuente, = panel_bajadas(clientes, ahora=AHORA)[0]["fuentes"]
        self.assertEqual(fuente.archivos[0].ultimo_dato, dato.fecha)
        self.assertEqual(fuente.color, "amarillo")
        self.assertEqual(fuente.motivo, "Sin control ni importación registrada")

    @patch("datos.estado_bajadas.timezone.now", return_value=AHORA)
    def test_pagina_solo_muestra_los_clientes_autorizados(self, _):
        url = reverse("estado")
        self.corrida(self.a, "ml_ventas.csv", nuevas=2)
        self.corrida(self.b, "tn_ordenes.csv", nuevas=17)
        self.assertRedirects(self.client.get(url), reverse("login") + f"?next={url}")
        self.client.force_login(self.usuario)
        respuesta = self.client.get(url, follow=True)
        self.assertEqual(respuesta.request["PATH_INFO"], reverse("conexiones", args=[self.a.codigo]))
        self.assertContains(respuesta, self.a.nombre)
        self.assertContains(respuesta, "Mercado Libre")
        self.assertNotContains(respuesta, "2 nuevas")  # El detalle de la importación es para finauto.
        self.assertEqual(respuesta.headers["X-Frame-Options"], "DENY")
        for direccion in (url, f"{url}?cliente=b", f"{url}?cliente={self.b.pk}"):
            respuesta = self.client.get(direccion, follow=True)
            self.assertNotContains(respuesta, self.b.nombre)
            self.assertNotContains(respuesta, "17 nuevas")
            self.assertNotContains(respuesta, "Tiendanube")
        self.assertEqual(self.client.get(url + "b/").status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 405)
        permiso = Permission.objects.get(content_type__app_label="datos", codename="ver_todos_los_clientes")
        self.usuario.user_permissions.add(permiso)
        self.assertContains(self.client.get(url), self.b.nombre)
        self.assertContains(self.client.get(url), "2 de 2 al día")

    @patch("datos.estado_bajadas.timezone.now", return_value=AHORA)
    def test_comando_sale_con_uno_si_hay_rojos_y_permite_filtrar(self, _):
        self.corrida(self.a, "ml_ventas.csv", nuevas=3)
        self.corrida(self.b, "tn_ordenes.csv", estado="fallo")
        salida = StringIO()
        with self.assertRaises(CommandError) as error:
            call_command("estado_bajadas", stdout=salida)
        self.assertEqual(error.exception.returncode, 1)
        self.assertIn("Ventas de Tiendanube | rojo | Falló la importación", salida.getvalue())

        salida = StringIO()
        self.assertIsNone(call_command("estado_bajadas", cliente="a", stdout=salida))
        self.assertIn("Ventas de Mercado Libre | verde", salida.getvalue())
        self.assertIn("08/12/2026 09:00 · Bien · 3 nuevas · 0 bajas · 0 rechazadas", salida.getvalue())
        self.assertNotIn(self.b.nombre, salida.getvalue())
