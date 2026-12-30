"""Los datos al día solos, con carpetas y archivos inventados."""
import json
import os
import shutil
import time
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from datos import models as m, traer
from datos.auditoria import conexion_independiente

EJEMPLOS = Path(__file__).parent / 'ejemplos'
URL = '/c/ejemplo/conexiones/'


class Carpetas(TransactionTestCase):
    def setUp(self):
        self.cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Comercio inventado')
        self.otro = m.Cliente.objects.create(codigo='otro', nombre='Otro')
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.base = Path(carpeta.name)
        self.datos = self.base / 'Datos'
        self.datos.mkdir()
        for r in EJEMPLOS.iterdir():
            if r.suffix in ('.csv', '.json'):
                shutil.copy(r, self.datos)
        self.envejecer()
        self.lista = self.base / 'clientes.json'
        self.configurar(['importar_csv', str(self.datos)])
        ajuste = override_settings(ARCHIVOS_CLIENTES=str(self.lista))
        ajuste.enable()
        self.addCleanup(ajuste.disable)

    def configurar(self, *pasos):
        self.lista.write_text(json.dumps({'clientes': [{'codigo': 'ejemplo', 'nombre': 'x', 'parametros': {}, 'pasos': list(pasos)}]}))

    def envejecer(self, hace=3600):
        cuando = time.time() - hace
        for r in self.datos.iterdir():
            os.utime(r, (cuando, cuando))

    def pasada(self, **opciones):
        dicho = []
        return traer.traer(dicho.append, **opciones), dicho

    def hace(self, **rato):
        m.Guardado.objects.update(actualizado=timezone.now() - timedelta(**rato))

    def corridas(self):
        return m.Corrida.objects.filter(fuente='ml_ventas.csv').count()


class Traer(Carpetas):
    def test_trae_una_vez_y_no_repite_si_nada_cambio(self):
        self.assertEqual(self.pasada(), (True, ['ejemplo · importar_csv: Al día.']))
        self.assertTrue(m.Venta.objects.filter(cliente=self.cliente).exists())
        self.assertFalse(m.Venta.objects.filter(cliente=self.otro).exists())
        self.hace(days=2)
        self.assertEqual((self.pasada(), self.pasada(forzar=True), self.corridas()), ((True, []), (True, []), 1))

    def test_lo_que_cambio_espera_su_rato_salvo_que_se_pida(self):
        self.pasada()
        self.envejecer(1800)
        self.assertEqual((self.pasada()[1], self.corridas()), ([], 1))
        self.assertEqual((len(self.pasada(forzar=True)[1]), self.corridas()), (1, 2))
        self.envejecer(900)
        self.hace(hours=4)
        self.assertEqual((len(self.pasada()[1]), self.corridas()), (1, 3))

    def test_un_archivo_a_medio_escribir_espera(self):
        self.envejecer(5)
        self.assertEqual((self.pasada(), self.corridas()), ((True, []), 0))

    def test_uno_malo_no_pisa_lo_bueno_y_no_insiste_a_cada_rato(self):
        self.pasada()
        ventas = m.Venta.objects.count()
        (self.datos / 'ml_ventas.csv').write_text('cualquier,cosa\n1,2\n')
        self.envejecer(900)
        self.assertEqual(self.pasada(forzar=True), (False, ['ejemplo · importar_csv: Algún archivo no entró.']))
        self.assertEqual((m.Venta.objects.count(), self.pasada()[1]), (ventas, []))
        self.hace(hours=7)
        self.assertEqual(len(self.pasada()[1]), 1)
        # Arreglado, entra enseguida: no tiene que esperar el rato de una carga buena.
        shutil.copy(EJEMPLOS / 'ml_ventas.csv', self.datos)
        self.envejecer(800)
        self.assertEqual(self.pasada(), (True, ['ejemplo · importar_csv: Al día.']))

    def test_una_carpeta_que_no_esta_no_frena_a_las_demas(self):
        self.configurar(['importar_bancos', str(self.base / 'no-existe')], ['importar_csv', str(self.datos)])
        bien, dicho = self.pasada()
        self.assertEqual((bien, len(dicho), self.corridas()), (False, 2, 1))
        self.assertEqual(traer.problemas(self.cliente), [('Bancos', 'No hay archivos en la carpeta.')])
        self.configurar(['importar_csv', str(self.datos)])
        self.assertEqual(traer.problemas(self.cliente), [])

    def test_si_cambian_mientras_se_leen_no_queda_al_dia(self):
        real = traer.importar
        def y_cambia(*a):
            real(*a)
            self.envejecer(700)
        with patch.object(traer, 'importar', y_cambia):
            self.assertFalse(self.pasada()[0])
        self.assertEqual((self.pasada(), traer.problemas(self.cliente)), ((True, ['ejemplo · importar_csv: Al día.']), []))

    def test_solo_un_cliente_y_de_a_una(self):
        self.assertEqual(self.pasada(codigo='otro'), (True, []))
        with conexion_independiente() as otra:
            otra.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [traer.CLAVE])
            self.assertEqual((traer.trayendo(), self.pasada()[1]), (True, ['Ya se están trayendo los archivos.']))
            with patch.object(traer, 'ESPERA_BOTON', 0):
                self.assertFalse(self.pasada(forzar=True)[0])  # Lo que pidió una persona no se da por hecho.
        self.assertEqual(self.corridas(), 0)

    def test_una_lista_rota_o_con_otro_comando(self):
        for texto in ('{', '{"clientes": [{"codigo": "ejemplo", "pasos": [["flush", "/"]]}]}'):
            self.lista.write_text(texto)
            with self.assertRaises(CommandError):
                call_command('traer', stdout=StringIO())
            self.assertFalse(traer.se_puede(self.cliente))

    def test_el_boton(self):
        crear = get_user_model().objects.create_user
        for rol, ve in (('dueno', True), ('operativo', False)):
            usuario = crear(rol, password='inventada-larga-1')
            m.Membresia.objects.create(usuario=usuario, cliente=self.cliente, rol=rol)
            m.Membresia.objects.create(usuario=usuario, cliente=self.otro, rol='dueno')
            self.client.force_login(usuario)
            with patch.object(traer.subprocess, 'Popen') as lanzar:
                self.assertEqual('>Actualizar</button>' in self.client.get(URL).content.decode(), ve)
                self.assertEqual((self.client.post(URL).status_code, lanzar.called), (302 if ve else 403, ve))
                if ve:
                    self.assertEqual(lanzar.call_args.args[0][1:], ['manage.py', 'traer', '--cliente', 'ejemplo', '--ahora'])
                    self.assertContains(self.client.get(URL), 'Se están trayendo los datos.')
                # Sin carpetas en esta máquina, el botón no está.
                self.assertNotContains(self.client.get('/c/otro/conexiones/'), '>Actualizar</button>')
                self.assertEqual(self.client.post('/c/otro/conexiones/').status_code, 403)
