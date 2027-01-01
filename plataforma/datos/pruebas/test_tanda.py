"""La tanda, los avisos y la señal de vida. Nada sale a internet: el mail y el servicio de afuera son de mentira."""
import io
import json
import os
import subprocess
import sys
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from smtplib import SMTPAuthenticationError
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from datos import avisos, bajadas as b, models as m, seguridad, tanda
from datos.pruebas.test_bajadas_propias import respuesta

CON_MAIL = dict(EMAIL_HOST='mail.ejemplo.test', DEFAULT_FROM_EMAIL='finauto@ejemplo.test',
                FINAUTO_AVISOS_PARA=['avisos@ejemplo.test'], FINAUTO_URL_LATIDO='')


@override_settings(**CON_MAIL)
class TandaPrueba(TestCase):
    def setUp(self):
        # El respaldo tiene sus propias pruebas en test_afuera; acá se mira solo lo de las bajadas.
        sin_respaldo = patch('datos.afuera.problema', return_value=None)
        sin_respaldo.start()
        self.addCleanup(sin_respaldo.stop)
        self.a = m.Cliente.objects.create(codigo='ejemplo-a', nombre='Ejemplo A')
        self.b = m.Cliente.objects.create(codigo='ejemplo-b', nombre='Ejemplo B')
        self.falla = m.Bajada.objects.create(cliente=self.a, fuente='dolar', activa=True)
        self.anda = m.Bajada.objects.create(cliente=self.b, fuente='dolar', activa=True)
        self.ahora = timezone.now()
        self.rotos = {'ejemplo-a'}
        self.mover(timedelta(0))

    def mover(self, cuanto):
        self.ahora += cuanto
        reloj = patch('django.utils.timezone.now', return_value=self.ahora)
        reloj.start()
        self.addCleanup(reloj.stop)

    def preparar(self, cliente, *resto, **opciones):
        if cliente.codigo in self.rotos:
            raise OSError('texto privado de la fuente')
        return respuesta()

    def tanda(self, falla=False):
        salida = io.StringIO()
        with patch.object(b, 'preparar', side_effect=self.preparar):
            if falla:
                with self.assertRaises(CommandError):
                    call_command('tanda', stdout=salida)
            else:
                call_command('tanda', stdout=salida)
        self.assertNotIn('privado', salida.getvalue())
        return salida.getvalue()

    def hasta_avisar(self):
        for minutos in (0, 6, 16):
            self.mover(timedelta(minutes=minutos))
            self.tanda()

    def test_uno_falla_y_el_otro_sigue(self):
        salida = self.tanda()
        self.assertIn('ejemplo-b · dolar: Bajada publicada.', salida)
        self.assertEqual(m.Cotizacion.objects.filter(cliente=self.b).count(), 1)
        self.assertEqual(mail.outbox, [])  # Un tropiezo solo no molesta a nadie.
        # La que anduvo no vuelve a correr hasta que le toque.
        self.assertNotIn('ejemplo-b', self.tanda())

    def test_avisa_a_la_tercera_y_no_repite(self):
        self.hasta_avisar()
        self.assertEqual(len(mail.outbox), 1)
        enviado = mail.outbox[0]
        self.assertEqual(enviado.to, ['avisos@ejemplo.test'])
        self.assertEqual(enviado.subject, 'Finauto: 1 para mirar')
        self.assertIn('Ejemplo A · Dólar oficial: falló 3 veces seguidas; todavía no tuvo una buena.', enviado.body)
        self.assertNotIn('Ejemplo B', enviado.body)
        self.assertNotIn('privado', enviado.body)
        for _ in range(5):
            self.mover(timedelta(hours=2, minutes=1))
            self.tanda()
        self.assertEqual(len(mail.outbox), 1)
        self.mover(timedelta(hours=15))
        self.tanda()
        self.assertEqual(len(mail.outbox), 2)

    def test_avisa_cuando_se_arregla(self):
        self.hasta_avisar()
        self.rotos.clear()
        self.mover(timedelta(hours=1))
        self.tanda()
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].subject, 'Finauto: todo en orden otra vez')
        self.assertIn('Ejemplo A · Dólar oficial: volvió a funcionar.', mail.outbox[1].body)
        self.assertFalse(m.Aviso.objects.exists())
        self.tanda()
        self.assertEqual(len(mail.outbox), 2)

    def test_pausar_no_dice_que_se_arreglo(self):
        self.hasta_avisar()
        call_command('bajada', cliente='ejemplo-a', fuente='dolar', pausar=True, stdout=io.StringIO())
        self.tanda()
        self.assertIn('En pausa:\n- Ejemplo A · Dólar oficial: quedó pausada', mail.outbox[1].body)
        self.assertNotIn('Resuelto', mail.outbox[1].body)
        self.assertEqual(mail.outbox[1].subject, 'Finauto: 1 en pausa')

    @override_settings(FINAUTO_AVISOS_PARA=['uno@ejemplo.test', 'dos@ejemplo.test'])
    def test_si_a_uno_no_le_llega_se_insiste_solo_con_ese(self):
        mandar = avisos.mandar_mail
        sin_dos = patch.object(avisos, 'mandar_mail', side_effect=lambda asunto, texto, para: para != ['dos@ejemplo.test'] and mandar(asunto, texto, para))
        para = lambda: [e.to for e in mail.outbox]
        problema = {(self.a.pk, 'bajada:dolar'): 'Dólar oficial: falló.'}
        with sin_dos:
            for _ in range(2):
                mensaje, bien = avisos.avisar(problema, self.ahora)
                self.assertIn('a 1 de 2 personas', mensaje)
                self.assertFalse(bien)
        self.assertEqual(para(), [['uno@ejemplo.test']])
        self.assertTrue(avisos.avisar(problema, self.ahora)[1])
        self.assertEqual(para(), [['uno@ejemplo.test'], ['dos@ejemplo.test']])
        # Se arregla, y ese mail tampoco le llega a uno de los dos: el aviso no se borra hasta que lo reciba.
        with sin_dos:
            avisos.avisar({}, self.ahora)
        self.assertEqual(m.Aviso.objects.get().recibieron, ['uno@ejemplo.test'])
        # Vuelve a fallar: solo hay que avisarle al que creía que estaba arreglado.
        avisos.avisar(problema, self.ahora)
        self.assertEqual(para()[2:], [['uno@ejemplo.test'], ['uno@ejemplo.test']])
        avisos.avisar({}, self.ahora)
        self.assertFalse(m.Aviso.objects.exists())

    def test_mail_caido_reintenta_y_no_muestra_el_error(self):
        self.mover(timedelta(0))
        with patch('django.core.mail.backends.locmem.EmailBackend.send_messages',
                   side_effect=SMTPAuthenticationError(535, b'clave privado')):
            self.tanda()
            self.mover(timedelta(minutes=6))
            self.tanda()
            self.mover(timedelta(minutes=16))
            self.assertIn('No se pudo mandar el mail', self.tanda(falla=True))
        self.assertIsNone(m.Aviso.objects.get().avisado_en)
        self.tanda()
        self.assertEqual(len(mail.outbox), 1)

    def test_vuelve_a_fallar_antes_de_avisar_el_arreglo(self):
        self.hasta_avisar()
        with patch.object(avisos, 'mandar_mail', return_value=False):
            avisos.avisar({}, self.ahora)
            self.assertIsNotNone(m.Aviso.objects.get().cerrado_en)
        self.assertEqual(avisos.avisar(avisos.problemas_de_bajadas(self.ahora), self.ahora)[0], 'Sin avisos nuevos.')
        self.assertEqual(len(mail.outbox), 1)

    def test_vieja_sin_fallos(self):
        self.tanda()
        self.mover(timedelta(hours=27))
        m.Bajada.objects.filter(pk=self.falla.pk).delete()
        # Quedó en fecha para más tarde (por ejemplo, una bajada buena de madrugada): no es un problema.
        m.Bajada.objects.update(proximo_intento=self.ahora + timedelta(hours=2))
        self.assertEqual(avisos.problemas_de_bajadas(self.ahora), {})
        m.Bajada.objects.update(proximo_intento=self.ahora - timedelta(hours=1))
        self.assertIn('la última buena fue el', avisos.problemas_de_bajadas(self.ahora)[self.b.pk, 'bajada:dolar'])
        m.Cliente.objects.update(activo=False)
        self.assertEqual(avisos.problemas_de_bajadas(self.ahora), {})

    @override_settings(EMAIL_HOST='')
    def test_sin_mail_lo_dice(self):
        self.tanda()
        for minutos in (6, 16):
            self.mover(timedelta(minutes=minutos))
            salida = self.tanda(falla=minutos == 16)
        self.assertIn('Falta configurar el mail', salida)
        self.assertEqual(mail.outbox, [])

    def test_error_al_anotar_no_frena(self):
        original = b.registrar_resultado

        def anotar(bajada, *resto, **opciones):
            if bajada.cliente_id == self.a.pk:
                raise RuntimeError('privado')
            return original(bajada, *resto, **opciones)
        with patch.object(b, 'registrar_resultado', side_effect=anotar), patch.object(tanda, 'close_old_connections'), \
                self.assertLogs('datos.tanda', 'ERROR') as log:
            salida = self.tanda(falla=True)
        self.assertIn('ejemplo-b · dolar: Bajada publicada.', salida)
        self.assertNotIn('privado', str(log.output))


