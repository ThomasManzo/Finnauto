"""Respaldos de punta a punta y arranque con el desarrollo apagado, todo con datos inventados."""
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlencode

import psycopg
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, connection
from django.test import SimpleTestCase, TransactionTestCase

from datos import models as m, respaldo

RAIZ = Path(__file__).resolve().parents[2]
CLAVE = Fernet.generate_key().decode()


class RespaldoPrueba(TransactionTestCase):
    def setUp(self):
        self.cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Comercio inventado Ñandú')
        call_command('importar_csv', cliente='ejemplo', carpeta=Path(__file__).parent / 'ejemplos', stdout=StringIO())
        temporal = tempfile.TemporaryDirectory(prefix='finauto-prueba-')
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)
        entorno = patch.dict(os.environ, FINAUTO_CLAVE_RESPALDO=CLAVE)
        entorno.start()
        self.addCleanup(entorno.stop)

    def crear(self):
        return respaldo.crear(connection.get_connection_params(), self.carpeta)

    def correr(self, *argumentos):
        salida = StringIO()
        call_command('respaldo', *argumentos, stdout=salida)
        return salida.getvalue()

    def test_crear_y_probar(self):
        salida = self.correr('crear', '--carpeta', str(self.carpeta))
        archivo, = self.carpeta.iterdir()
        self.assertIn(archivo.name, salida)
        self.assertEqual(archivo.stat().st_mode & 0o777, 0o600)
        crudo = archivo.read_bytes()
        for visible in (b'datos_venta', 'Ñandú'.encode(), b'PGDMP'):
            self.assertNotIn(visible, crudo)
        self.assertIn('es igual al original', self.correr('probar', '--archivo', str(archivo)))
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='respaldo_creado').count(), 1)

    def test_restaurar_conserva_datos_y_protecciones(self):
        ruta, inventario = self.crear()
        self.assertGreater(inventario['tablas']['public.datos_original'][0], 0)
        self.assertTrue(any('acceso_no_truncate' in p for p in inventario['protecciones']))
        with respaldo.postgres_descartable() as destino:
            self.assertEqual(respaldo.restaurar(ruta, destino)[1], [])
            with psycopg.connect(**destino) as c:
                self.assertEqual(c.execute('SELECT nombre FROM datos_cliente').fetchall(), [('Comercio inventado Ñandú',)])
                with self.assertRaises(psycopg.errors.CheckViolation):
                    c.execute('DELETE FROM datos_original')
            # Los números automáticos siguen de largo: una carga nueva no choca con las viejas.
            with psycopg.connect(**destino) as c:
                nuevo = c.execute("INSERT INTO datos_cliente (codigo, nombre, activo) VALUES ('otro', 'Otro', true) RETURNING id").fetchone()[0]
                self.assertGreater(nuevo, self.cliente.pk)
            # Mismo número de filas y otro contenido: tiene que saltar.
            with psycopg.connect(**destino) as c:
                c.execute("DELETE FROM datos_cliente WHERE codigo='otro'")
                c.execute("UPDATE datos_cliente SET nombre='Cambiado'")
            with psycopg.connect(**destino) as c:
                self.assertEqual(respaldo.comparar(inventario, respaldo.inventariar(c)),
                                 ['public.datos_cliente: misma cantidad de filas, distinto contenido'])
                c.execute('DROP TRIGGER original_inmutable ON datos_original')
                self.assertIn('protecciones: falta datos_original.original_inmutable.O',
                              respaldo.comparar(inventario, respaldo.inventariar(c)))
            # La base ya tiene datos: no se pisa.
            with self.assertRaisesRegex(respaldo.ErrorRespaldo, 'no está vacía'):
                respaldo.restaurar(ruta, destino)
            with psycopg.connect(**destino) as c:
                self.assertEqual(c.execute('SELECT nombre FROM datos_cliente').fetchall(), [('Cambiado',)])

    def test_restaura_el_mismo_archivo_que_comprobo(self):
        ruta, _ = self.crear()
        m.Cliente.objects.create(codigo='despues', nombre='Entró después')
        otro, _ = respaldo.crear(connection.get_connection_params(), self.subcarpeta('otra'))
        revisar = respaldo.revisar
        with respaldo.postgres_descartable() as destino:
            # Justo después de comprobarlo, alguien pone otro respaldo (también bueno) con el mismo nombre.
            def revisar_y_cambiar(archivo, llave):
                resultado = revisar(archivo, llave)
                os.replace(otro, ruta)
                return resultado
            with patch('datos.respaldo.revisar', revisar_y_cambiar):
                self.assertEqual(respaldo.restaurar(ruta, destino)[1], [])
            with psycopg.connect(**destino) as c:
                self.assertEqual(c.execute('SELECT codigo FROM datos_cliente').fetchall(), [('ejemplo',)])

    def test_si_escriben_encima_del_archivo_no_entra_nada(self):
        ruta, _ = self.crear()
        m.Cliente.objects.create(codigo='despues', nombre='Entró después')
        otro, _ = respaldo.crear(connection.get_connection_params(), self.subcarpeta('otra'))
        revisar = respaldo.revisar
        with respaldo.postgres_descartable() as destino:
            def revisar_y_pisar(archivo, llave):
                resultado = revisar(archivo, llave)
                ruta.write_bytes(otro.read_bytes())
                return resultado
            with patch('datos.respaldo.revisar', revisar_y_pisar), self.assertRaises(respaldo.ErrorRespaldo):
                respaldo.restaurar(ruta, destino)
            with psycopg.connect(**destino) as c:
                self.assertEqual(respaldo.objetos(c), set())

    def test_si_no_quedo_igual_la_base_vuelve_a_quedar_vacia(self):
        ruta, _ = self.crear()
        with respaldo.postgres_descartable() as destino:
            for ajenas in (False, True):
                def comparar(esperado, encontrado):
                    if ajenas:
                        encontrado['tablas']['public.de_otro'] = [0, '0']
                    return ['algo: distinto']
                with patch('datos.respaldo.comparar', comparar):
                    self.assertEqual(respaldo.restaurar(ruta, destino)[1][0], 'algo: distinto')
                with psycopg.connect(**destino) as c:
                    self.assertEqual(bool(respaldo.objetos(c)), ajenas)

    def test_vacia_quiere_decir_sin_nada(self):
        ruta, _ = self.crear()
        for crear in ('CREATE VIEW cosa AS SELECT 1', 'CREATE SEQUENCE cosa', "CREATE TYPE cosa AS ENUM ('a')", 'CREATE SCHEMA cosa',
                      "CREATE FUNCTION cosa() RETURNS int LANGUAGE sql AS 'SELECT 1'"):
            with self.subTest(crear), respaldo.postgres_descartable() as destino:
                with psycopg.connect(**destino) as c:
                    c.execute(crear)
                with self.assertRaisesRegex(respaldo.ErrorRespaldo, 'no está vacía'):
                    respaldo.restaurar(ruta, destino)

    def test_contador_atrasado_salta(self):
        ruta, inventario = self.crear()
        nombre = 'public.datos_cliente_id_seq'
        self.assertGreater(inventario['contadores'][nombre], self.cliente.pk)
        for valor, esperado in ((inventario['contadores'][nombre] - 1, [f'contadores: {nombre} quedó atrasado o falta']), (inventario['contadores'][nombre] + 5, [])):
            self.assertEqual(respaldo.comparar(inventario, dict(inventario, contadores={**inventario['contadores'], nombre: valor})), esperado)
        # Los respaldos de antes no traían los contadores: se siguen pudiendo comparar.
        self.assertEqual(respaldo.comparar({k: v for k, v in inventario.items() if k != 'contadores'}, inventario), [])

    def test_si_el_ensayo_sale_mal_la_base_definitiva_no_se_toca(self):
        with patch.dict('os.environ', {'FINAUTO_DB_DESTINO_URL': 'postgresql://x@localhost/otra'}), patch('datos.respaldo.probar', return_value=({}, ['algo: distinto'])), patch('datos.respaldo.restaurar') as real:
            with self.assertRaisesMessage(CommandError, 'NO es igual'):
                self.correr('restaurar', '--archivo', 'x')
            real.assert_not_called()

    def test_comando_restaurar_usa_solo_el_destino_indicado(self):
        ruta, _ = self.crear()
        with self.assertRaisesRegex(CommandError, 'FINAUTO_DB_DESTINO_URL'):
            self.correr('restaurar', '--archivo', str(ruta))
        with respaldo.postgres_descartable() as d:
            url = 'postgresql://postgres@/postgres?' + urlencode({'host': d['host'], 'port': d['port']})
            with patch.dict(os.environ, FINAUTO_DB_DESTINO_URL=url):
                self.assertIn('es igual al original', self.correr('restaurar', '--archivo', str(ruta)))

    def test_diferencias_dan_error(self):
        ruta, inventario = self.crear()
        with patch('datos.respaldo.probar', return_value=(inventario, ['datos_venta: falta la tabla'])):
            with self.assertRaisesRegex(CommandError, 'no uses este respaldo'):
                self.correr('probar', '--archivo', str(ruta))

    def test_archivos_alterados_se_rechazan(self):
        ruta, _ = self.crear()
        entero = ruta.read_bytes()
        partes, resto = [], entero[len(respaldo.MARCA):]
        while resto:
            largo = 4 + int.from_bytes(resto[:4], 'big')
            partes.append(resto[:largo])
            resto = resto[largo:]
        self.assertGreaterEqual(len(partes), 3)
        otro, _ = respaldo.crear(connection.get_connection_params(), self.subcarpeta('otra'))
        ajena = otro.read_bytes()[len(respaldo.MARCA):]
        ajena = ajena[:4 + int.from_bytes(ajena[:4], 'big')]
        medio = bytearray(entero)
        medio[len(medio) // 2] ^= 1
        casos = {
            'cortado': entero[:-10], 'sin final': respaldo.MARCA + b''.join(partes[:-1]),
            'vacío': b'', 'solo marca': respaldo.MARCA, 'con agregado': entero + b'x', 'repetido': entero + partes[-1],
            'alterado': bytes(medio), 'sin inventario': respaldo.MARCA + b''.join(partes[1:]),
            'sin datos en el medio': respaldo.MARCA + partes[0] + partes[-1],
            'desordenado': respaldo.MARCA + partes[1] + partes[0] + b''.join(partes[2:]),
            'inventario de otro': respaldo.MARCA + ajena + b''.join(partes[1:]),
            'largo inventado': respaldo.MARCA + b'\xff\xff\xff\xff' + partes[0],
        }
        malo = self.carpeta / 'malo'
        for nombre, contenido in casos.items():
            with self.subTest(nombre):
                malo.write_bytes(contenido)
                # Ni siquiera llega a levantar el Postgres de prueba.
                with patch('datos.respaldo.postgres_descartable', side_effect=AssertionError), \
                        self.assertRaises(respaldo.ErrorRespaldo):
                    respaldo.probar(malo)
        with patch.dict(os.environ, FINAUTO_CLAVE_RESPALDO=Fernet.generate_key().decode()), \
                self.assertRaisesRegex(respaldo.ErrorRespaldo, 'clave'):
            respaldo.probar(ruta)
        with self.assertRaises(respaldo.ErrorRespaldo):
            respaldo.probar(self.carpeta / 'no-existe')

    def subcarpeta(self, nombre):
        ruta = self.carpeta / nombre
        ruta.mkdir()
        return ruta

    def test_claves(self):
        for entorno in ({'FINAUTO_CLAVE_RESPALDO': ''}, {'FINAUTO_CLAVE_RESPALDO': 'no-sirve'},
                        {'FINAUTO_CLAVES_CIFRADO': Fernet.generate_key().decode() + ', ' + CLAVE}):
            with self.subTest(list(entorno)), patch.dict(os.environ, entorno), \
                    self.assertRaisesRegex(respaldo.ErrorRespaldo, 'FINAUTO_CLAVE_RESPALDO') as error:
                self.crear()
            self.assertNotIn(CLAVE, str(error.exception))
        self.assertEqual(list(self.carpeta.iterdir()), [])

    def test_si_falla_no_deja_nada(self):
        with patch('datos.respaldo.programa', side_effect=lambda nombre, conexion, *a, **o: subprocess.Popen(
                [sys.executable, '-c', 'print("algo"); raise SystemExit(1)'], stderr=subprocess.DEVNULL, **o)), \
                self.assertRaisesRegex(respaldo.ErrorRespaldo, 'No se guardó'):
            self.crear()
        self.assertEqual(list(self.carpeta.iterdir()), [])
        parametros = dict(connection.get_connection_params(), port='1', password='Secreta-inventada')
        with self.assertRaises(respaldo.ErrorRespaldo) as error:
            respaldo.crear(parametros, self.carpeta)
        self.assertNotIn('Secreta-inventada', str(error.exception))
        self.assertEqual(list(self.carpeta.iterdir()), [])
        with self.assertRaisesRegex(respaldo.ErrorRespaldo, 'git'):
            respaldo.crear(connection.get_connection_params(), RAIZ)
        with self.assertRaisesRegex(respaldo.ErrorRespaldo, 'no existe'):
            respaldo.crear(connection.get_connection_params(), self.carpeta / 'nada')

    def test_nunca_pisa(self):
        ahora = respaldo.timezone.now()
        with patch('datos.respaldo.timezone.localtime', return_value=ahora):
            ruta, _ = self.crear()
            antes = ruta.read_bytes()
            with self.assertRaises(respaldo.ErrorRespaldo):
                self.crear()
        self.assertEqual(ruta.read_bytes(), antes)
        self.assertEqual(list(self.carpeta.iterdir()), [ruta])

    def test_numeros_internos_de_una_base_mas_nueva(self):
        """Render corre una versión más nueva que los programas de respaldo: lo que agrega no puede frenar la recuperación."""
        numero = b'ALTER TABLE ONLY public.venta ALTER COLUMN "mi columna" SET (pg_attver=84113424);\n'
        dejar = [b'ALTER TABLE ONLY public.venta ALTER COLUMN id SET (n_distinct=5);\n', b'COPY public.venta (id, nota) FROM stdin;\n', numero,
                 b'7\tCOPY x FROM stdin;\n', b'\\.\n', b'CREATE INDEX a ON public.venta USING btree (id);\n']
        self.assertEqual(list(respaldo.sin_numeros_internos([numero, *dejar, numero])), dejar)

    def test_sin_la_orden_final_no_se_guarda(self):
        """Como si el programa muriera: la base recibe renglones completos y de golpe no llega nada más."""
        with respaldo.postgres_descartable() as destino:
            original = respaldo.programa

            def sin_final(*argumentos, **opciones):
                base = original(*argumentos, **opciones)
                escribir = base.stdin.write
                base.stdin = Mock(write=lambda b: None if b == b'COMMIT;\n' else escribir(b), close=base.stdin.close)
                return base
            ruta, _ = self.crear()
            with patch('datos.respaldo.programa', sin_final):
                self.assertTrue(respaldo.restaurar(ruta, destino)[1])  # El control nota que falta todo.
            with psycopg.connect(**destino) as c:
                self.assertEqual(respaldo.objetos(c), set())

    def test_si_se_corta_a_la_mitad_no_queda_nada(self):
        ruta, _ = self.crear()
        original = respaldo.partes
        with open(ruta, 'rb') as archivo:
            comprobado = respaldo.revisar(archivo, respaldo.cifrador())

        def cortadas(*argumentos):
            datos = [p for p in original(*argumentos) if p[0] == respaldo.DATOS]
            entero = b''.join(p[1] for p in datos)
            yield respaldo.DATOS, entero[:len(entero) * 9 // 10]
            raise respaldo.ErrorRespaldo('Se cortó la lectura.')

        with respaldo.postgres_descartable() as destino:
            with patch('datos.respaldo.revisar', return_value=comprobado), patch('datos.respaldo.partes', cortadas), \
                    self.assertRaisesRegex(respaldo.ErrorRespaldo, 'Se cortó'):
                respaldo.restaurar(ruta, destino)
            with psycopg.connect(**destino) as c:
                self.assertEqual(respaldo.objetos(c), set())
            self.assertEqual(respaldo.restaurar(ruta, destino)[1], [])

    def test_la_contrasena_no_va_en_los_argumentos(self):
        with patch('datos.respaldo.subprocess.Popen') as abrir:
            respaldo.programa('pg_dump', dict(dbname='x', password='Secreta-inventada'), '--format=custom')
        self.assertNotIn('Secreta-inventada', ' '.join(abrir.call_args.args[0]))
        self.assertEqual(abrir.call_args.kwargs['env']['PGPASSWORD'], 'Secreta-inventada')
        self.assertFalse([k for k in abrir.call_args.kwargs['env'] if k.startswith('FINAUTO_')])

        with patch('datos.respaldo.subprocess.Popen') as abrir, self.assertRaises(respaldo.ErrorRespaldo) as error:
            respaldo.programa('pg_dump', dict(dbname='x', sslpassword='Secreta-inventada'))
        abrir.assert_not_called()
        self.assertNotIn('Secreta-inventada', str(error.exception))

    def test_datos_que_entran_durante_la_copia(self):
        original = respaldo.programa

        def con_datos_nuevos(*argumentos, **opciones):
            # Ya se hizo el inventario y la copia todavía no empezó.
            with psycopg.connect(**respaldo.datos_conexion(connection.get_connection_params())) as c:
                c.execute("INSERT INTO datos_cliente (codigo, nombre, activo) VALUES ('tardio', 'Tardío', true)")
            return original(*argumentos, **opciones)

        with patch('datos.respaldo.programa', con_datos_nuevos):
            ruta, inventario = self.crear()
        self.assertTrue(m.Cliente.objects.filter(codigo='tardio').exists())
        self.assertEqual(inventario['tablas']['public.datos_cliente'][0], 1)
        self.assertEqual(respaldo.probar(ruta)[1], [])


class SaludPrueba(SimpleTestCase):
    databases = ['default']

    def test_responde_sin_dominio_ni_ingreso(self):
        respuesta = self.client.get('/salud/', headers={'host': '10.0.0.1:10000'})
        self.assertEqual((respuesta.status_code, respuesta.content), (200, b'ok'))
        self.assertFalse(respuesta.cookies)

    def test_sin_base_da_503(self):
        with patch('datos.seguridad.connection.cursor', side_effect=OperationalError('host=privado')):
            respuesta = self.client.get('/salud/')
        self.assertEqual((respuesta.status_code, respuesta.content), (503, b'sin base'))


class ArranquePrueba(TransactionTestCase):
    """Levanta Gunicorn de verdad, con el desarrollo apagado."""

    def entorno(self, **cambios):
        p = respaldo.datos_conexion(connection.get_connection_params())
        base = {k: v for k, v in os.environ.items() if not k.startswith(('FINAUTO_', 'DJANGO'))}
        url = f"postgresql://{p['user']}@/{p['dbname']}?" + urlencode({'host': p['host'], 'port': p['port']})
        base.update(FINAUTO_SECRET_KEY='clave-inventada-' + 'x' * 50, FINAUTO_ALLOWED_HOSTS='plataforma.example.test',
                    FINAUTO_CSRF_TRUSTED_ORIGINS='https://plataforma.example.test', FINAUTO_DB_URL=url,
                    FINAUTO_DETRAS_DE_PROXY='1', FINAUTO_PROXIES_CONFIABLES='127.0.0.1/32')
        base.update(cambios)
        return base

    def manage(self, *argumentos, **cambios):
        return subprocess.run([sys.executable, 'manage.py', *argumentos], cwd=RAIZ, env=self.entorno(**cambios),
                              capture_output=True, text=True)

    def test_sin_base_configurada_no_arranca(self):
        with tempfile.TemporaryDirectory() as casa:
            resultado = self.manage('check', FINAUTO_DB_URL='', HOME=casa)
            self.assertNotEqual(resultado.returncode, 0)
            self.assertIn('FINAUTO_DB_URL', resultado.stderr)
            self.assertEqual(os.listdir(casa), [])

    def test_direccion_que_pone_render(self):
        ver = 'from django.conf import settings as s; print(s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS)'
        salida = self.manage('shell', '-v0', '-c', ver, RENDER_EXTERNAL_HOSTNAME='ejemplo.onrender.com').stdout
        self.assertIn("['plataforma.example.test', 'ejemplo.onrender.com'] ['https://plataforma.example.test', 'https://ejemplo.onrender.com']", salida)
        # En la Mac no se suma nada, aunque la variable exista.
        self.assertNotIn('onrender', self.manage('shell', '-v0', '-c', ver, FINAUTO_DEBUG='1', RENDER_EXTERNAL_HOSTNAME='ejemplo.onrender.com').stdout)

    def test_la_receta_del_servidor_no_trae_claves(self):
        """render.yaml es público: lo secreto va marcado para cargarse aparte, la base queda cerrada y nada se publica solo."""
        receta = (RAIZ / 'render.yaml').read_text()
        # {servicio: {variable: de dónde sale}}
        partes = re.split(r'^  - (?:type: \w+\n    )?name: ([\w-]+).*$', receta, flags=re.M)
        tiene = {n: dict(re.findall(r'- key: (?:FINAUTO_)?(\w+)[^\n]*\n\s+([^\n#]+?)\s*(?:#.*)?$', t, re.M)) for n, t in zip(partes[1::2], partes[2::2])}
        cargar, web = 'sync: false', {'DB_URL', 'SECRET_KEY', 'CLAVES_CIFRADO'}
        self.assertEqual(tiene['finauto-plataforma'], dict.fromkeys(web, cargar))  # Ni respaldos ni mail.
        self.assertEqual(tiene['finauto-tanda'], dict.fromkeys(web | {'RESPALDO_URL', 'RESPALDO_USUARIO', 'RESPALDO_SECRETO', 'CLAVE_RESPALDO', 'MAIL_SERVIDOR',
                                                                      'MAIL_PUERTO', 'MAIL_USUARIO', 'MAIL_CLAVE', 'MAIL_DE', 'AVISOS_PARA', 'SERVICIOS', 'URL_LATIDO'}, cargar))
        self.assertEqual(tiene['finauto-instalar'], {'SECRET_KEY': 'generateValue: true', 'DB_URL': 'fromDatabase:', 'DB_CLAVE_APP': cargar})
        self.assertEqual(set(tiene['finauto-comun']), {'PYTHON_VERSION', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS', 'DETRAS_DE_PROXY', 'PROXIES_CONFIABLES', 'NOTICIAS'})
        self.assertIn('ipAllowList: []', receta)
        self.assertEqual(receta.count("autoDeployTrigger: 'off'"), receta.count('  - type: '))
        self.assertEqual(receta.count('connectionString'), 1)  # El usuario dueño lo conoce uno solo.

    def test_claves_repetidas_no_arrancan(self):
        for repetida in (dict(FINAUTO_CLAVE_RESPALDO=CLAVE, FINAUTO_CLAVES_CIFRADO=Fernet.generate_key().decode() + ',' + CLAVE),
                         dict(FINAUTO_SECRET_KEY=CLAVE, FINAUTO_CLAVE_RESPALDO=CLAVE)):
            resultado = self.manage('check', **repetida)
            self.assertNotEqual(resultado.returncode, 0)
            self.assertIn('todas distintas', resultado.stderr)
            self.assertNotIn(CLAVE, resultado.stderr)

    def test_servidor_completo(self):
        junta = self.manage('collectstatic', '--noinput', '--clear')
        self.assertEqual(junta.returncode, 0, junta.stderr)
        with tempfile.TemporaryDirectory() as carpeta:
            registro = Path(carpeta) / 'registro.txt'
            with registro.open('w') as salida:
                servidor = subprocess.Popen([sys.executable, '-m', 'gunicorn', 'finauto.wsgi'], cwd=RAIZ,
                    env=self.entorno(PORT='0', FINAUTO_PROCESOS='1'), stdout=salida, stderr=subprocess.STDOUT)
            try:
                puerto = None
                for _ in range(100):
                    if hallado := re.search(r'Listening at: http://[\d.]+:(\d+)', registro.read_text()):
                        puerto = int(hallado[1])
                        break
                    time.sleep(0.1)
                self.assertTrue(puerto, registro.read_text())
                self.comprobar(puerto)
                # Rompemos una tabla: la página avisa sin detalles y el motivo queda en el registro.
                with connection.cursor() as c:
                    c.execute('ALTER TABLE django_session RENAME TO sesion_rota')
                try:
                    estado, cuerpo, _ = self.pedir(puerto, '/estado/?buscar=proveedor-inventado', {'Cookie': 'sessionid=' + 'a' * 32})
                finally:
                    with connection.cursor() as c:
                        c.execute('ALTER TABLE sesion_rota RENAME TO django_session')
                self.assertEqual(estado, 500)
                self.assertIn('Algo falló de nuestro lado', cuerpo.decode())
                self.assertNotIn('django_session', cuerpo.decode())
            finally:
                servidor.terminate()
                servidor.wait(15)
            texto = registro.read_text()
            # Queda qué error fue y en qué línea, sin el texto de Postgres: ahí van los valores de la fila.
            self.assertIn('psycopg.errors.UndefinedTable (42P01)', texto)
            self.assertNotIn('django_session', texto)
            self.assertNotIn('clave-inventada', texto)
            self.assertNotIn('proveedor-inventado', '\n'.join(l for l in texto.splitlines() if ' GET ' in l))

    def comprobar(self, puerto):
        self.assertEqual(self.pedir(puerto, '/salud/', dominio='10.0.0.1')[:2], (200, b'ok'))
        self.assertEqual(self.pedir(puerto, '/cuentas/entrar/', dominio='ajeno.example.test')[0], 400)
        self.assertEqual(self.pedir(puerto, '/cuentas/entrar/', seguro=False)[0], 301)
        estado, pagina, _ = self.pedir(puerto, '/cuentas/entrar/')
        self.assertEqual(estado, 200)
        rutas = re.findall(r'(?:href|src)="(/static/[^"]+)"', pagina.decode())
        self.assertEqual(len(rutas), 3)
        estilo = next(r for r in rutas if r.endswith('.css'))
        self.assertRegex(estilo, r'estilo\.[0-9a-f]{12}\.css$')
        for ruta in rutas:
            estado, _, encabezados = self.pedir(puerto, ruta)
            self.assertEqual(estado, 200)
            self.assertIn('immutable', encabezados['Cache-Control'])
        letras = re.findall(r'url\("?(letras/[^")]+)', self.pedir(puerto, estilo)[1].decode())
        self.assertEqual(len(letras), 4)
        for letra in letras:
            self.assertEqual(self.pedir(puerto, '/static/datos/' + letra)[0], 200)
        estado, pagina, _ = self.pedir(puerto, '/no-existe/')
        self.assertEqual(estado, 404)
        self.assertIn('No encontramos esa página', pagina.decode())

    def pedir(self, puerto, ruta, extra=None, dominio='plataforma.example.test', seguro=True):
        pedido = urllib.request.Request(f'http://127.0.0.1:{puerto}{ruta}', headers={
            'Host': dominio, **({'X-Forwarded-Proto': 'https'} if seguro else {}), **(extra or {})})

        class SinSeguir(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None

        try:
            with urllib.request.build_opener(SinSeguir).open(pedido, timeout=10) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as r:
            return r.code, r.read(), r.headers
