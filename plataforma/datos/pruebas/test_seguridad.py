import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.apps import apps
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from datos import models as m
from datos.acceso import REGLAS, SOLO_CONSOLA, es_del_equipo, para_usuario
from datos.auditoria import registrar
from datos.secretos import ErrorSecreto, guardar_secreto, leer_secreto, rotar_secretos
from datos.seguridad import FALLOS_USUARIO, ip_del_pedido

CLAVE_INGRESO = 'Clave-inventada-para-pruebas-128'


class SeguridadPrueba(TransactionTestCase):
    def setUp(self):
        self.a = m.Cliente.objects.create(codigo='ejemplo-a', nombre='Ejemplo A')
        self.b = m.Cliente.objects.create(codigo='ejemplo-b', nombre='Ejemplo B')
        self.inactivo = m.Cliente.objects.create(codigo='inactivo', nombre='Ejemplo inactivo', activo=False)
        self.dueno = self.persona('dueno-a', self.a, 'dueno')
        self.operativo = self.persona('operativo-a', self.a, 'operativo')
        self.dueno_b = self.persona('dueno-b', self.b, 'dueno')
        self.operativo_b = self.persona('operativo-b', self.b, 'operativo')
        self.finauto = self.persona('administracion')
        self.lector = self.persona('lector')
        self.superusuario = self.persona('superusuario', is_superuser=True)
        self.desactivado = self.persona('desactivado', self.a, 'dueno', is_active=False)
        for persona, nombres in [(self.finauto, ['ver_todos_los_clientes', 'administrar_todos_los_clientes']),
                                 (self.lector, ['ver_todos_los_clientes'])]:
            permisos = Permission.objects.filter(codename__in=nombres, content_type__app_label='datos')
            if persona == self.finauto:
                grupo, _ = Group.objects.get_or_create(name='Finauto')
                grupo.permissions.set(permisos)
                persona.groups.add(grupo)
            else:
                persona.user_permissions.add(*permisos)

    def persona(self, nombre, cliente=None, rol=None, **opciones):
        persona = get_user_model().objects.create_user(username=nombre, password=CLAVE_INGRESO, **opciones)
        if cliente:
            m.Membresia.objects.create(cliente=cliente, usuario=persona, rol=rol)
        return persona

    def cuenta(self, cliente, nombre='caja'):
        return m.Cuenta.objects.create(cliente=cliente, identificador=nombre, clase='caja', entidad='Ejemplo', moneda='ARS')

    def poblar(self, cliente):
        call_command('importar_csv', cliente=cliente.codigo, carpeta=Path(__file__).parent / 'ejemplos', stdout=StringIO())
        m.ParametroCliente.objects.create(cliente=cliente, nombre='comision', valor='0.05')
        m.Carga.objects.create(cliente=cliente, solapa='Productos', clave='ejemplo', datos={'sku': 'EJEMPLO'})
        m.FlexMensual.objects.create(cliente=cliente, clave='ejemplo', periodo='2026-11-01', proveedor='Ejemplo', importe=1)
        m.PublicidadMensual.objects.create(cliente=cliente, clave='ejemplo', periodo='2026-11-01', plataforma='Ejemplo', importe=1)
        m.Extracto.objects.create(cliente=cliente, nombre='a.pdf', sha256='0', contenido=b'%PDF-', banco='GALICIA', cuenta='1', desde='2026-11-01', hasta='2026-11-01', saldo=1, movimientos=[], saldos={})
        m.Compra.objects.create(cliente=cliente, nombre='Compra', proveedor='Fabrica', fecha='2026-11-01', llega='2026-12-01', total=1, productos=[], envio='00000000-0000-0000-0000-000000000001')
        m.Vencimiento.objects.create(cliente=cliente, cuenta='GALICIA', linea='DESCUBIERTO', dia='2026-12-01')
        m.CuentaContable.objects.create(cliente=cliente, nombre='Impuestos', codigo='5.1')
        m.Clasificacion.objects.create(cliente=cliente, clave='EJEMPLO', entra=False, texto='Ejemplo', cuenta='Viajes')
        m.Emisor.objects.create(cliente=cliente, cuit='20000000001', nombre='Ejemplo', condicion='monotributo', domicilio='Calle 1', inicio='2020-01-01', punto=1)
        m.Factura.objects.create(cliente=cliente, tipo=11, punto=1, fecha='2026-12-01', concepto=1, receptor_condicion=5, documento_tipo=99, con_iva=True, renglones=[], neto=1, exento=0, iva=0, total=1, envio='00000000-0000-0000-0000-000000000001')
        m.Gasto.objects.create(cliente=cliente, tipo='gasto', concepto='Ejemplo', importe=1, moneda='ARS', dia='2026-12-01', cuenta='otra', envio='00000000-0000-0000-0000-000000000001')
        m.LibroArca.objects.create(cliente=cliente, lado='ventas', nombre='ejemplo.csv', sha256='0' * 64, contenido=b'x', desde='2026-12-01', hasta='2026-12-01', datos=[])
        m.IvaMes.objects.create(cliente=cliente, mes='2026-12-01')
        m.IngresosBrutosMes.objects.create(cliente=cliente, mes='2026-12-01')
        m.Bajada.objects.create(cliente=cliente, fuente='dolar')
        m.Contacto.objects.create(cliente=cliente, clave='EJEMPLO', nombre='Ejemplo')
        m.Reclamo.objects.create(cliente=cliente, clave='EJEMPLO', dia='2026-12-01')
        m.Propuesta.objects.create(cliente=cliente, origen='Deudas', clave='0', importe=1, moneda='ARS', quien='Ejemplo', dia='2026-12-01')
        m.FotoCaja.objects.create(cliente=cliente, dia='2026-12-01', datos={})
        m.Presupuesto.objects.create(cliente=cliente, categoria='Viajes', desde='2026-12-01', importe=1)
        m.FechaImpuesto.objects.create(cliente=cliente, impuesto='IVA', dia=20)
        m.Revisado.objects.create(cliente=cliente, que='fuga', clave='0')
        m.Buzon.objects.create(cliente=cliente, codigo=f'ejemplo{cliente.pk}')
        m.Recibida.objects.create(cliente=cliente, llego='2026-12-01T12:00:00Z', nombre='ejemplo.pdf', tipo='application/pdf', sha256='0', contenido=b'%PDF-')
        m.Asistente.objects.create(cliente=cliente, creado_por=self.finauto, programa='ejemplo', sello='0', desafio='0', codigo=f'ejemplo{cliente.pk}', renueva_vence='2026-12-01T12:00:00Z')
        m.Comprobante.objects.create(cliente=cliente, quien='Ejemplo', importe=1, moneda='ARS', fecha='2026-11-01', vence='2026-11-01')
        m.Adjunto.objects.create(cliente=cliente, nombre='ejemplo.pdf', tipo='application/pdf', sha256='0', contenido=b'%PDF-')
        m.Marca.objects.create(cliente=cliente, origen='Deudas', clave='0', tipo='fecha', dia='2026-11-01', figuraba=1, quedaba=1, quien='Ejemplo', moneda='ARS')
        movimiento = m.Movimiento.objects.filter(cliente=cliente).first()
        m.Cambio.objects.create(cliente=cliente, corrida=movimiento.corrida, tipo='movimiento',
                                registro=movimiento.pk, accion='cambio', antes={}, despues={})

    def test_guardiana(self):
        self.assertEqual(set(apps.get_app_config('datos').get_models()), set(REGLAS) | SOLO_CONSOLA)
        self.assertFalse(set(REGLAS) & SOLO_CONSOLA)

    def test_todos_los_modelos_aislados_en_ambas_direcciones(self):
        self.poblar(self.a)
        self.poblar(self.b)
        for propio, ajeno, dueno, operativo in [(self.a, self.b, self.dueno, self.operativo),
                                               (self.b, self.a, self.dueno_b, self.operativo_b)]:
            for modelo in REGLAS:
                campo = 'pk' if modelo is m.Cliente else 'cliente_id'
                fila = modelo.objects.filter(**{campo: ajeno.pk}).first()
                self.assertIsNotNone(fila, modelo.__name__)
                for persona in (dueno, operativo):
                    acceso = para_usuario(persona)
                    with self.subTest(modelo=modelo.__name__, usuario=persona.username):
                        self.assertEqual(acceso.consultar(modelo, cliente_id=ajeno.pk), [])
                        self.assertEqual(acceso.consultar(modelo, pk=fila.pk), [])
                        self.assertEqual(acceso.consultar(modelo, pk=999999999), [])
                        with self.assertRaises(PermissionDenied):
                            acceso.guardar(fila)
                        if modelo is not m.Cliente:
                            fila.cliente_id = propio.pk
                            with self.assertRaises(PermissionDenied):
                                acceso.guardar(fila)
                            fila.cliente_id = ajeno.pk
                propias = para_usuario(dueno).consultar(modelo, cliente_id=propio.pk)
                self.assertTrue(propias)
                if modelo in (m.Membresia, m.IngresosBrutosMes, m.IvaMes, m.LibroArca, m.Contacto, m.Reclamo, m.Propuesta, m.FotoCaja, m.Presupuesto, m.FechaImpuesto, m.Revisado, m.Buzon, m.Recibida, m.Asistente):  # Solo del dueño.
                    self.assertEqual(para_usuario(operativo).consultar(modelo), [])
                else:
                    self.assertTrue(para_usuario(operativo).consultar(modelo))
                propia = modelo.objects.filter(**{campo: propio.pk}).first()
                with self.assertRaises(PermissionDenied):
                    para_usuario(operativo).guardar(propia)
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='consulta_rechazada').exists())
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='guardado_rechazado').exists())
        for modelo in SOLO_CONSOLA:
            self.assertEqual(para_usuario(self.finauto).consultar(modelo), [])

    def test_roles_por_cliente_y_permisos_explicitos(self):
        a, b = self.cuenta(self.a), self.cuenta(self.b)
        self.cuenta(self.inactivo)
        m.Membresia.objects.create(cliente=self.b, usuario=self.dueno, rol='operativo')
        para_usuario(self.dueno).guardar(a)
        para_usuario(self.dueno).guardar(m.ParametroCliente(cliente=self.a, nombre='prueba', valor=1))
        with self.assertRaises(PermissionDenied):
            para_usuario(self.dueno).guardar(b)
        for persona in (self.superusuario, self.desactivado):
            self.assertEqual(para_usuario(persona).consultar(m.Cuenta), [])
            with self.assertRaises(PermissionDenied):
                para_usuario(persona).guardar(a)
        self.assertEqual(len(para_usuario(self.lector).consultar(m.Cuenta)), 2)
        with self.assertRaises(PermissionDenied):
            para_usuario(self.lector).guardar(b)
        self.assertEqual(len(para_usuario(self.finauto).consultar(m.Cliente)), 2)
        para_usuario(self.finauto).guardar(b)
        with self.assertRaises(PermissionDenied):
            para_usuario(self.finauto).guardar(m.Cuenta.objects.get(cliente=self.inactivo))

    def test_rechazos_sobreviven_y_guardados_se_deshacen(self):
        cuenta = self.cuenta(self.a)
        with self.assertRaises(PermissionDenied), transaction.atomic():
            para_usuario(self.operativo).guardar(cuenta)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='guardado_rechazado').count(), 1)
        with transaction.atomic():
            para_usuario(self.dueno).consultar(m.Cuenta, cliente_id=self.b.pk)
            transaction.set_rollback(True)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='consulta_rechazada').count(), 1)
        with transaction.atomic():
            cuenta.entidad = 'Otra entidad inventada'
            para_usuario(self.dueno).guardar(cuenta)
            registro = m.RegistroAcceso.objects.get(accion='guardado')
            self.assertEqual(registro.detalle['entidad'], {'anterior': 'Ejemplo', 'nuevo': 'Otra entidad inventada'})
            transaction.set_rollback(True)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.entidad, 'Ejemplo')
        self.assertFalse(m.RegistroAcceso.objects.filter(accion='guardado').exists())

    def test_registro_inmutable_en_aplicacion_y_sql(self):
        registro = registrar('consulta', usuario=self.dueno, cliente_id=self.a.pk)
        for operacion in (lambda: registro.save(), lambda: registro.delete(),
                          lambda: m.RegistroAcceso.objects.update(accion='otra'),
                          lambda: m.RegistroAcceso.objects.all().delete()):
            with self.assertRaises(ValidationError):
                operacion()
        for sql in ("UPDATE datos_registroacceso SET accion='otra'", 'DELETE FROM datos_registroacceso',
                    'TRUNCATE datos_registroacceso'):
            with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(sql)
        with self.assertRaises(ProtectedError):
            self.dueno.delete()

    def test_panel_sesion_rotacion_y_ocho_horas(self):
        self.assertEqual(self.client.get('/estado/').status_code, 302)
        sesion = self.client.session
        sesion['ejemplo'] = True
        sesion.save()
        anterior = sesion.session_key
        respuesta = self.client.post('/cuentas/entrar/', {'username': self.dueno.username, 'password': CLAVE_INGRESO})
        self.assertEqual(respuesta.status_code, 302)
        self.assertNotEqual(self.client.session.session_key, anterior)
        self.assertEqual(respuesta.cookies['sessionid']['max-age'], '')
        limite = self.client.session['vence_ingreso']
        respuesta = self.client.get('/estado/', follow=True)
        self.assertEqual(respuesta.context['cliente'], self.a)
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='consulta', cliente=self.a).exists())
        self.assertFalse(m.RegistroAcceso.objects.filter(accion='consulta', cliente=self.b).exists())
        self.assertEqual(self.client.session['vence_ingreso'], limite)
        with patch('datos.seguridad.timezone.now', return_value=timezone.now() + timedelta(hours=8, seconds=1)):
            self.assertEqual(self.client.get('/estado/').status_code, 302)

    def intento(self, nombre='dueno-a', clave='incorrecta', ip='192.0.2.5', **meta):
        return self.client.post('/cuentas/entrar/', {'username': nombre, 'password': clave}, REMOTE_ADDR=ip, **meta)

    def test_bloqueo_no_se_estira_y_fallos_sobreviven_rollback(self):
        inicio = timezone.now()
        with patch('datos.seguridad.timezone.now', return_value=inicio):
            for _ in range(FALLOS_USUARIO):
                with transaction.atomic():
                    self.intento()
                    transaction.set_rollback(True)
            self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_fallido').count(), FALLOS_USUARIO)
        with patch('datos.seguridad.timezone.now', return_value=inicio + timedelta(minutes=14)):
            self.assertEqual(self.intento(clave=CLAVE_INGRESO).status_code, 200)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_bloqueado').count(), 1)
        with patch('datos.seguridad.timezone.now', return_value=inicio + timedelta(minutes=15, seconds=1)):
            self.assertEqual(self.intento(clave=CLAVE_INGRESO).status_code, 302)

    def test_ip_falsa_no_evade_limite_y_usuario_inexistente_mismo_mensaje(self):
        for numero in range(20):
            self.intento(nombre=f'inexistente-{numero}', HTTP_X_FORWARDED_FOR=f'198.51.100.{numero + 1}')
        bloqueada = self.intento(clave=CLAVE_INGRESO)
        inexistente = self.intento(nombre='nadie')
        self.assertEqual(bloqueada.status_code, 200)
        self.assertEqual(list(bloqueada.context['form'].non_field_errors()), list(inexistente.context['form'].non_field_errors()))
        self.assertEqual(set(m.RegistroAcceso.objects.values_list('ip', flat=True)), {'192.0.2.5'})

    @override_settings(FINAUTO_DETRAS_DE_PROXY=True, FINAUTO_PROXIES_CONFIABLES=['192.0.2.0/24'],
                       SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https'))
    def test_proxy_solo_confia_en_su_red_y_ultimo_valor(self):
        for remoto, esperado in [('192.0.2.3', '203.0.113.7'), ('198.51.100.2', '198.51.100.2')]:
            request = RequestFactory().get('/', REMOTE_ADDR=remoto, HTTP_X_FORWARDED_FOR='203.0.113.1, 203.0.113.7')
            self.assertEqual(ip_del_pedido(request), esperado)
        # Con dos proxies propios en fila, el último valor es uno de ellos: la persona es la primera dirección ajena.
        for cadena, esperado in [('203.0.113.1, 203.0.113.7, 192.0.2.9', '203.0.113.7'), ('192.0.2.8, 192.0.2.9', '192.0.2.8'), ('cualquier cosa, 192.0.2.9', None)]:
            request = RequestFactory().get('/', REMOTE_ADDR='192.0.2.3', HTTP_X_FORWARDED_FOR=cadena)
            self.assertEqual(ip_del_pedido(request), esperado)
        from datos.seguridad import ProxySeguro
        request = RequestFactory().get('/', REMOTE_ADDR='198.51.100.2', HTTP_X_FORWARDED_PROTO='https')
        self.assertFalse(ProxySeguro(lambda r: r.is_secure())(request))

    @override_settings(FINAUTO_DETRAS_DE_PROXY=True, FINAUTO_PROXIES_CONFIABLES=['10.0.0.0/8'], FINAUTO_PROXIES_BORDE=('192.0.2.0/24',))
    def test_proxy_de_borde_se_saltea_una_sola_vez(self):
        for cadena, esperado in [
                ('203.0.113.7, 192.0.2.9', '203.0.113.7'), ('203.0.113.7, 192.0.2.9, 10.1.1.1', '203.0.113.7'),
                ('198.51.100.1, 203.0.113.7, 192.0.2.9', '203.0.113.7'),  # Lo de la izquierda lo inventó quien entra.
                ('198.51.100.1, 192.0.2.8, 192.0.2.9', '192.0.2.8'),  # Entró usando el mismo proveedor: vale de dónde salió, no lo que dice.
                ('198.51.100.1, 10.9.9.9, 192.0.2.9', '10.9.9.9'), ('192.0.2.9', '192.0.2.9'), ('mentira, 192.0.2.9', None), ('203.0.113.7', '203.0.113.7')]:
            request = RequestFactory().get('/', REMOTE_ADDR='10.0.0.3', HTTP_X_FORWARDED_FOR=cadena)
            self.assertEqual(ip_del_pedido(request), esperado, cadena)
        request = RequestFactory().get('/', REMOTE_ADDR='192.0.2.9', HTTP_X_FORWARDED_FOR='198.51.100.1')  # No pasó por nuestro proxy.
        self.assertEqual(ip_del_pedido(request), '192.0.2.9')
        with override_settings(FINAUTO_PROXIES_BORDE=()):  # Fuera de Render no se saltea a nadie.
            request = RequestFactory().get('/', REMOTE_ADDR='10.0.0.3', HTTP_X_FORWARDED_FOR='203.0.113.7, 192.0.2.9')
            self.assertEqual(ip_del_pedido(request), '192.0.2.9')

    def test_intentos_simultaneos_respetan_limites(self):
        def intentar(numero):
            try:
                request = RequestFactory().post('/', REMOTE_ADDR=f'192.0.2.{numero + 1}')
                return authenticate(request, username='dueno-a', password='incorrecta')
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(list(pool.map(intentar, range(8))), [None] * 8)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_fallido').count(), FALLOS_USUARIO)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_bloqueado').count(), 8 - FALLOS_USUARIO)

    def test_intentos_simultaneos_por_ip(self):
        for numero in range(19):
            self.intento(nombre=f'inventado-{numero}')

        def intentar(numero):
            try:
                request = RequestFactory().post('/', REMOTE_ADDR='192.0.2.5')
                return authenticate(request, username=f'otro-{numero}', password='inventada')
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(intentar, range(4)))
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_fallido').count(), 20)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_bloqueado').count(), 3)

    def test_ingreso_sin_request_no_cuenta_dos_veces(self):
        for _ in range(FALLOS_USUARIO + 1):
            self.assertIsNone(authenticate(username='inexistente', password='inventada'))
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_fallido').count(), FALLOS_USUARIO)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='ingreso_bloqueado').count(), 1)

    def test_bloqueo_dura_desde_el_ultimo_fallo(self):
        inicio = timezone.now()
        # Los primeros fallos al principio y el último en el minuto 14: el bloqueo corre desde ese último.
        for minuto in (*range(FALLOS_USUARIO - 1), 14):
            with patch('datos.seguridad.timezone.now', return_value=inicio + timedelta(minutes=minuto)):
                self.intento()
        with patch('datos.seguridad.timezone.now', return_value=inicio + timedelta(minutes=20)):
            self.assertEqual(self.intento(clave=CLAVE_INGRESO).status_code, 200)
        with patch('datos.seguridad.timezone.now', return_value=inicio + timedelta(minutes=29, seconds=1)):
            self.assertEqual(self.intento(clave=CLAVE_INGRESO).status_code, 302)

    def test_auditoria_filtros_fechas_y_limite(self):
        momento = timezone.now().replace(hour=2, minute=30)
        with patch('django.utils.timezone.now', return_value=momento):
            registrar('consulta', usuario=self.dueno, cliente_id=self.a.pk)
            registrar('consulta', usuario=self.dueno, cliente_id=self.a.pk)
        salida = StringIO()
        dia_local = timezone.localtime(momento).date().isoformat()
        call_command('auditoria', cliente=self.a.codigo, usuario=self.dueno.username, accion='consulta',
                     desde=dia_local, hasta=dia_local, limite=1, stdout=salida)
        self.assertIn('Hay más registros', salida.getvalue())
        self.assertIn(self.dueno.username, salida.getvalue())


    def test_controles_de_astra_en_seguridad(self):
        # Volver a entrar con la sesión abierta cambia el identificador y renueva el vencimiento.
        self.client.post('/cuentas/entrar/', {'username': self.dueno.username, 'password': CLAVE_INGRESO})
        clave, limite = self.client.session.session_key, self.client.session['vence_ingreso']
        with patch('datos.seguridad.timezone.now', return_value=timezone.now() + timedelta(hours=1)):
            self.client.post('/cuentas/entrar/', {'username': self.dueno.username, 'password': CLAVE_INGRESO})
        self.assertNotEqual(self.client.session.session_key, clave)
        self.assertGreater(self.client.session['vence_ingreso'], limite)
        # El ingreso asincrónico respeta el mismo bloqueo.
        from asgiref.sync import async_to_sync
        from django.contrib.auth import aauthenticate
        for _ in range(FALLOS_USUARIO):
            self.intento(nombre='operativo-a')
        self.assertIsNone(async_to_sync(aauthenticate)(username='operativo-a', password=CLAVE_INGRESO))
        # Las pantallas de error tapan las claves de cifrado y la URL de la base.
        from datos.seguridad import FiltroErrores
        pedido = RequestFactory().get('/', FINAUTO_CLAVES_CIFRADO='clave-inventada', FINAUTO_DB_URL='postgres://x:y@z/w')
        meta = FiltroErrores().get_safe_request_meta(pedido)
        self.assertNotIn('clave-inventada', str(meta))
        self.assertNotIn('postgres://', str(meta))
        # Aunque una variable local tenga la contraseña de la base o una clave, la pantalla de error completa no la muestra.
        import sys
        from django.views.debug import technical_500_response
        def conectar(opciones):
            raise ConnectionError('no se pudo conectar')
        # Los valores se arman al correr: la pantalla también muestra estas líneas de código.
        base, cifrado = '-'.join(['clave', 'base', 'inventada']), '-'.join(['clave', 'cifrado', 'inventada'])
        with patch.dict(connection.settings_dict, PASSWORD=base), \
                patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=cifrado), override_settings(DEBUG=True):
            try:
                datos = {'password': base, 'host': 'ejemplo'}
                clave = cifrado
                conectar(datos)
            except ConnectionError:
                pagina = technical_500_response(RequestFactory().get('/'), *sys.exc_info()).content.decode()
        self.assertIn('no se pudo conectar', pagina)
        self.assertNotIn(base, pagina)
        self.assertNotIn(cifrado, pagina)
        # Una contraseña corta también se tapa, y una variable que falla al mostrarse no rompe la pantalla.
        corta = ''.join(['x', 'q', '9'])
        class Rota:
            def __repr__(self):
                raise RuntimeError('la base está caída')
        with patch.dict(connection.settings_dict, PASSWORD=corta), override_settings(DEBUG=True):
            try:
                datos, rota = {'password': corta}, Rota()
                conectar(datos)
            except ConnectionError:
                pagina = technical_500_response(RequestFactory().get('/'), *sys.exc_info()).content.decode()
        self.assertIn('no se pudo conectar', pagina)
        from django.utils.html import escape
        self.assertIn(escape("'password'"), pagina.replace(escape("'password': '" + corta), ''))
        self.assertNotIn(escape("'password': '" + corta), pagina)
        # Una consulta pendiente se ejecuta las mismas veces que con el filtro normal de Django: el nuestro no suma.
        from django.test.utils import CaptureQueriesContext
        from django.views.debug import get_default_exception_reporter_filter
        def contar(filtro):
            with patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=cifrado + ',' + base), \
                    override_settings(DEBUG=True, DEFAULT_EXCEPTION_REPORTER_FILTER=filtro):
                # Django guarda en caché qué filtro usa: lo limpiamos para medir cada uno de verdad.
                get_default_exception_reporter_filter.cache_clear()
                self.addCleanup(get_default_exception_reporter_filter.cache_clear)
                try:
                    pendiente = m.Cliente.objects.filter(codigo__startswith='ejemplo')
                    conectar(pendiente)
                except ConnectionError:
                    with CaptureQueriesContext(connection) as consultas:
                        pagina = technical_500_response(RequestFactory().get('/'), *sys.exc_info()).content.decode()
            return sum('datos_cliente' in c['sql'] for c in consultas.captured_queries), pagina
        normal, _ = contar('django.views.debug.SafeExceptionReporterFilter')
        nuestras, pagina = contar('datos.seguridad.FiltroErrores')
        self.assertEqual(nuestras, normal)
        self.assertIn('QuerySet', pagina)
        # Una consulta sin ningún cliente habilitado queda registrada como rechazada.
        antes = m.RegistroAcceso.objects.filter(accion='consulta_rechazada').count()
        self.assertEqual(para_usuario(self.operativo).consultar(m.Membresia), [])
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='consulta_rechazada').count(), antes + 1)
        # Un nombre con salto de línea no simula renglones en la salida de auditoria.
        registrar('ingreso_fallido', nombre_usuario='falso\n2026-01-01 | otro', independiente=True)
        salida = StringIO()
        call_command('auditoria', accion='ingreso_fallido', limite=1, stdout=salida)
        self.assertEqual(len(salida.getvalue().splitlines()), 2)


