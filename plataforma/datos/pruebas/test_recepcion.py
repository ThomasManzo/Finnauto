"""La puerta para mandar archivos, con llaves y datos inventados."""
import importlib.util
import io
import json
import os
import time
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, LiveServerTestCase, TransactionTestCase
from django.utils import timezone

from datos import cruce, models as m, recepcion
from datos.avisos import cierre, en_pausa, problemas_de_envios
from datos.recepcion import huella

EJEMPLOS = Path(__file__).parent / 'ejemplos'
spec = importlib.util.spec_from_file_location('enviar', Path(__file__).resolve().parents[3] / 'herramientas/enviar.py')
enviar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(enviar)


def paquete(archivos):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w', zipfile.ZIP_DEFLATED) as z:
        for nombre, datos in archivos.items():
            z.writestr(nombre, datos)
    return b.getvalue()


def ejemplos():
    return {r.name: r.read_bytes() for r in EJEMPLOS.iterdir() if r.suffix in ('.csv', '.json')}


class RecepcionPrueba(TransactionTestCase):  # Los rechazos se anotan aparte: así se borran entre pruebas.
    def setUp(self):
        self.a = m.Cliente.objects.create(codigo='a', nombre='Comercio A')
        self.b = m.Cliente.objects.create(codigo='b', nombre='Comercio B')
        self.llave = m.LlaveEnvio.objects.create(cliente=self.a, nombre='notebook', huella=huella('llave-inventada'), tipos=['csv', 'tango'])

    def mandar(self, contenido=b'x', codigo='a', tipo='csv', llave='llave-inventada'):
        return self.client.post(f'/recibir/{codigo}/{tipo}/', contenido, content_type='application/zip', headers={'Authorization': f'Bearer {llave}'})

    def test_importa_con_los_comandos_de_siempre(self):
        r = self.mandar(paquete(ejemplos()))
        self.assertEqual((r.status_code, r.json()['bien']), (200, True), r.content)
        self.assertTrue(m.Venta.objects.filter(cliente=self.a).exists())
        self.assertFalse(m.Venta.objects.filter(cliente=self.b).exists())
        self.llave.refresh_from_db()
        self.assertEqual(list(self.llave.contactos), ['csv'])
        anotado = m.RegistroAcceso.objects.get(accion='envio_recibido')
        self.assertEqual((anotado.nombre_usuario, anotado.cliente_id, anotado.origen), ('equipo: notebook', self.a.pk, 'web'))

    def test_un_archivo_malo_avisa_y_no_pisa_lo_bueno(self):
        self.mandar(paquete(ejemplos()))
        ventas = m.Venta.objects.count()
        r = self.mandar(paquete({**ejemplos(), 'ml_ventas.csv': b'cualquier,cosa\n1,2\n'}))
        self.assertEqual((r.status_code, r.json()['bien']), (422, False))
        self.assertEqual(m.Venta.objects.count(), ventas)

    def test_la_llave_vale_para_un_cliente_y_sus_tipos(self):
        for caso in (dict(codigo='b'), dict(tipo='bancos'), dict(tipo='otro'), dict(codigo='nadie'), dict(llave='otra'), dict(llave='')):
            r = self.mandar(**caso)
            self.assertEqual((r.status_code, r.json()), (401, {'bien': False, 'mensaje': 'Llave no válida para este envío.'}), caso)
        self.llave.activa = False
        self.llave.save()
        self.assertEqual(self.mandar().status_code, 401)
        self.llave.activa = True
        self.llave.save()
        self.a.activo = False
        self.a.save()
        self.assertEqual(self.mandar().status_code, 401)
        self.assertEqual(self.client.get('/recibir/a/csv/').status_code, 405)
        self.assertNotIn('llave-inventada', repr(m.RegistroAcceso.objects.values()) + repr(m.LlaveEnvio.objects.values()))

    def test_muchos_rechazos_frenan(self):
        with patch.object(recepcion, 'RECHAZOS', 3):
            self.assertEqual([self.mandar(llave='otra').status_code for _ in range(4)], [401, 401, 401, 429])
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='envio_rechazado').count(), 3)

    def test_paquetes_que_no_se_abren(self):
        for malo in (b'', b'no es un zip', paquete({}), paquete({'../afuera.csv': 'x'}), paquete({'/raiz.csv': 'x'}), paquete({'a/b/c/d.csv': 'x'}),
                     paquete({'programa.py': 'x'}), paquete({'.oculto.csv': 'x'}), paquete({'c:\\x.csv': 'x'}), paquete(ejemplos())[:-30]):
            self.assertEqual(self.mandar(malo).status_code, 400, malo[:40])
        with patch.object(recepcion, 'MAXIMO_ABIERTO', 1000):
            self.assertEqual(self.mandar(paquete({'ml_ventas.csv': b'0' * 5000})).status_code, 413)
        with patch.object(recepcion, 'MAXIMO', 100):
            self.assertEqual(self.mandar(b'0' * 101).status_code, 413)
        self.assertFalse(m.Corrida.objects.exists())

    def test_sin_archivos_utiles_o_con_error_inesperado(self):
        r = self.mandar(paquete({'nada.xlsx': 'x'}), tipo='tango')
        self.assertEqual(r.status_code, 422)
        self.assertIn('No hay listas de Tango', r.json()['lineas'][0])
        m.LlaveEnvio.objects.update(tipos=['csv', 'planilla'])
        r = self.mandar(paquete({'Otro - Cash Flow.xlsx': 'x'}), tipo='planilla')
        self.assertEqual(r.status_code, 422)
        self.assertNotIn('Comercio', r.content.decode())          # El nombre del cliente no se le cuenta a quien manda.
        with patch.object(recepcion, 'call_command', side_effect=ValueError('dato privado')), self.assertLogs('datos.recepcion') as anotado:
            r = self.mandar(paquete(ejemplos()))
        self.assertEqual(r.status_code, 500)
        self.assertNotIn('dato privado', r.content.decode() + repr(anotado.output))

    def test_habilitar_cambiar_y_apagar(self):
        def comando(*a):
            salida = io.StringIO()
            call_command('llave_envio', *a, stdout=salida)
            return salida.getvalue()
        comando('habilitar', '--cliente', 'b', '--nombre', 'mac', '--huella', huella('uno'), '--tipos', 'csv')
        self.assertIn('todavía no se comunicó', comando('ver', '--cliente', 'b'))
        comando('habilitar', '--cliente', 'b', '--nombre', 'mac', '--huella', huella('dos'), '--tipos', 'csv', 'cargas')
        self.assertEqual(list(m.LlaveEnvio.objects.filter(cliente=self.b).values_list('huella', 'tipos')), [(huella('dos'), ['cargas', 'csv'])])
        for mala in ('dos', huella('llave-inventada')):
            with self.assertRaises(CommandError):
                comando('habilitar', '--cliente', 'b', '--nombre', 'otra', '--huella', mala, '--tipos', 'csv')
        comando('apagar', '--cliente', 'b', '--nombre', 'mac')
        self.assertIn('APAGADA', comando('ver', '--cliente', 'b'))
        self.assertEqual(self.mandar(codigo='b', llave='dos').status_code, 401)


    def test_desde_la_pantalla(self):
        url, datos = '/c/b/conexiones/computadoras/', dict(accion='habilitar', nombre=' Notebook  de prueba ', huella=huella('tres').upper(), tipos=['csv'])
        quien = get_user_model().objects.create_user(username='dueño')
        m.Membresia.objects.create(cliente=self.b, usuario=quien, rol='dueno')
        self.client.force_login(quien)
        self.assertEqual((self.client.get(url).status_code, self.client.post(url, datos).status_code), (404, 404))
        self.assertNotContains(self.client.get('/c/b/conexiones/'), 'computadoras')
        permisos = {p.codename: p for p in Permission.objects.filter(codename__in=['ver_todos_los_clientes', 'administrar_todos_los_clientes'])}
        equipo = get_user_model().objects.create_user(username='equipo')
        equipo.user_permissions.add(permisos['ver_todos_los_clientes'])
        self.client.force_login(equipo)
        self.assertEqual(self.client.post(url, datos).status_code, 404)
        equipo.user_permissions.add(permisos['administrar_todos_los_clientes'])
        self.assertContains(self.client.get('/c/b/conexiones/'), url)
        for mal in (dict(huella='x'), dict(nombre=' '), dict(tipos=[]), dict(tipos=['otro']), dict(huella=huella('llave-inventada'))):
            self.assertEqual(self.client.post(url, dict(datos, **mal)).status_code, 400)
        self.assertRedirects(self.client.post(url, datos), url)
        self.assertEqual(self.client.post(url, dict(datos, huella=huella('cuatro'))).status_code, 400)  # No pisa una que anda.
        self.assertEqual(self.mandar(codigo='b', llave='tres', contenido=paquete(ejemplos())).status_code, 200)
        self.assertContains(self.client.get(url), 'punto verde')
        hecho = m.RegistroAcceso.objects.get(accion='llave_habilitada')
        self.assertEqual((hecho.usuario, hecho.cliente, hecho.detalle['nombre']), (equipo, self.b, 'Notebook de prueba'))
        self.assertRedirects(self.client.post('/c/a/conexiones/computadoras/', dict(accion='apagar', nombre='notebook')), '/c/a/conexiones/computadoras/')
        self.assertEqual((self.mandar().status_code, self.mandar(codigo='b', llave='tres', tipo='tango').status_code), (401, 401))
        self.assertEqual(self.client.post(url, dict(accion='apagar', nombre='notebook')).status_code, 400)

    def test_avisa_si_la_computadora_se_calla_o_manda_mal(self):
        ahora = timezone.now()
        clave = self.a.pk, f'envio:{self.llave.pk}:csv'
        self.assertEqual(problemas_de_envios(ahora), {})
        self.assertIn('no se comunicó nunca', problemas_de_envios(ahora + timedelta(hours=27))[clave])
        self.mandar(paquete({'nada.csv': 'x'}), tipo='tango')     # Manda, pero mal: el otro tipo sigue su camino.
        self.assertEqual({k[1].split(':')[2] for k in problemas_de_envios(ahora + timedelta(hours=27))}, {'csv', 'tango'})
        m.LlaveEnvio.objects.update(tipos=['csv'], con_problemas=[], contactos={})
        self.mandar(paquete({**ejemplos(), 'ml_ventas.csv': b'roto'}))
        self.assertIn('notebook», csv: lo último que mandó no entró bien', problemas_de_envios(ahora)[clave])
        self.mandar(paquete(ejemplos()))
        self.assertEqual(problemas_de_envios(ahora), {})
        vieja = m.Corrida.objects.count()
        m.LlaveEnvio.objects.update(contactos={'csv': (ahora - timedelta(days=2)).isoformat()})
        self.assertIn('no se comunica desde', problemas_de_envios(ahora)[clave])
        r = self.client.post('/recibir/a/csv/', b'', content_type='application/zip', headers={'Authorization': 'Bearer llave-inventada', 'X-Finauto-Sin-Cambios': '1'})
        self.assertEqual((r.status_code, problemas_de_envios(ahora), m.Corrida.objects.count()), (200, {}, vieja))

    def test_un_paquete_roto_todos_los_dias_se_avisa(self):
        for malo, codigo in ((b'no es un zip', 400), (paquete({'../x.csv': 'x'}), 400)):
            m.LlaveEnvio.objects.update(con_problemas=[])
            self.assertEqual(self.mandar(malo).status_code, codigo)
            self.assertEqual(len(problemas_de_envios(timezone.now())), 1)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='envio_recibido', detalle__bien=False).count(), 2)

    def test_un_excel_que_revienta_al_abrirlo(self):
        bomba = paquete({'xl/sharedStrings.xml': b'0' * 50_000})
        with patch.object(recepcion, 'MAXIMO_EXCEL', 40_000), patch.object(recepcion, 'call_command') as comando:
            self.assertEqual(self.mandar(paquete({'A cobranzas 2026-01-31.xlsx': bomba}), tipo='tango').status_code, 413)
            comando.assert_not_called()
        with patch.object(recepcion, 'PARTES_EXCEL', 2):
            self.assertEqual(self.mandar(paquete({'A cobranzas 2026-01-31.xlsx': paquete({str(n): '' for n in range(3)})}), tipo='tango').status_code, 413)

    def test_un_excel_con_otro_nombre_tambien_se_controla(self):
        m.LlaveEnvio.objects.update(tipos=['cargas'])
        with patch.object(recepcion, 'MAXIMO_EXCEL', 40_000), patch.object(recepcion, 'call_command') as comando:
            self.assertEqual(self.mandar(paquete({'HG_Datos.csv': paquete({'xl/sharedStrings.xml': b'0' * 50_000})}), tipo='cargas').status_code, 413)
            comando.assert_not_called()

    def test_con_las_cargas_pueden_venir_los_bloques_viejos_de_ventas(self):
        m.LlaveEnvio.objects.update(tipos=['cargas'])
        with patch.object(recepcion, 'call_command') as comando:
            self.mandar(paquete({'HG_Datos.xlsx': b'x', 'rangos.json': b'["Hoja!A1:X2"]'}), tipo='cargas')
            self.assertEqual(comando.call_args.kwargs['rangos_mostrador'], ['Hoja!A1:X2'])
            self.assertTrue(comando.call_args.args[-1].endswith('HG_Datos.xlsx'))
            comando.reset_mock()
            for malo in (b'{}', b'[1]', b'[', b'"Hoja!A1:X2"'):
                self.assertEqual(self.mandar(paquete({'HG_Datos.xlsx': b'x', 'rangos.json': malo}), tipo='cargas').status_code, 400, malo)
            self.assertEqual(self.mandar(paquete({'rangos.json': b'[]'}), tipo='cargas').status_code, 400)
            comando.assert_not_called()

    def test_apagarla_mientras_importa_corta_los_archivos_que_siguen(self):
        vistos = []
        def comando(*a, stdout, **k):
            for n in range(3):
                vistos.append(n)
                if n == 1:
                    m.LlaveEnvio.objects.update(activa=False)
                stdout.write(f'{n} [ok]')
        with patch.object(recepcion, 'call_command', comando):
            self.assertEqual(self.mandar(paquete(ejemplos())).status_code, 401)
        self.assertEqual(vistos, [0, 1])

    def test_tope_de_lo_que_se_guarda_por_dia(self):
        uno = paquete(ejemplos())
        with patch.object(recepcion, 'MAXIMO_POR_DIA', len(uno) * 2):
            self.assertEqual([self.mandar(uno).status_code for _ in range(3)], [200, 200, 429])
            self.assertEqual(len(problemas_de_envios(timezone.now())), 1)
            self.assertEqual(recepcion.recibido_hoy(self.a.pk), len(uno) * 2)  # Lo rechazado no suma.
            self.assertEqual(recepcion.recibido_hoy(self.b.pk), 0)

    def test_apagarla_corta_lo_que_estaba_llegando(self):
        contenido, abrir = paquete(ejemplos()), recepcion.abrir_paquete
        for cambio in (dict(activa=False), dict(tipos=['tango']), dict(huella=huella('otra'))):
            antes = m.LlaveEnvio.objects.values(*cambio).get()
            def mientras(*a):
                m.LlaveEnvio.objects.update(**cambio)
                return abrir(*a)
            with patch.object(recepcion, 'abrir_paquete', mientras):
                self.assertEqual(self.mandar(contenido).status_code, 401, cambio)
            self.assertFalse(m.Corrida.objects.exists())
            m.LlaveEnvio.objects.update(**antes)

    def test_dos_envios_a_la_vez(self):
        """El segundo no entra hasta que el primero dejó anotado cómo le fue."""
        contenido, vistos = paquete(ejemplos()), []
        anotar = recepcion.anotar_contacto
        def espiar(*a):
            anotar(*a)
            otro = Thread(target=lambda: vistos.append(Client().post('/recibir/a/csv/', contenido, content_type='application/zip', headers={'Authorization': 'Bearer llave-inventada'}).status_code) or connection.close())
            otro.start()
            otro.join()
        with patch.object(recepcion, 'anotar_contacto', espiar):
            self.assertEqual(self.mandar(contenido).status_code, 200)
        self.assertEqual(vistos, [409])

    def test_una_tanda_demorada_no_pisa_el_aviso_del_cruce(self):
        """Mientras hace la cuenta entra otra lista, que también quiere hacer la suya: espera, y queda la nueva."""
        lista, hilos = [1], []
        def cuenta(cliente, hoy):
            esta = lista[0]
            if esta == 1:
                lista[0] = 2
                otro = Thread(target=lambda: cruce.preparar(cliente) or connection.close())
                otro.start()
                hilos.append(otro)
                time.sleep(1)
            return dict(cantidad=esta, importe=Decimal(esta), mes=date(2026, 1, 1))
        with patch.object(cruce, 'tiene_cruce', return_value=True), patch.object(cruce, 'ultima_lista', side_effect=lambda c: lista[0]), patch.object(cruce, 'sin_cargar', side_effect=cuenta):
            cruce.preparar(self.a)
            hilos[0].join()
            self.assertEqual(cruce.aviso_guardado(self.a)['cantidad'], 2)

    def test_el_mail_dice_como_termino(self):
        aviso = m.Aviso(cliente=self.a, clave=f'envio:{self.llave.pk}:csv', texto='Computadora «notebook», csv: no se comunica desde ayer.', desde=timezone.now())
        self.assertEqual(cierre(aviso), 'Computadora «notebook», csv: volvió a mandar bien.')
        for cambio in (dict(tipos=['tango']), dict(activa=False)):
            m.LlaveEnvio.objects.update(**cambio)
            self.assertEqual((en_pausa(aviso), cierre(aviso)), (True, 'Computadora «notebook», csv: esa computadora ya no lo manda.'))
        self.assertEqual(problemas_de_envios(timezone.now() + timedelta(days=9)), {})