@override_settings(**CON_MAIL)
class EquipoNuevoPrueba(TestCase):
    CLAVE = 'clave-inventada-larga-1'

    def setUp(self):
        self.jefe = self.persona('jefe-inventado', equipo=True)

    def persona(self, nombre, equipo=False):
        p = get_user_model().objects.create_user(nombre, password=self.CLAVE)
        if equipo:
            p.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        return p

    def entrar(self, donde, nombre='jefe-inventado', clave=None):
        return donde.post('/cuentas/entrar/', {'username': nombre, 'password': clave or self.CLAVE}, headers={'user-agent': 'Mozilla (Macintosh) Chrome/1 <b>x</b>'})

    def nuevos(self):
        return m.RegistroAcceso.objects.filter(accion='equipo_nuevo').count()

    def test_avisa_una_vez_por_equipo(self):
        casa, otro = Client(), Client()
        self.assertEqual(self.entrar(casa, clave='mal').status_code, 200)
        self.assertEqual(self.nuevos(), 0)
        self.assertEqual(self.entrar(casa).status_code, 302)
        marca = casa.cookies['finauto_equipo']
        self.assertEqual((marca['path'], marca['httponly'], marca['samesite']), ('/cuentas/entrar/', True, 'Strict'))
        self.entrar(casa)
        self.assertEqual(self.nuevos(), 1)
        self.assertEqual(avisos.avisar_equipos_nuevos(timezone.now())[1], True)
        self.assertEqual(avisos.avisar_equipos_nuevos(timezone.now()), ('', True))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Chrome en Mac', mail.outbox[0].body)
        self.assertNotIn('<b>', mail.outbox[0].body)
        self.entrar(otro)
        self.assertEqual(self.nuevos(), 2)

    def test_una_marca_inventada_no_sirve(self):
        c = Client()
        c.cookies['finauto_equipo'] = f'[{self.jefe.pk}]:inventada'
        self.entrar(c)
        self.assertEqual(self.nuevos(), 1)

    def test_la_marca_de_uno_no_vale_para_otro_y_el_cliente_no_avisa(self):
        c = Client()
        self.persona('cliente-inventado')
        self.persona('otro-del-equipo', equipo=True)
        self.entrar(c, 'cliente-inventado')
        self.assertEqual(self.nuevos(), 0)
        self.entrar(c)
        self.entrar(c, 'otro-del-equipo')
        self.assertEqual(self.nuevos(), 2)
        self.entrar(c)
        self.assertEqual(self.nuevos(), 2)

    def test_cambiar_la_clave_vuelve_a_avisar_y_cada_marca_vence_sola(self):
        c = Client()
        self.persona('otro-del-equipo', equipo=True)
        self.entrar(c)
        self.entrar(c, 'otro-del-equipo')
        self.jefe.set_password('otra-clave-inventada-2')
        self.jefe.save()
        self.entrar(c, clave='otra-clave-inventada-2')
        self.assertEqual(self.nuevos(), 3)
        with patch.object(seguridad.Entrar, 'DURA', -1):
            self.entrar(c, 'otro-del-equipo')
        self.assertEqual(self.nuevos(), 4)

    def test_un_cliente_que_pasa_al_equipo_avisa(self):
        c, p = Client(), self.persona('cliente-inventado')
        self.entrar(c, 'cliente-inventado')
        self.assertNotIn('finauto_equipo', c.cookies)
        p.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        self.entrar(c, 'cliente-inventado')
        self.assertEqual(self.nuevos(), 1)

    def test_uno_viejo_sin_avisar_no_se_pierde(self):
        self.entrar(Client())
        self.assertTrue(avisos.avisar_equipos_nuevos(timezone.now() + timedelta(days=40))[1])
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(FINAUTO_AVISOS_PARA=['uno@ejemplo.test', 'dos@ejemplo.test'])
    def test_si_a_uno_no_le_llega_se_insiste_solo_con_ese(self):
        self.entrar(Client())
        with patch.object(avisos, 'mandar_mail', side_effect=lambda a, t, para: para == ['uno@ejemplo.test']):
            self.assertFalse(avisos.avisar_equipos_nuevos(timezone.now())[1])
        self.assertTrue(avisos.avisar_equipos_nuevos(timezone.now())[1])
        self.assertEqual([c.to for c in mail.outbox], [['dos@ejemplo.test']])

    @override_settings(EMAIL_HOST='')
    def test_sin_mail_lo_dice(self):
        self.entrar(Client())
        mensaje, bien = avisos.avisar_equipos_nuevos(timezone.now())
        self.assertIn('Falta configurar el mail', mensaje)
        self.assertFalse(bien)

    def test_las_paginas_solo_corren_lo_nuestro(self):
        regla = self.client.get('/cuentas/entrar/')['Content-Security-Policy']
        self.assertIn("script-src 'self';", regla)
        self.assertIn("default-src 'none'", regla)
        self.assertNotIn('Content-Security-Policy', self.client.get('/salud/'))