class SecretosPrueba(TransactionTestCase):
    def setUp(self):
        self.a = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        self.vieja, self.nueva = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        self.entorno = patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=self.vieja)
        self.entorno.start()
        self.addCleanup(self.entorno.stop)
        self.valor = 'valor-inventado-del-conector-128'

    def test_ida_vuelta_rotacion_y_nueva_sola(self):
        secreto = guardar_secreto(self.a, 'conector', self.valor)
        guardar_secreto(None, 'general', self.valor)
        self.assertEqual(leer_secreto(self.a, 'conector'), self.valor)
        self.assertNotIn(self.valor, str(secreto))
        self.assertNotIn(self.valor, repr(secreto))
        self.assertNotIn(self.valor.encode(), bytes(secreto.valor_cifrado))
        os.environ['FINAUTO_CLAVES_CIFRADO'] = self.nueva + ',' + self.vieja
        self.assertEqual(rotar_secretos(), 2)
        antes = list(m.Secreto.objects.values_list('valor_cifrado', flat=True))
        self.assertEqual(rotar_secretos(), 0)
        self.assertEqual(antes, list(m.Secreto.objects.values_list('valor_cifrado', flat=True)))
        os.environ['FINAUTO_CLAVES_CIFRADO'] = self.nueva
        self.assertEqual(leer_secreto(None, 'general'), self.valor)
        self.assertEqual(leer_secreto(self.a, 'conector'), self.valor)

    def test_rotacion_se_deshace_entera_si_una_clave_falla(self):
        guardar_secreto(self.a, 'primero', self.valor)
        with patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=Fernet.generate_key().decode()):
            guardar_secreto(self.a, 'segundo', self.valor)
        antes = list(m.Secreto.objects.values())
        os.environ['FINAUTO_CLAVES_CIFRADO'] = self.nueva + ',' + self.vieja
        with self.assertRaisesMessage(ErrorSecreto, 'segundo'):
            rotar_secretos()
        self.assertEqual(list(m.Secreto.objects.values()), antes)
        self.assertFalse(m.RegistroAcceso.objects.filter(accion='secreto_rotado').exists())

    def test_sin_clave_equivocada_unicidad_y_comandos(self):
        guardar_secreto(None, 'general', self.valor)
        with self.assertRaises(IntegrityError), transaction.atomic():
            m.Secreto.objects.create(cliente=None, nombre='general', valor_cifrado=b'ejemplo', version_clave='ejemplo')
        with patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=self.nueva):
            with self.assertRaises(ErrorSecreto) as error:
                leer_secreto(None, 'general')
            self.assertNotIn(self.valor, str(error.exception))
        with patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=''):
            for operacion in (lambda: leer_secreto(None, 'general'), lambda: guardar_secreto(None, 'otro', self.valor), rotar_secretos):
                with self.assertRaisesMessage(ErrorSecreto, 'FINAUTO_CLAVES_CIFRADO'):
                    operacion()
        for vacio in ('', '\n', '   \n'):
            with patch('sys.stdin', StringIO(vacio)), self.assertRaisesMessage(CommandError, 'vacío'):
                call_command('secreto', 'guardar', '--general', '--nombre', 'general')
        self.assertEqual(leer_secreto(None, 'general'), self.valor)
        from django.contrib.auth.models import AnonymousUser
        para_usuario(AnonymousUser()).consultar(m.Cuenta, cliente_id=self.a.pk)
        self.assertEqual(m.RegistroAcceso.objects.filter(accion='consulta_rechazada').latest('pk').nombre_usuario,
                         'sin sesión')
        with patch('sys.stdin', StringIO('otro-valor-inventado\n')), self.assertRaisesMessage(CommandError, 'código'):
            call_command('secreto', 'guardar', '--cliente', '', '--nombre', 'general')
        with self.assertRaisesMessage(CommandError, 'código'):
            call_command('secreto', 'borrar', '--cliente', ' ', '--nombre', 'general', '--confirmar')
        self.assertEqual(leer_secreto(None, 'general'), self.valor)
        import getpass
        with patch('sys.stdin.isatty', return_value=True), \
                patch('getpass.getpass', side_effect=getpass.GetPassWarning('sin ocultar')), \
                self.assertRaisesMessage(CommandError, 'ocultar'):
            call_command('secreto', 'guardar', '--general', '--nombre', 'general')
        with self.assertRaises(CommandError) as error:
            call_command('secreto', 'guardar', '--general', '--nombre', 'general', '--valor', self.valor)
        self.assertNotIn(self.valor, str(error.exception))
        salida = StringIO()
        with patch('sys.stdin', StringIO(self.valor + '\n')):
            call_command('secreto', 'guardar', '--cliente', self.a.codigo, '--nombre', 'conector', stdout=salida)
        call_command('secreto', 'listar', stdout=salida)
        self.assertNotIn(self.valor, salida.getvalue())
        call_command('secreto', 'borrar', '--general', '--nombre', 'general', stdout=salida)
        self.assertTrue(m.Secreto.objects.filter(cliente=None).exists())
        call_command('secreto', 'borrar', '--general', '--nombre', 'general', '--confirmar', stdout=salida)
        self.assertFalse(m.Secreto.objects.filter(cliente=None).exists())
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='secreto_borrado').exists())

    def test_registro_e_historial_nunca_contienen_valores_ni_password(self):
        call_command('importar_csv', cliente=self.a.codigo,
                     carpeta=Path(__file__).parent / 'ejemplos', stdout=StringIO())
        movimiento = m.Movimiento.objects.first()
        m.Cambio.objects.create(cliente=self.a, corrida=movimiento.corrida, tipo='movimiento',
                                registro=movimiento.pk, accion='cambio', antes={'monto': '1'}, despues={'monto': '2'})
        guardar_secreto(self.a, 'conector', self.valor)
        self.client.post('/cuentas/entrar/', {'username': 'inventado', 'password': CLAVE_INGRESO})
        for modelo in (m.RegistroAcceso, m.Cambio):
            for fila in modelo.objects.values():
                texto = json.dumps(fila, default=str)
                self.assertNotIn(self.valor, texto)
                self.assertNotIn(CLAVE_INGRESO, texto)


