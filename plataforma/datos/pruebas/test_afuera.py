"""El respaldo diario contra un almacenamiento de mentira en esta misma máquina, y el usuario limitado de la base."""
import base64
import hashlib
import hmac
import io
import os
import re
import threading
import urllib.parse
from datetime import datetime, timedelta, timezone as zona
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from cryptography.fernet import Fernet
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, ProgrammingError, connection, transaction
from django.db.utils import ConnectionHandler
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from datos import afuera, avisos, models as m, respaldo, tanda

AHORA = datetime(2026, 12, 20, 10, tzinfo=ZoneInfo('America/Argentina/Buenos_Aires'))
EJEMPLOS = Path(__file__).parent / 'ejemplos'


class FirmaPrueba(SimpleTestCase):
    def test_ejemplos_publicados_por_amazon(self):
        """Los dos ejemplos de la documentación de S3, con sus claves de muestra y sus firmas esperadas."""
        comunes = dict(usuario='AKIAIOSFODNN7EXAMPLE', secreto='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY', region='us-east-1',
                       momento=datetime(2013, 5, 24, tzinfo=zona.utc), contenido=afuera.VACIO)
        for url, otros, firma in (
                ('/test.txt', {'range': 'bytes=0-9'}, 'f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41'),
                ('/?max-keys=2&prefix=J', None, '34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7')):
            r = afuera.firmar('GET', 'https://examplebucket.s3.amazonaws.com' + url, otros=otros, **comunes)
            self.assertTrue(r['Authorization'].endswith('Signature=' + firma), url)
        r = afuera.firmar('PUT', 'https://examplebucket.s3.amazonaws.com/test%24file.text', **dict(comunes, contenido=hashlib.sha256(b'Welcome to Amazon S3.').hexdigest()),
                          otros={'date': 'Fri, 24 May 2013 00:00:00 GMT', 'x-amz-storage-class': 'REDUCED_REDUNDANCY'})
        self.assertTrue(r['Authorization'].endswith('Signature=98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd'))


class Almacen:
    """Comprueba la firma, la huella y que no se pise nada, como uno de verdad que no deja borrar por un tiempo."""
    USUARIO, SECRETO = 'usuario-inventado', 'secreto-inventado'

    def __init__(self):
        self.objetos, self.pedidos, self.codigo, self.romper, self.sin_lista = {}, [], 200, False, False
        almacen = self

        class Servicio(BaseHTTPRequestHandler):
            def responder(self, cuerpo=b'', codigo=None):
                self.send_response(codigo or almacen.codigo)
                self.send_header('Content-Length', str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

            def firma_mala(self, cuerpo=b''):
                nombres = self.headers['Authorization'].split('SignedHeaders=')[1].split(',')[0].split(';')
                sha, fecha = self.headers['x-amz-content-sha256'], self.headers['x-amz-date']
                esperada = afuera.firmar(self.command, f"http://{self.headers['Host']}{self.path}", almacen.USUARIO, almacen.SECRETO, 'auto',
                    datetime.strptime(fecha, '%Y%m%dT%H%M%SZ'), sha, {n: self.headers[n] for n in nombres if n != 'host' and not n.startswith('x-amz-')})
                return esperada['Authorization'] != self.headers['Authorization'] or sha != hashlib.sha256(cuerpo).hexdigest()

            def do_PUT(self):
                cuerpo = self.rfile.read(int(self.headers['Content-Length']))
                almacen.pedidos.append(('PUT', self.path))
                if self.firma_mala(cuerpo):
                    return self.responder(b'PRIVADO', 403)
                if self.headers['Content-MD5'] != base64.b64encode(hashlib.md5(cuerpo).digest()).decode():
                    return self.responder(b'PRIVADO', 400)
                if self.headers['If-None-Match'] == '*' and self.path.split('/')[-1] in almacen.objetos:
                    return self.responder(b'PRIVADO', 412)
                if almacen.codigo == 200:
                    almacen.objetos[self.path.split('/')[-1]] = cuerpo[:-1] + b'x' if almacen.romper else cuerpo
                self.responder(b'PRIVADO' if almacen.codigo != 200 else b'')

            def do_GET(self):
                almacen.pedidos.append(('GET', self.path))
                url = urllib.parse.urlsplit(self.path)
                if self.firma_mala() or url.query and almacen.sin_lista:
                    return self.responder(b'PRIVADO', 403)
                if url.query:
                    consulta = dict(urllib.parse.parse_qsl(url.query))
                    nombres = [n for n in sorted(almacen.objetos) if n.startswith(consulta['prefix'])] + ['ajeno.txt']
                    # De a uno, para probar que se siguen todas las páginas.
                    i = int(consulta.get('continuation-token', 0))
                    sigue = f'<NextContinuationToken>{i + 1}</NextContinuationToken>' if i + 1 < len(nombres) else ''
                    return self.responder(f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Contents><Key>{nombres[i]}'
                                          f'</Key></Contents>{sigue}</ListBucketResult>'.encode())
                esta = url.path.split('/')[-1] in almacen.objetos
                self.responder(almacen.objetos.get(url.path.split('/')[-1], b'PRIVADO'), None if esta or almacen.codigo != 200 else 404)

            def log_message(self, *args):
                pass
        self.servidor = ThreadingHTTPServer(('127.0.0.1', 0), Servicio)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.servidor.server_port}/respaldos'

    def cerrar(self):
        self.servidor.shutdown()
        self.servidor.server_close()