class SenalPrueba(SimpleTestCase):
    def setUp(self):
        self.recibidos = recibidos = []

        class Servicio(BaseHTTPRequestHandler):
            codigo = 200

            def do_GET(self):
                recibidos.append(self.path)
                self.send_response(self.codigo)
                self.send_header('Location', '/otro-lado')
                self.end_headers()

            def log_message(self, *args):
                pass
        self.servicio = Servicio
        servidor = HTTPServer(('127.0.0.1', 0), Servicio)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        self.url = f'http://127.0.0.1:{servidor.server_port}/numero-secreto'

    def test_bien_mal_y_sin_respuesta(self):
        with override_settings(FINAUTO_URL_LATIDO=self.url):
            self.assertTrue(avisos.dar_senal(True)[1])
            self.assertTrue(avisos.dar_senal(False)[1])
            self.assertEqual(self.recibidos, ['/numero-secreto', '/numero-secreto/fail'])
            for codigo in (500, 302):
                self.servicio.codigo = codigo
                mensaje, bien = avisos.dar_senal(True)
                self.assertFalse(bien)
                self.assertNotIn('secreto', mensaje)
            self.assertNotIn('/otro-lado', self.recibidos)
        self.servicio.codigo = 200
        with override_settings(FINAUTO_URL_LATIDO=self.url + '/?a=1'):
            avisos.dar_senal(False)
        self.assertEqual(self.recibidos[-1], '/numero-secreto/fail?a=1')
        with override_settings(FINAUTO_URL_LATIDO='http://127.0.0.1:1/numero-secreto'):
            self.assertEqual(avisos.dar_senal(True), ('No se pudo mandar la señal de vida.', False))