class MigracionSeguridadPrueba(TransactionTestCase):
    def test_reversa_y_grupo_desde_base_sin_permisos(self):
        ejecutor = MigrationExecutor(connection)
        ultima = ejecutor.loader.graph.leaf_nodes()
        try:
            ejecutor.migrate([('datos', '0009_inmutabilidad_postgres')])
            Group.objects.filter(name='Finauto').delete()
            Permission.objects.filter(content_type__app_label='datos', codename__in=[
                'ver_todos_los_clientes', 'administrar_todos_los_clientes']).delete()
            MigrationExecutor(connection).migrate(ultima)
            self.assertEqual(set(Group.objects.get(name='Finauto').permissions.values_list('codename', flat=True)),
                             {'ver_todos_los_clientes', 'administrar_todos_los_clientes'})
        finally:
            MigrationExecutor(connection).migrate(ultima)


class PedidosPesadosPrueba(TestCase):
    def test_sin_ingresar_no_se_reciben_archivos(self):
        archivo = lambda: {'x': SimpleUploadedFile('x.pdf', b'x' * 70_000)}
        for direccion in ('/cuentas/entrar/', '/conector/a/llave', '/recibir-mail/', '/'):
            self.assertEqual(self.client.post(direccion, archivo()).status_code, 413, direccion)
        self.assertEqual(self.client.post('/cuentas/entrar/', b'x', content_type='text/plain', CONTENT_LENGTH=str(10**9)).status_code, 413)
        self.client.force_login(get_user_model().objects.create_user('ana'))
        self.assertNotEqual(self.client.post('/cuentas/entrar/', archivo()).status_code, 413)

    def test_una_visita_suelta_no_deja_sesion(self):
        self.client.get(reverse('clave') + '?u=MQ')
        self.assertFalse(Session.objects.exists())

    def test_quien_administra_todo_es_del_equipo(self):
        ana = get_user_model().objects.create_user('ana')
        self.assertFalse(es_del_equipo(ana))
        ana.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))
        self.assertTrue(es_del_equipo(ana))