@override_settings(DEBUG=True, EMAIL_HOST='mail.ejemplo.test', DEFAULT_FROM_EMAIL='finauto@ejemplo.test',
                   FINAUTO_AVISOS_PARA=['avisos@ejemplo.test'], FINAUTO_URL_LATIDO='')
class RespaldoAfuera(TransactionTestCase):
    def setUp(self):
        m.Cliente.objects.create(codigo='ejemplo', nombre='Comercio inventado')
        self.almacen = Almacen()
        self.addCleanup(self.almacen.cerrar)
        entorno = patch.dict(os.environ, FINAUTO_CLAVE_RESPALDO=Fernet.generate_key().decode(), FINAUTO_RESPALDO_URL=self.almacen.url,
                             FINAUTO_RESPALDO_USUARIO=Almacen.USUARIO, FINAUTO_RESPALDO_SECRETO=Almacen.SECRETO)
        entorno.start()
        self.addCleanup(entorno.stop)

    def tanda(self, ahora=AHORA):
        lineas = []
        with patch('django.utils.timezone.now', return_value=ahora):
            tanda.correr_tanda(lineas.append)
        texto = '\n'.join(lineas)
        for privado in ('PRIVADO', 'inventado', '127.0.0.1'):
            self.assertNotIn(privado, texto)
        return texto

    def test_uno_por_dia_comprobado_y_se_puede_traer(self):
        self.assertIn('Respaldo del día guardado afuera', self.tanda())
        nombre, = self.almacen.objetos
        self.assertNotIn(b'Comercio', self.almacen.objetos[nombre])
        self.assertNotIn('Respaldo', self.tanda(AHORA + timedelta(hours=3)))
        self.assertNotIn('Respaldo', self.tanda(AHORA + timedelta(hours=16)))  # Las 2 de la mañana: todavía no.
        self.assertIn('guardado afuera', self.tanda(AHORA + timedelta(hours=18)))
        self.assertEqual(len(self.almacen.objetos), 2)
        self.assertEqual({metodo for metodo, _ in self.almacen.pedidos}, {'PUT', 'GET'})
        with TemporaryDirectory() as carpeta:
            salida = io.StringIO()
            call_command('respaldo', 'traer', '--carpeta', carpeta, stdout=salida)
            self.assertIn('es igual al original', salida.getvalue())
            self.assertIn(max(self.almacen.objetos), salida.getvalue())
            with self.assertRaisesMessage(CommandError, 'No se pisó'):
                call_command('respaldo', 'traer', '--carpeta', carpeta, stdout=salida)
            self.assertEqual(respaldo.probar(Path(carpeta) / max(self.almacen.objetos))[1], [])  # El que estaba sigue entero.
            self.assertEqual(len(list(Path(carpeta).iterdir())), 1)
            for nombre, motivo in (('../otro', 'no es de un respaldo'), ('finauto_2020-01-01_030000.respaldo', 'no está afuera')):
                with self.assertRaisesMessage(CommandError, motivo):
                    call_command('respaldo', 'traer', '--carpeta', carpeta, '--nombre', nombre, stdout=salida)
            # Con el nombre alcanza, aunque la clave no pueda ver la lista.
            self.almacen.sin_lista = True
            call_command('respaldo', 'traer', '--carpeta', carpeta, '--nombre', min(self.almacen.objetos), stdout=salida)

    def test_nunca_pisa_uno_de_afuera(self):
        with TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'finauto_2026-12-20_100000.respaldo'
            ruta.write_bytes(b'primero')
            afuera.subir(ruta)
            ruta.write_bytes(b'segundo')
            with self.assertRaisesMessage(afuera.ErrorRespaldo, 'No se pisó'):
                afuera.subir(ruta)
        self.assertEqual(list(self.almacen.objetos.values()), [b'primero'])

    def test_clave_equivocada_y_sin_permiso_para_la_lista(self):
        with patch.dict(os.environ, FINAUTO_RESPALDO_SECRETO='otro-inventado'):
            self.assertIn('HTTP 403', self.tanda())
        self.assertEqual(self.almacen.objetos, {})
        self.almacen.sin_lista = True
        self.assertIn('HTTP 403', self.tanda(AHORA + timedelta(hours=2)))
        self.assertIsNotNone(afuera.problema(AHORA + timedelta(hours=2)))

    def test_una_constancia_que_no_vale_no_frena_ni_calla(self):
        def constancia(accion, momento, archivo='finauto_2026-12-20_093000.respaldo', **detalle):
            with patch('django.utils.timezone.now', return_value=momento):
                afuera.registrar(accion, detalle=dict(archivo=archivo, sha256='x', bytes=1, **detalle))
        constancia(afuera.BIEN, AHORA)                                                            # Inventada: sin sello.
        constancia(afuera.BIEN, AHORA, sello='0' * 64)
        futuro = dict(archivo='finauto_2027-06-01_030000.respaldo', sha256='x', bytes=1)          # Con sello, pero de un reloj adelantado.
        constancia(afuera.BIEN, AHORA, futuro['archivo'], sello=afuera.sello(futuro))
        constancia(afuera.MAL, AHORA + timedelta(days=200))
        self.assertIn('Todavía no hay', afuera.problema(AHORA))
        self.assertIn('guardado afuera', self.tanda())
        self.assertIsNone(afuera.problema(AHORA))
        # Con otra clave ese respaldo ya no se abre: no cuenta, y se hace uno nuevo.
        with patch.dict(os.environ, FINAUTO_CLAVE_RESPALDO=Fernet.generate_key().decode()):
            self.assertIn('Todavía no hay', afuera.problema(AHORA + timedelta(hours=1)))
            self.assertIn('guardado afuera', self.tanda(AHORA + timedelta(hours=1)))
        with patch.dict(os.environ, FINAUTO_CLAVE_RESPALDO=''):
            self.assertIn('FINAUTO_CLAVE_RESPALDO', afuera.problema(AHORA))

    def test_no_avisa_resuelto_sin_un_respaldo(self):
        with patch.dict(os.environ, FINAUTO_RESPALDO_SECRETO=''), override_settings(DEBUG=False):
            self.assertIn('no está configurado', afuera.problema(AHORA))
        # Recién configurado y todavía sin intentar: sigue siendo un problema.
        self.assertIn('Todavía no hay', afuera.problema(AHORA))

    def test_falla_reintenta_cada_hora_y_avisa(self):
        self.almacen.codigo = 403
        self.assertIn('HTTP 403', self.tanda())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Servidor · Todavía no hay ningún respaldo bueno guardado afuera.', mail.outbox[0].body)
        pedidos = len(self.almacen.pedidos)
        self.tanda(AHORA + timedelta(minutes=30))
        self.assertEqual(len(self.almacen.pedidos), pedidos)
        self.almacen.codigo = 200
        self.assertIn('guardado afuera', self.tanda(AHORA + timedelta(minutes=61)))
        self.assertIn('Servidor · el respaldo diario volvió a funcionar.', mail.outbox[1].body)

    def test_una_falla_inesperada_no_frena_los_avisos(self):
        with patch.object(afuera, 'hacer', side_effect=OSError('PRIVADO: disco lleno')):
            self.assertIn('Respaldo del día: No se pudo hacer (OSError).', self.tanda())
        self.assertIn('Todavía no hay ningún respaldo bueno guardado afuera.', mail.outbox[0].body)
        self.assertNotIn('PRIVADO', str(m.RegistroAcceso.objects.get(accion=afuera.MAL).detalle))

    def test_llega_distinto_o_no_se_puede_recuperar(self):
        self.almacen.romper = True
        self.assertIn('llegó distinto', self.tanda())
        self.almacen.romper = False
        self.almacen.pedidos.clear()
        with patch.object(respaldo, 'probar', return_value=({}, ['falta algo'])):
            self.assertIn('no se pudo recuperar', self.tanda(AHORA + timedelta(hours=2)))
        self.assertEqual(self.almacen.pedidos, [])
        self.assertFalse(m.RegistroAcceso.objects.filter(accion=afuera.BIEN).exists())

    def test_sin_conexion_ni_configuracion(self):
        with patch.dict(os.environ, FINAUTO_RESPALDO_URL='http://127.0.0.1:1/x'):
            self.assertIn('no contestó bien', self.tanda())
        with patch.dict(os.environ, FINAUTO_RESPALDO_SECRETO=''):
            self.assertIsNone(afuera.diario(AHORA))
            self.assertIsNone(afuera.problema(AHORA))
            with override_settings(DEBUG=False):
                self.assertIn('no está configurado', afuera.problema(AHORA))
        with override_settings(DEBUG=False), self.assertRaisesMessage(afuera.ErrorRespaldo, 'https'):
            afuera.pedir('GET')

    def test_avisa_si_el_ultimo_es_viejo(self):
        self.tanda()
        self.assertIsNone(afuera.problema(AHORA + timedelta(hours=25)))
        self.assertIn('es del', afuera.problema(AHORA + timedelta(hours=27)))