@override_settings(**CON_MAIL)
class DosTandasPrueba(TransactionTestCase):
    def test_la_segunda_se_retira(self):
        from datos.auditoria import conexion_independiente
        cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        m.Bajada.objects.create(cliente=cliente, fuente='dolar', activa=True)
        with conexion_independiente() as otra:
            otra.execute("SELECT pg_advisory_lock(hashtextextended('finauto:tanda', 0))")
            with patch.object(b, 'preparar') as preparar, patch.object(tanda, 'dar_senal') as senal:
                lineas = []
                self.assertTrue(tanda.correr_tanda(lineas.append))
                self.assertEqual(lineas, ['Ya hay otra tanda trabajando.'])
                preparar.assert_not_called()
                senal.assert_not_called()

    def test_si_se_corta_la_base_el_candado_sigue(self):
        def cortar(*args, **opciones):
            connection.close()  # Lo mismo que hace la tanda al recuperarse de un corte.
            with b.candado_de('finauto:tanda') as tomado:
                self.assertFalse(tomado)
            return True
        with patch.object(tanda, 'correr_bajadas', side_effect=cortar), patch.object(tanda, 'dar_senal', return_value=('', True)):
            self.assertTrue(tanda.correr_tanda(lambda linea: None))
        with b.candado_de('finauto:tanda') as tomado:
            self.assertTrue(tomado)

    def test_si_se_corta_la_senal_dice_que_fallo(self):
        with patch.object(tanda, 'avisar', side_effect=RuntimeError('privado')), \
                patch.object(tanda, 'dar_senal', return_value=('', True)) as senal, \
                self.assertLogs('datos.tanda', 'ERROR') as log:
            self.assertFalse(tanda.correr_tanda(lambda linea: self.assertNotIn('privado', linea)))
        senal.assert_called_once_with(False)
        self.assertNotIn('privado', str(log.output))