class EnviarPrueba(LiveServerTestCase):
    """El programa de la computadora contra la plataforma de verdad, con un llavero de mentira."""
    def setUp(self):
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.datos = Path(carpeta.name) / 'Datos'
        self.datos.mkdir()
        for nombre, contenido in ejemplos().items():
            (self.datos / nombre).write_bytes(contenido)
        self.config = Path(carpeta.name) / 'envio.json'
        self.escribir(self.live_server_url)
        self.llavero = {}
        falso = type('Llavero', (), {'get_password': staticmethod(lambda s, u: self.llavero.get((s, u))),
                                     'set_password': staticmethod(lambda s, u, v: self.llavero.__setitem__((s, u), v))})
        parche = patch.dict('sys.modules', keyring=falso)
        parche.start()
        self.addCleanup(parche.stop)
        m.Cliente.objects.create(codigo='a', nombre='Comercio A')

    def escribir(self, direccion):
        self.config.write_text(json.dumps({'direccion': direccion, 'cliente': 'a', 'paquetes': [
            {'tipo': 'csv', 'carpeta': str(self.datos), 'archivos': ['*.csv', '*.json']}]}))

    def correr(self, *args):
        with patch('sys.stdout', new=io.StringIO()) as salida:
            codigo = enviar.main(['--config', str(self.config), *args])
        return codigo, salida.getvalue()

    def test_de_punta_a_punta(self):
        self.assertIn('Falta la llave', self.correr()[1])
        _, texto = self.correr('--crear-llave')
        llave = next(iter(self.llavero.values()))
        self.assertNotIn(llave, texto)
        self.assertEqual(self.correr()[0], 1)  # Todavía no está habilitada.
        call_command('llave_envio', 'habilitar', '--cliente', 'a', '--nombre', 'mac', '--huella', texto.split()[-1], '--tipos', 'csv', stdout=io.StringIO())
        codigo, texto = self.correr()
        self.assertEqual(codigo, 0, texto)
        self.assertIn('csv: recibido', texto)
        self.assertTrue(m.Venta.objects.exists())
        self.assertIn('sin cambios', self.correr()[1])
        (self.datos / 'ml_ventas.csv').write_text('roto')
        self.assertIn('CON PROBLEMAS', self.correr()[1])
        self.assertIn('CON PROBLEMAS', self.correr()[1])  # Lo que falló se vuelve a intentar.

    def test_volver_al_archivo_de_antes_despues_de_una_falla(self):
        _, texto = self.correr('--crear-llave')
        call_command('llave_envio', 'habilitar', '--cliente', 'a', '--nombre', 'mac', '--huella', texto.split()[-1], '--tipos', 'csv', stdout=io.StringIO())
        bueno = (self.datos / 'ml_ventas.csv').read_bytes()
        self.assertIn('csv: recibido', self.correr()[1])
        (self.datos / 'ml_ventas.csv').write_text('roto')
        self.assertIn('CON PROBLEMAS', self.correr()[1])
        (self.datos / 'ml_ventas.csv').write_bytes(bueno)
        self.assertIn('csv: recibido', self.correr()[1])         # No alcanza con que sea igual al último bueno: del otro lado quedó lo del medio.
        self.assertEqual(problemas_de_envios(timezone.now()), {})

    def test_la_memoria_no_pisa_otro_archivo(self):
        ajeno = self.config.with_name('importante.txt')
        ajeno.write_text('no tocar')
        memoria = self.config.with_suffix('.enviado')
        memoria.symlink_to(ajeno)
        enviar.guardar(memoria, {'csv': 'x'})
        self.assertEqual((ajeno.read_text(), memoria.is_symlink(), json.loads(memoria.read_text())), ('no tocar', False, {'csv': 'x'}))
        self.assertEqual(sorted(r.name for r in self.config.parent.iterdir()), ['Datos', 'envio.enviado', 'envio.json', 'importante.txt'])

    def test_un_acceso_directo_no_manda_lo_de_afuera(self):
        ajeno = self.config.with_name('otro-cliente.csv')
        ajeno.write_text('ajeno')
        (self.datos / 'dolar2.csv').symlink_to(ajeno)
        afuera = self.config.with_name('Otra')
        afuera.mkdir()
        (afuera / 'x.csv').write_text('ajeno')
        (self.datos / 'Sub').symlink_to(afuera)
        nombres = {r.name for r in enviar.elegir(self.datos, [('*.csv', 0), ('*/*.csv', 0)])}
        self.assertFalse(nombres & {'dolar2.csv', 'x.csv'})
        self.assertIn('ml_ventas.csv', nombres)

    def test_de_a_uno(self):
        self.correr('--crear-llave')
        with enviar.turno(self.config) as libre:
            self.assertTrue(libre)
            self.assertIn('Ya se está mandando', self.correr()[1])
        self.assertNotIn('Ya se está mandando', self.correr()[1])

    def test_la_llave_no_va_a_otra_direccion(self):
        self.correr('--crear-llave')
        self.escribir('https://otra.ejemplo.com')
        with patch.object(enviar, 'mandar') as mandar:
            self.assertIn('Falta la llave', self.correr()[1])
            mandar.assert_not_called()

    def test_sin_plataforma_o_sin_candado(self):
        self.correr('--crear-llave')
        self.llavero['finauto:a:envio', '127.0.0.1:9'] = 'x'
        self.escribir('http://127.0.0.1:9')
        self.assertIn('no se pudo llegar', self.correr()[1])
        self.escribir('http://ejemplo.com')
        self.assertIn('https://', self.correr()[1])

    def test_va_la_ultima_foto_de_cada_archivo(self):
        for ruta in ('Uno/A cobranzas 2026-01-30.xlsx', 'Uno/A cobranzas 2026-01-31.xlsx', 'Uno/AA cobranzas 2026-01-02.xlsx',
                     'Uno/~$A cobranzas 2026-02-01.xlsx', 'Uno/A cobranzas 2026-02-30.xlsx', 'X - Cash Flow 2026-01-31 2560.xlsx', 'X - Cash Flow 2026-01-31 0900.xlsx', 'X - Cash Flow 2026-01-31 1000.xlsx'):
            destino = self.datos / ruta
            destino.parent.mkdir(exist_ok=True)
            destino.write_text('x')
        elegidos = [r.relative_to(self.datos).as_posix() for r in enviar.elegir(self.datos, [('*.xlsx', 0), ('*/*.xlsx', 0)])]
        self.assertEqual(elegidos, ['Uno/A cobranzas 2026-01-31.xlsx', 'Uno/AA cobranzas 2026-01-02.xlsx', 'X - Cash Flow 2026-01-31 1000.xlsx'])

    def test_varios_dias_de_cada_carpeta(self):
        for banco in ('uno', 'dos'):
            for dia in range(1, 6):
                ruta = self.datos / 'Bancos' / banco / f'_SALDOS_{banco}_0{dia}-01.json'
                ruta.parent.mkdir(parents=True, exist_ok=True)
                ruta.write_text('{}')
                os.utime(ruta, (dia, dia))
        varios = ('Bancos/*/_SALDOS_*.json', 2)
        with self.assertRaisesRegex(enviar.Problema, 'no hay archivos'):
            enviar.elegir(self.datos, [varios])
        (self.datos / 'para_pegar.xlsx').write_text('x')
        self.assertEqual([r.name for r in enviar.elegir(self.datos, [('*.xlsx', 0), varios])], ['_SALDOS_dos_04-01.json', '_SALDOS_dos_05-01.json', '_SALDOS_uno_04-01.json', '_SALDOS_uno_05-01.json', 'para_pegar.xlsx'])
        self.assertEqual(enviar.patron_de({'patron': 'x', 'ultimos': 15}), ('x', 15))
        for malo in ({'patron': 'x', 'ultimos': 0}, {'patron': 'x', 'ultimos': True}, {'patron': 'x', 'ultimos': 31}, {'patron': 1, 'ultimos': 1}):
            with self.assertRaises(ValueError):
                enviar.patron_de(malo)