class UsuarioBase(TransactionTestCase):
    CLAVE = 'clave-inventada-para-la-base'

    def setUp(self):
        self.NOMBRE = 'finauto_prueba_' + uuid4().hex[:12]  # Uno propio: nunca se borra un usuario que ya estaba.
        self.addCleanup(self.borrar)

    def borrar(self):
        with connection.cursor() as c:
            c.execute('RESET ROLE')
            c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [self.NOMBRE])
            if c.fetchone():
                c.execute(f'DROP OWNED BY {self.NOMBRE}; DROP ROLE {self.NOMBRE}')

    def crear(self, entrada=CLAVE, *extra):
        with patch('sys.stdin', io.StringIO(entrada)):
            call_command('usuario_base', '--nombre', self.NOMBRE, *extra, stdout=io.StringIO())

    def test_trabaja_pero_no_puede_lo_prohibido(self):
        self.crear()
        self.crear(entrada='')  # Repetir después de una migración no pide la contraseña.
        cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        with connection.cursor() as c:
            c.execute(f'SET ROLE {self.NOMBRE}')
            call_command('importar_csv', cliente='ejemplo', carpeta=EJEMPLOS, stdout=io.StringIO())
            self.assertTrue(m.Venta.objects.exists())
            self.assertEqual(list(m.Corrida.objects.filter(estado='fallo', es_control=False).values_list('fuente', flat=True)), [])
            m.Guardado.objects.create(cliente=cliente, fuente='dolar', nombre='x').delete()
            for orden in ('TRUNCATE datos_venta CASCADE', 'TRUNCATE datos_registroacceso', 'DROP TABLE datos_aviso',
                          'ALTER TABLE datos_registroacceso DISABLE TRIGGER ALL', 'CREATE TABLE public.nueva (id int)',
                          'UPDATE datos_original SET tamano = 0', 'DELETE FROM datos_cambio', 'DELETE FROM datos_registroacceso',
                          'DELETE FROM datos_venta', 'DELETE FROM datos_corrida', 'DELETE FROM datos_cliente', 'DELETE FROM auth_user',
                          "INSERT INTO django_migrations (app, name, applied) VALUES ('x', 'x', now())",
                          'DROP FUNCTION datos_rechazar_mutacion() CASCADE', 'CREATE ROLE otro'):
                with self.subTest(orden=orden), self.assertRaises(ProgrammingError) as fallo, transaction.atomic():
                    c.execute(orden)
                self.assertIsInstance(fallo.exception.__cause__, psycopg.errors.InsufficientPrivilege)
            with self.assertRaises(IntegrityError), transaction.atomic():
                c.execute('UPDATE datos_corrida SET original_id = NULL WHERE original_id IS NOT NULL AND NOT es_control')

    def test_permisos_que_llegan_por_otro_lado(self):
        self.crear()
        with connection.cursor() as c:
            c.execute('GRANT TRUNCATE ON datos_venta TO PUBLIC')
            self.addCleanup(self.ejecutar, 'REVOKE TRUNCATE ON datos_venta FROM PUBLIC')
        with self.assertRaisesMessage(CommandError, 'datos_venta (TRUNCATE)'):
            self.crear()
        self.ejecutar('REVOKE TRUNCATE ON datos_venta FROM PUBLIC')
        self.ejecutar('GRANT UPDATE (sha256) ON datos_original TO PUBLIC')
        with self.assertRaisesMessage(CommandError, 'datos_original (UPDATE en una columna)'):
            self.crear()
        self.ejecutar('REVOKE UPDATE (sha256) ON datos_original FROM PUBLIC')
        for orden, deshacer in ((f'GRANT pg_write_all_data TO {self.NOMBRE}', f'REVOKE pg_write_all_data FROM {self.NOMBRE}'),
                                (f'ALTER ROLE {self.NOMBRE} BYPASSRLS', f'ALTER ROLE {self.NOMBRE} NOBYPASSRLS'),
                                (f'CREATE SCHEMA propio_prueba AUTHORIZATION {self.NOMBRE}', 'DROP SCHEMA propio_prueba')):
            self.ejecutar(orden)
            with self.subTest(orden=orden), self.assertRaisesMessage(CommandError, 'más permisos'):
                self.crear()
            self.ejecutar(deshacer)
        self.ejecutar(f'GRANT UPDATE (sha256) ON datos_original TO {self.NOMBRE}')  # Suelto y sobre una columna: se saca al ajustar.
        self.crear()
        with connection.cursor() as c:
            c.execute("SELECT has_any_column_privilege(%s, 'datos_original', 'UPDATE')", [self.NOMBRE])
            self.assertEqual(c.fetchone(), (False,))

    @staticmethod
    def ejecutar(orden):
        with connection.cursor() as c:
            c.execute(orden)

    def test_despues_de_restaurar_hay_que_volver_a_darle_permiso(self):
        """El camino completo de una pérdida: respaldo, base nueva, permisos, y recién ahí trabaja."""
        self.crear()
        m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        base = 'test_restaurada_' + uuid4().hex[:8]
        self.ejecutar(f'CREATE DATABASE {base}')
        self.addCleanup(self.ejecutar, f'DROP DATABASE {base} WITH (FORCE)')
        dueno = dict(connection.get_connection_params(), dbname=base)
        limitado = respaldo.datos_conexion(dict(dueno, user=self.NOMBRE, password=self.CLAVE))
        with TemporaryDirectory() as carpeta, patch.dict(os.environ, FINAUTO_CLAVE_RESPALDO=Fernet.generate_key().decode()):
            ruta, _ = respaldo.crear(connection.get_connection_params(), carpeta)
            self.assertEqual(respaldo.restaurar(ruta, dueno)[1], [])
        with psycopg.connect(**limitado) as c, self.assertRaises(psycopg.errors.InsufficientPrivilege):
            c.execute('SELECT * FROM datos_cliente')
        otra = ConnectionHandler({'default': dict(connection.settings_dict, NAME=base)})['default']
        with patch('datos.management.commands.usuario_base.connection', otra):
            call_command('usuario_base', '--nombre', self.NOMBRE, stdout=io.StringIO())
        otra.close()
        with psycopg.connect(**limitado) as c:
            self.assertEqual(c.execute('SELECT codigo FROM datos_cliente').fetchall(), [('ejemplo',)])
            c.execute("UPDATE datos_cliente SET nombre = 'Otro'")
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                c.execute('DELETE FROM datos_cliente')

    def test_puede_hacer_el_respaldo(self):
        self.crear()
        parametros = dict(connection.get_connection_params(), user=self.NOMBRE, password=self.CLAVE)
        with TemporaryDirectory() as carpeta, patch.dict(os.environ, FINAUTO_CLAVE_RESPALDO=Fernet.generate_key().decode()):
            ruta, _ = respaldo.crear(parametros, carpeta)
            self.assertEqual(respaldo.probar(ruta)[1], [])

    def test_instalar(self):
        """Lo que corre el servidor antes de cada versión: base al día y usuario limitado, sin preguntar nada."""
        salida = io.StringIO()
        with patch.dict(os.environ, FINAUTO_DB_CLAVE_APP=self.CLAVE), patch('sys.stdin', io.StringIO('')):
            for _ in range(2):  # Repetirlo no cambia nada.
                call_command('instalar', nombre=self.NOMBRE, stdout=salida)
        self.assertNotIn(self.CLAVE, salida.getvalue())
        self.assertTrue(self.es_la_clave(self.CLAVE))
        self.assertFalse(self.es_la_clave(self.CLAVE + 'x'))
        with connection.cursor() as c:
            c.execute(f'SET ROLE {self.NOMBRE}')
            call_command('migrate', check_unapplied=True, stdout=io.StringIO())  # El control previo de la web, con el usuario limitado.
        for corta in ('', 'corta'):
            with patch.dict(os.environ, FINAUTO_DB_CLAVE_APP=corta), self.assertRaisesMessage(CommandError, 'No se cambió nada'):
                call_command('instalar', nombre=self.NOMBRE, stdout=salida)
        self.ejecutar('RESET ROLE')
        self.assertTrue(self.es_la_clave(self.CLAVE))
        self.ejecutar(f'ALTER ROLE {self.NOMBRE} CREATEDB')
        with patch.dict(os.environ, FINAUTO_DB_CLAVE_APP=self.CLAVE), self.assertRaisesMessage(CommandError, 'La base quedó al día, pero el usuario limitado no'):
            call_command('instalar', nombre=self.NOMBRE, stdout=salida)

    def es_la_clave(self, clave):
        """La base de prueba deja entrar sin contraseña: se hace la misma cuenta que hace Postgres para aceptarla."""
        with connection.cursor() as c:
            c.execute('SELECT rolpassword FROM pg_authid WHERE rolname = %s', [self.NOMBRE])
            vueltas, sal, _, servidor = re.fullmatch(r'SCRAM-SHA-256\$(\d+):([^$]+)\$([^:]+):(.+)', c.fetchone()[0]).groups()
        salada = hashlib.pbkdf2_hmac('sha256', clave.encode(), base64.b64decode(sal), int(vueltas))
        return hmac.digest(salada, b'Server Key', 'sha256') == base64.b64decode(servidor)

    def test_rechazos(self):
        with self.assertRaisesMessage(CommandError, '20 caracteres'):
            self.crear('corta')
        with self.assertRaisesMessage(CommandError, 'más permisos'):
            call_command('usuario_base', '--nombre', 'postgres', stdout=io.StringIO())
        with self.assertRaisesMessage(CommandError, 'minúsculas'):
            call_command('usuario_base', '--nombre', 'x"; DROP', stdout=io.StringIO())
