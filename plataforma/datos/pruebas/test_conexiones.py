"""Conectar sistemas desde la pantalla. Todo inventado: internet, el proceso aparte y las cuentas son de mentira."""
import io
import itertools
import urllib.error
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import CommandError, call_command
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from datos import bajadas as b, conexiones, models as m, permisos
from datos.auditoria import conexion_independiente
from datos.pruebas import test_ecommerce

URL = '/c/ejemplo/conexiones/'


@override_settings(BAJAR_AL_MOMENTO=True)
class Conexiones(TransactionTestCase):
    preparar_todo, proceso, dato, modulos_intactos = (test_ecommerce.Base.__dict__[n] for n in ('preparar_todo', 'proceso', 'dato', 'modulos_intactos'))

    def setUp(self):
        self.preparar_todo()
        m.Secreto.objects.exclude(cliente=None).delete()
        self.otro = m.Cliente.objects.create(codigo='otro', nombre='Otro')
        crear = get_user_model().objects.create_user
        self.dueno, self.operativo, self.finauto, self.ajeno = (crear(n, password='inventada-larga-1') for n in ('dueno', 'operativo', 'finauto', 'ajeno'))
        for usuario, cliente, rol in ((self.dueno, self.cliente, 'dueno'), (self.operativo, self.cliente, 'operativo'), (self.ajeno, self.otro, 'dueno')):
            m.Membresia.objects.create(usuario=usuario, cliente=cliente, rol=rol)
        self.finauto.user_permissions.set(Permission.objects.filter(codename__in=('ver_todos_los_clientes', 'administrar_todos_los_clientes')))
        self.client.force_login(self.dueno)
        lanzar = patch.object(conexiones.subprocess, 'Popen')
        self.lanzar = lanzar.start()
        self.addCleanup(lanzar.stop)

    def hacer(self, sistema, accion, **datos):
        return self.client.post(f'{URL}{sistema}/', dict(datos, accion=accion))

    def activas(self):
        return conexiones.activas(self.cliente)

    def conectar(self, *sistemas):
        for s in sistemas:
            permisos.guardar(self.cliente, s, self.dato(s))
            self.assertRedirects(self.hacer(s, 'prender'), URL)

    def test_conectar_de_punta_a_punta(self):
        lista = self.client.get(URL)
        self.assertEqual([s['sistema'] for s in lista.context['sumar']], ['mercadolibre', 'mercadopago', 'dolar'])
        ficha = self.client.get(URL + 'mercadolibre/')
        self.assertContains(ficha, 'https://auth.mercadolibre.com.ar/authorization')
        self.assertNotContains(ficha, 'clave-de-la-aplicacion')
        self.assertRedirects(self.hacer('mercadolibre', 'autorizar', codigo=' ML: TG-inventado '), URL + 'mercadolibre/')
        # Autorizar no trae nada: primero se ve con qué cuenta se entró.
        self.assertEqual((self.activas(), self.lanzar.called), (set(), False))
        ficha = self.client.get(URL + 'mercadolibre/')
        self.assertContains(ficha, 'Cuenta TIENDA INVENTADA')
        self.assertContains(ficha, 'Traer los datos')
        self.assertContains(ficha, 'Falta conectar Mercado Pago')
        for privado in ('TG-inventado', 'corto-', 'larga-'):
            self.assertNotContains(ficha, privado)
            self.assertNotIn(privado, str(list(m.RegistroAcceso.objects.values())))
        self.assertRedirects(self.hacer('mercadolibre', 'prender'), URL)
        self.assertEqual(self.activas(), {'mercadolibre_publicidad'})
        self.assertEqual(self.lanzar.call_args.args[0][1:], ['manage.py', 'correr_bajadas', '--cliente', 'ejemplo', '--hasta-terminar'])
        self.assertContains(self.client.get(URL), 'En cola')
        # Al sumar Mercado Pago arrancan también las ventas, que necesitan los dos.
        self.hacer('mercadopago', 'autorizar', codigo='MP:TG-inventado')
        self.hacer('mercadopago', 'prender')
        self.assertEqual(self.activas(), {'mercadolibre', 'mercadolibre_publicidad', 'mercadopago', 'mercadopago_saldo'})
        registro = m.RegistroAcceso.objects.filter(accion='sistema_autorizado').first()
        self.assertEqual((registro.usuario, registro.cliente), (self.dueno, self.cliente))

    def test_lo_que_prende_la_pantalla_baja_de_verdad(self):
        self.conectar('mercadolibre', 'mercadopago')
        for bajada in m.Bajada.objects.filter(cliente=self.cliente, activa=True).order_by('fuente'):
            ok, mensaje = b.correr(bajada, ahora=test_ecommerce.AHORA, forzar=True)
            self.assertTrue(ok, mensaje)
        filas = {f['nombre']: f for f in self.client.get(URL).context['filas']}
        self.assertEqual(set(filas), {'Mercado Libre', 'Mercado Pago'})
        self.assertTrue(m.Venta.objects.filter(cliente=self.cliente).exists())

    def test_en_el_servidor_espera_a_la_tanda(self):
        with override_settings(BAJAR_AL_MOMENTO=False):
            self.hacer('dolar', 'prender')
        self.assertEqual(self.activas(), {'dolar', 'dolar_tipos'})
        self.assertFalse(self.lanzar.called)
        self.assertEqual(set(m.Bajada.objects.values_list('proximo_intento', flat=True)), {None})

    def test_actualizar_pausar_y_seguir(self):
        self.conectar('mercadolibre', 'mercadopago')
        m.Bajada.objects.update(proximo_intento=timezone.now() + timedelta(hours=9))
        self.hacer('mercadolibre', 'actualizar')
        self.assertEqual(set(m.Bajada.objects.filter(proximo_intento=None).values_list('fuente', flat=True)), {'mercadolibre', 'mercadolibre_publicidad'})
        self.hacer('mercadopago', 'pausar')
        # Sin Mercado Pago tampoco puede haber ventas; la publicidad sigue.
        self.assertEqual(self.activas(), {'mercadolibre_publicidad'})
        self.assertEqual({f['nombre']: f['estado'] for f in self.client.get(URL).context['filas']}['Mercado Pago'], 'En pausa')
        self.assertContains(self.client.get(URL + 'mercadopago/'), 'Seguir')
        self.assertContains(self.client.get(URL + 'mercadolibre/'), 'Mercado Pago está en pausa')
        self.assertEqual(self.hacer('mercadopago', 'actualizar').status_code, 400)
        self.hacer('mercadopago', 'prender')
        self.assertEqual(len(self.activas()), 4)

    def test_desconectar_borra_el_permiso_y_no_los_datos(self):
        self.conectar('mercadolibre')
        ok, mensaje = b.correr(m.Bajada.objects.get(), ahora=test_ecommerce.AHORA, forzar=True)
        self.assertTrue(ok, mensaje)
        antes = m.PublicidadDiaria.objects.count()
        self.assertRedirects(self.hacer('mercadolibre', 'desconectar'), URL)
        self.assertEqual((self.activas(), permisos.leer(self.cliente, 'mercadolibre')), (set(), None))
        self.assertEqual((m.PublicidadDiaria.objects.count(), antes > 0), (antes, True))
        self.assertContains(self.client.get(URL + 'mercadolibre/'), 'En pausa')
        self.assertEqual(self.hacer('mercadolibre', 'prender').status_code, 400)

    def test_tiendanube_no_se_desconecta_ni_se_pide_de_nuevo(self):
        self.assertEqual(self.client.get(URL + 'tiendanube/').status_code, 404)
        permisos.guardar(self.cliente, 'tiendanube', dict(access_token='corto-tn', store_id='123', scope='read_orders'))
        self.hacer('tiendanube', 'prender')
        self.assertEqual(self.activas(), {'tiendanube'})
        for accion in ('desconectar', 'autorizar'):
            self.assertEqual(self.hacer('tiendanube', accion, codigo='TN:x').status_code, 400)
        self.assertIsNotNone(permisos.leer(self.cliente, 'tiendanube'))
        self.assertNotContains(self.client.get(URL + 'tiendanube/'), 'Desconectar')

    def test_no_se_pausa_en_medio_de_una_bajada(self):
        self.conectar('mercadolibre')
        self.assertEqual(b.trabajando(self.cliente), set())
        with conexion_independiente() as otra:
            otra.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [f'bajada:{self.cliente.pk}:mercadolibre_publicidad'])
            self.assertEqual((b.trabajando(self.cliente), b.trabajando(self.otro)), ({'mercadolibre_publicidad'}, set()))
            lista = self.client.get(URL)
            self.assertContains(lista, 'Actualizando')
            self.assertContains(lista, 'data-refresca')
            for accion in ('pausar', 'desconectar'):
                self.assertContains(self.hacer('mercadolibre', accion), 'Hay una corrida trabajando', status_code=400)
        self.assertEqual(self.activas(), {'mercadolibre_publicidad'})
        self.assertIsNotNone(permisos.leer(self.cliente, 'mercadolibre'))

    def test_todas_o_ninguna(self):
        self.conectar('mercadolibre', 'mercadopago')
        with conexion_independiente() as otra:
            otra.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [f'bajada:{self.cliente.pk}:mercadopago_saldo'])
            # Aunque arranque después de mirar, no queda la mitad en pausa.
            self.assertEqual(self.hacer('mercadopago', 'pausar').status_code, 400)
            self.assertEqual(self.hacer('mercadopago', 'actualizar').status_code, 400)
        self.assertEqual(len(self.activas()), 4)

    def test_dos_personas_a_la_vez_se_esperan(self):
        with conexion_independiente() as otra, patch.object(b.reloj, 'monotonic', side_effect=itertools.count(0, 20)):
            otra.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [f'conexiones:{self.cliente.pk}'])
            for accion in ('prender', 'actualizar', 'pausar'):
                self.assertContains(self.hacer('dolar', accion), 'intentá de nuevo', status_code=400)
            with self.assertRaises(CommandError):
                call_command('bajada', '--cliente', 'ejemplo', '--fuente', 'dolar', '--activar', stdout=io.StringIO())
        self.assertFalse(m.Bajada.objects.exists())

    def test_reconectar_en_medio_de_una_bajada(self):
        self.conectar('mercadolibre')
        with conexion_independiente() as otra:
            otra.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [f'bajada:{self.cliente.pk}:mercadolibre_publicidad'])
            self.assertRedirects(self.hacer('mercadolibre', 'autorizar', codigo='TG-inventado'), URL + 'mercadolibre/')
        self.assertEqual(permisos.leer(self.cliente, 'mercadolibre')['nombre'], 'TIENDA INVENTADA')

    def test_sin_la_clave_de_cifrado_la_ficha_se_ve(self):
        with patch('datos.permisos.leer_secreto', side_effect=permisos.ErrorSecreto('sin clave')):
            self.assertContains(self.client.get(URL + 'mercadolibre/'), 'Ahora no se puede conectar Mercado Libre')

    def test_codigo_vencido(self):
        error = urllib.error.HTTPError('x', 400, 'x', {}, io.BytesIO(b'{"error":"invalid_grant","message":"TG-inventado"}'))
        with patch.object(self.api, 'permiso', side_effect=error):
            r = self.hacer('mercadolibre', 'autorizar', codigo='TG-inventado')
        self.assertContains(r, 'Ese código venció o ya se usó.', status_code=400)
        self.assertNotContains(r, 'TG-inventado', status_code=400)
        self.assertIsNone(permisos.leer(self.cliente, 'mercadolibre'))

    def test_permiso_cortado_pide_conectar_y_sigue_donde_estaba(self):
        self.conectar('mercadolibre')
        m.Bajada.objects.update(fallos_seguidos=3, motivo='Mercado Libre: el permiso venció o lo revocaron: hay que mandar el link de nuevo.', proximo_intento=timezone.now() + timedelta(hours=2))
        self.assertContains(self.client.get(URL + 'mercadolibre/'), 'Se cortó el permiso')
        self.lanzar.reset_mock()
        self.hacer('mercadolibre', 'autorizar', codigo='TG-inventado')
        self.assertTrue(self.lanzar.called)
        self.assertIsNone(m.Bajada.objects.get().proximo_intento)

    def test_otra_cuenta_no_entra_aunque_se_haya_desconectado(self):
        from datos import memoria
        self.conectar('mercadolibre')
        memoria.atar(self.cliente, 'mercadolibre_publicidad', {'mercadolibre': '66'})
        self.hacer('mercadolibre', 'desconectar')
        self.assertContains(self.hacer('mercadolibre', 'autorizar', codigo='TG-inventado'), 'otra cuenta', status_code=400)
        self.assertIsNone(permisos.leer(self.cliente, 'mercadolibre'))
        # La que otro cliente desconectó sigue siendo suya: ahí están sus datos.
        memoria.atar(self.otro, 'mercadopago_saldo', {'mercadopago': '77'})
        self.assertContains(self.hacer('mercadopago', 'autorizar', codigo='TG-inventado'), 'ya es de otro cliente', status_code=400)
        m.Guardado.objects.filter(cliente=self.otro).delete()
        # Y la de otro cliente, tampoco.
        permisos.guardar(self.otro, 'mercadopago', self.dato('mercadopago'))
        self.assertContains(self.hacer('mercadopago', 'autorizar', codigo='TG-inventado'), 'ya es de otro cliente', status_code=400)

    def test_el_nombre_de_la_cuenta_sigue_despues_de_renovar(self):
        self.hacer('mercadolibre', 'autorizar', codigo='TG-inventado')
        permisos.guardar(self.cliente, 'mercadolibre', dict(permisos.leer(self.cliente, 'mercadolibre'), vence=0))
        self.assertEqual(permisos.vigente(self.cliente, 'mercadolibre')['nombre'], 'TIENDA INVENTADA')

    def test_quien_puede(self):
        for usuario, ve, hace in ((self.operativo, 200, 403), (self.ajeno, 404, 404), (self.finauto, 200, 302)):
            self.client.force_login(usuario)
            self.assertEqual((self.client.get(URL).status_code, self.client.get(URL + 'dolar/').status_code, self.hacer('dolar', 'prender').status_code), (ve, ve, hace), usuario)
            if hace != 302:
                self.assertFalse(m.Bajada.objects.exists())
        self.client.force_login(self.operativo)
        self.assertNotContains(self.client.get(URL), 'Sumar')
        self.assertNotContains(self.client.get(URL + 'mercadolibre/'), 'auth.mercadolibre')
        self.client.logout()
        self.assertEqual(self.client.get(URL).status_code, 302)
        self.assertEqual(self.client.get('/c/ejemplo/conexiones/inventado/').status_code, 302)

    def test_direcciones_y_acciones_inventadas(self):
        self.assertEqual(self.client.get(URL + 'inventado/').status_code, 404)
        self.assertEqual(self.hacer('dolar', '__init__').status_code, 400)
        self.assertEqual(self.hacer('dolar', 'autorizar', codigo='x').status_code, 400)
        self.assertRedirects(self.client.get('/estado/'), URL)

    def test_una_bajada_larga_sigue_hasta_terminar(self):
        self.conectar('mercadolibre')
        vueltas = []

        def correr(bajada, **_):
            vueltas.append(bajada.fuente)
            bajada.motivo = 'Quedaron listos 3 archivos más.' if len(vueltas) < 3 else ''
            return (None, bajada.motivo) if len(vueltas) < 3 else (True, 'Bajada publicada.')
        with patch('datos.management.commands.correr_bajadas.correr', side_effect=correr):
            call_command('correr_bajadas', '--cliente', 'ejemplo', stdout=io.StringIO())
            self.assertEqual(len(vueltas), 1)
            vueltas.clear()
            call_command('correr_bajadas', '--cliente', 'ejemplo', '--hasta-terminar', stdout=io.StringIO())
        self.assertEqual(len(vueltas), 3)

    def test_rechazo_tecnico_se_dice_en_criollo(self):
        error = urllib.error.HTTPError('x', 400, 'x', {}, io.BytesIO(b'{"error":"invalid_client","message":"x"}'))
        with patch.object(self.api, 'permiso', side_effect=error):
            self.assertContains(self.hacer('mercadolibre', 'autorizar', codigo='TG-inventado'), 'no aceptó la conexión', status_code=400)

    def test_una_lista_vieja_no_hace_viejo_a_todo_tango(self):
        from datetime import date
        from datos.estado_bajadas import Archivo, Fuente
        hoy, viejo = date(2026, 12, 24), date(2026, 10, 13)
        listas = [Archivo(n, None, d) for n, d in (('A cobrar, empresa A', hoy), ('A cobrar, empresa AA', hoy), ('Ventas, empresa A', viejo), ('Proveedores revisados', viejo))]
        self.assertEqual(conexiones.de_tango(Fuente('Tango', None, viejo, listas, 'amarillo', '')), (hoy, [('Ventas', viejo)]))
        self.assertEqual(conexiones.de_tango(Fuente('Tango', None, None, [], 'rojo', '')), (None, []))