class AjustesPrueba(SimpleTestCase):
    def arrancar(self, codigo='import finauto.settings', **entorno):
        base = {k: v for k, v in os.environ.items() if not k.startswith('FINAUTO_')}
        return subprocess.run([sys.executable, '-c', codigo], capture_output=True, text=True,
                              cwd=Path(__file__).resolve().parents[2],
                              env=dict(base, FINAUTO_DEBUG='1', FINAUTO_DB_URL='postgresql://x@/x', **entorno))

    def test_configuracion_a_medias_no_arranca(self):
        completo = dict(FINAUTO_MAIL_SERVIDOR='mail.ejemplo.test', FINAUTO_MAIL_USUARIO='u',
                        FINAUTO_MAIL_CLAVE='clave-inventada', FINAUTO_MAIL_DE='finauto@ejemplo.test')
        self.assertEqual(self.arrancar(**completo, FINAUTO_URL_LATIDO='https://ejemplo.test/x').returncode, 0)
        for cambio in (dict(completo, FINAUTO_MAIL_USUARIO=''), dict(completo, FINAUTO_MAIL_PUERTO='abc'),
                       dict(FINAUTO_URL_LATIDO='http://ejemplo.test/numero-secreto')):
            r = self.arrancar(**cambio)
            self.assertNotEqual(r.returncode, 0)
            for privado in ('clave-inventada', 'numero-secreto'):
                self.assertNotIn(privado, r.stderr)

    def test_el_mail_y_los_respaldos_se_pueden_cargar_juntos(self):
        juntos = dict(FINAUTO_MAIL_SERVIDOR='mail.ejemplo.test', FINAUTO_MAIL_USUARIO='u', FINAUTO_MAIL_CLAVE='clave-inventada', FINAUTO_MAIL_DE='finauto@ejemplo.test',
                      FINAUTO_RESUMEN_PARA='uno@ejemplo.test')
        mirar = 'import os, finauto.settings as s; print(s.EMAIL_HOST, s.DEFAULT_FROM_EMAIL, s.FINAUTO_RESUMEN_PARA)'
        # Una que ya estaba cargada manda; las vacías se completan.
        r = self.arrancar(mirar, FINAUTO_SERVICIOS=json.dumps(juntos), FINAUTO_MAIL_DE='otro@ejemplo.test', FINAUTO_MAIL_SERVIDOR='')
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "mail.ejemplo.test otro@ejemplo.test ['uno@ejemplo.test']"), r.stderr)
        for malo in ('{"FINAUTO_MAIL_CLAVE": "clave-inventada"', '{"FINAUTO_SECRET_KEY": "clave-inventada"}', '{"FINAUTO_MAIL_CLAVE": 1}', '["clave-inventada"]'):
            r = self.arrancar(FINAUTO_SERVICIOS=malo)
            self.assertNotEqual(r.returncode, 0, malo)
            self.assertNotIn('clave-inventada', r.stderr)

    def test_el_proceso_que_sale_a_internet_no_recibe_ajustes(self):
        with patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO='x', FINAUTO_MAIL_CLAVE='x', AWS_SECRET_ACCESS_KEY='x', OTRA_CLAVE='x',
                        FINAUTO_DRIVE='/tmp'), patch.object(b.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'x')) as run:
            for fuente, propias in (('dolar', set()), ('galicia', {'FINAUTO_DRIVE'})):
                with self.assertRaises(b.Fallo):
                    b.preparar(m.Cliente(codigo='ejemplo'), fuente, {}, timezone.now())
                recibe = set(run.call_args.kwargs['env'])
                self.assertEqual(recibe - set(b.ENTORNO), propias)
                self.assertIn('PATH', recibe)
