"""Lo que ve la gente de un cliente, con personas y datos inventados."""
import io
import logging
import re
from datetime import timedelta
from html import unescape
from unittest.mock import patch
from urllib.parse import urljoin

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.utils import timezone

from datos import models as m, seguridad
from datos.pruebas import test_inicio
from finauto.registros import SinConsulta

HOY = test_inicio.HOY

CLAVE = 'una frase inventada larga'


class IngresoClientePrueba(TestCase):
    # Los mismos ayudantes de Inicio, sin repetir sus pruebas.
    cuenta, saldo, venta, carga, deuda = (getattr(test_inicio.InicioPrueba, n) for n in ('cuenta', 'saldo', 'venta', 'carga', 'deuda'))

    def setUp(self):
        test_inicio.InicioPrueba.setUp(self)
        self.client.logout()
        self.saldo(self.cuenta(), HOY, 1_000_000)
        self.venta(HOY, 5000)
        for n in range(9):
            self.deuda(HOY + timedelta(days=n - 1), acreedor=f'Proveedor {n}')
        self.carga('Productos', sku='S1', producto='Producto inventado')
        self.saldo(self.cuenta(cliente=self.b), HOY, 777_777)

    def comando(self, *args):
        salida = io.StringIO()
        call_command('usuario_cliente', *args, stdout=salida)
        return salida.getvalue()

    def alta(self, usuario='persona', rol='dueno', cliente='a'):
        return self.comando('alta', '--cliente', cliente, '--usuario', usuario, '--rol', rol, '--direccion', 'https://plataforma.ejemplo.com')

    def entrar(self, usuario='persona', rol='dueno', cliente='a'):
        self.alta(usuario, rol, cliente)
        self.client.force_login(get_user_model().objects.get(username=usuario), backend='datos.seguridad.IngresoProtegido')

    def recorrer(self):
        """Toda página que se le ofrece tiene que abrir. Devuelve las que encontró."""
        vistas, faltan = {}, ['/']
        while faltan:
            ruta = faltan.pop()
            if ruta in vistas:
                continue
            r = self.client.get(ruta, follow=ruta == '/')
            self.assertEqual(r.status_code, 200, ruta)
            vistas[ruta] = r.content.decode()
            enlaces = [urljoin(r.request['PATH_INFO'], unescape(h).split('#')[0]) for h in re.findall(r'href="([^"]*)"', vistas[ruta])]
            faltan += [h for h in enlaces if h.startswith('/') and not h.startswith('/static/')]
        return vistas

    def test_el_dueno_ve_lo_suyo_y_todo_enlace_abre(self):
        self.entrar()
        vistas = self.recorrer()
        for parte in ('caja', 'mes', 'stock'):
            self.assertIn(f'/c/a/{parte}/', vistas)
        todo = re.sub(r' accept="[^"]*"', '', ''.join(vistas.values()))  # Qué archivos se pueden elegir no se ve.
        for ajeno in ('Comercio B', '777.777', 'Solo para vos', '/tablas/', '/historial/', '/buscar/', '.csv', 'rechazadas'):
            self.assertNotIn(ajeno, todo)
        for ruta in ('/c/b/', '/c/b/caja/', '/c/a/tablas/', '/c/a/tablas/ventas/excel/', '/c/a/historial/', '/c/a/buscar/?texto=proveedor'):
            self.assertEqual(self.client.get(ruta).status_code, 404, ruta)

    def test_el_operativo_no_ve_la_plata(self):
        self.entrar(rol='operativo')
        vistas = self.recorrer()
        self.assertIn('/c/a/stock/', vistas)
        self.assertNotIn('1.000.000', ''.join(vistas.values()))
        for parte in ('', 'caja/', 'mes/'):
            self.assertEqual(self.client.get('/c/a/' + parte).status_code, 404)

    def test_con_dos_clientes_cada_uno_con_su_rol(self):
        self.entrar()
        with self.assertRaisesMessage(CommandError, 'ya existe y entra a: a.'):   # Puede ser otra persona que se llama igual.
            self.alta(cliente='b', rol='operativo')
        self.assertEqual(self.client.get('/c/b/stock/').status_code, 404)
        self.comando('alta', '--cliente', 'b', '--usuario', 'persona', '--rol', 'operativo', '--direccion', 'https://x.ar', '--es-la-misma-persona')
        vistas = self.recorrer()
        self.assertIn('/c/b/stock/', vistas)
        self.assertNotIn('/c/b/', vistas)
        self.assertEqual(self.client.get('/c/b/caja/').status_code, 404)

    def test_la_baja_corta_en_el_momento_y_queda_anotada(self):
        self.entrar()
        self.assertEqual(self.client.get('/c/a/').status_code, 200)
        self.comando('baja', '--cliente', 'a', '--usuario', 'persona')
        self.assertEqual(self.client.get('/c/a/').status_code, 404)
        self.assertNotIn('Comercio A', self.client.get('/', follow=True).content.decode())
        acciones = set(m.RegistroAcceso.objects.values_list('accion', flat=True))
        self.assertLessEqual({'acceso_habilitado', 'acceso_quitado', 'consulta', 'consulta_rechazada'}, acciones)

    def test_elige_su_clave_una_sola_vez(self):
        texto = self.alta()
        link = texto.split()[-1].removeprefix('https://plataforma.ejemplo.com')
        self.assertIn('sin contraseña todavía', self.comando('ver', '--cliente', 'a'))
        r = self.client.get(link)
        aca = r['Location']
        self.assertTrue(aca.startswith('/cuentas/clave/?u=') and 't=' not in aca)  # El código sale de la dirección.
        r = self.client.get(aca)
        self.assertContains(r, 'Tu usuario es <strong>persona</strong>')
        self.assertContains(self.client.post(aca, {'new_password1': '123', 'new_password2': '123'}), 'errorlist')
        self.assertRedirects(self.client.post(aca, {'new_password1': CLAVE, 'new_password2': CLAVE}), '/cuentas/entrar/')
        otra = Client()
        self.assertContains(otra.get(link, follow=True), 'ya no sirve')
        r = self.client.post('/cuentas/entrar/', {'username': 'persona', 'password': CLAVE}, follow=True)
        self.assertContains(r, 'Comercio A')
        self.assertIn('Ya tenía contraseña', self.alta())
        self.assertNotIn(CLAVE, repr(list(m.RegistroAcceso.objects.values())))
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='clave_elegida', nombre_usuario='persona').exists())

    def test_el_link_vence_y_no_sirve_inventado(self):
        link = self.alta().split()[-1].removeprefix('https://plataforma.ejemplo.com')
        self.assertContains(self.client.get('/cuentas/clave/'), 'ya no sirve')
        self.assertContains(self.client.get(link[:-3] + 'xyz', follow=True), 'ya no sirve')
        with self.settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertContains(self.client.get(link, follow=True), 'ya no sirve')

    def test_dos_links_abiertos_en_el_mismo_navegador(self):
        link = lambda u: self.alta(u).split()[-1].removeprefix('https://plataforma.ejemplo.com')
        uno, dos = (self.client.get(link(u))['Location'] for u in ('persona', 'otra'))
        self.assertContains(self.client.get(uno), '<strong>persona</strong>')
        self.client.get(dos)
        self.client.post(uno, {'new_password1': CLAVE, 'new_password2': CLAVE})
        tiene = lambda u: get_user_model().objects.get(username=u).has_usable_password()
        self.assertEqual((tiene('persona'), tiene('otra')), (True, False))
        self.client.post(dos, {'new_password1': CLAVE, 'new_password2': CLAVE})
        self.assertTrue(tiene('otra'))                            # Confirmar una no arruina la otra pestaña.

    def test_un_link_no_sirve_para_alguien_del_equipo(self):
        aca = self.client.get(self.alta().split()[-1].removeprefix('https://plataforma.ejemplo.com'))['Location']
        persona = get_user_model().objects.get(username='persona')
        for poner, sacar in ((lambda: setattr(persona, 'is_staff', True), lambda: setattr(persona, 'is_staff', False)),
                             (lambda: persona.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes')), persona.user_permissions.clear)):
            poner()
            persona.save()
            self.assertContains(self.client.post(aca, {'new_password1': CLAVE, 'new_password2': CLAVE}), 'ya no sirve')
            with self.assertRaises(CommandError):
                self.comando('alta', '--cliente', 'b', '--usuario', 'persona', '--rol', 'dueno', '--direccion', 'https://x.ar', '--es-la-misma-persona')
            sacar()
            persona.save()
        self.assertFalse(get_user_model().objects.get(username='persona').has_usable_password())

    def test_el_mismo_link_confirmado_dos_veces(self):
        """La segunda llega cuando ya pasó los controles y la primera todavía no había guardado."""
        link = self.alta().split()[-1].removeprefix('https://plataforma.ejemplo.com')
        aca = self.client.get(link)['Location']
        valida, veces = seguridad.ElegirClave.form_valid, []
        def primero_la_otra(vista, form):
            if not veces:
                veces.append(1)
                persona = get_user_model().objects.get(username='persona')
                persona.set_password('la que ganó la carrera')
                persona.save()
            return valida(vista, form)
        with patch.object(seguridad.ElegirClave, 'form_valid', primero_la_otra):
            self.assertContains(self.client.post(aca, {'new_password1': CLAVE, 'new_password2': CLAVE}), 'ya no sirve')
        self.assertTrue(get_user_model().objects.get(username='persona').check_password('la que ganó la carrera'))

    def test_el_codigo_no_queda_en_la_consola(self):
        r = logging.LogRecord('django.server', logging.INFO, '', 0, '"%s" %s %s', ('GET /cuentas/clave/?u=MQ&t=secreto HTTP/1.1', '302', '0'), None)
        SinConsulta().filter(r)
        self.assertEqual(r.getMessage(), '"GET /cuentas/clave/ HTTP/1.1" 302 0')

    def test_si_no_se_pudo_importar_dice_hasta_donde_llega_la_base(self):
        ahora, dias = timezone.now(), dict(bajada=HOY - timedelta(days=1), base=HOY - timedelta(days=4))
        self.venta(dias['base'], 10)
        m.Venta.objects.filter(cliente=self.a, fecha__date=HOY).delete()
        m.Venta.objects.filter(cliente=self.a).update(fuente='ml_ventas.csv')
        control = lambda **k: m.Corrida.objects.create(cliente=self.a, inicio=ahora, fin=ahora, **k)
        control(fuente='mercadolibre', es_control=True, estado='ok', detalle_control={'hasta': str(dias['bajada'])})
        from datos.estado_bajadas import panel_bajadas
        ver = lambda: next(f for f in panel_bajadas([dict(id=self.a.pk, nombre='A')])[0]['fuentes'] if 'Mercado Libre' in f.nombre).dato_hasta
        control(fuente='ml_ventas.csv', estado='ok')
        self.assertEqual(ver(), dias['bajada'])                   # Entró bien: un día sin ventas también llegó.
        control(fuente='ml_ventas.csv', estado='fallo')
        self.assertEqual(ver(), dias['base'])

    def test_una_importacion_fallida_no_muestra_lo_interno(self):
        m.Corrida.objects.create(cliente=self.a, fuente='ml_ventas.csv', inicio=timezone.now(), fin=timezone.now(), estado='fallo', mensaje='motivo interno')
        self.entrar()
        texto = self.client.get('/c/a/').content.decode()
        self.assertIn('Ventas de Mercado Libre no se está actualizando', texto)
        self.assertIn('finauto también lo ve.', texto)
        for interno in ('.csv', 'motivo interno', 'importación'):
            self.assertNotIn(interno, texto)

    def test_conexiones_dice_hasta_donde_llega_cada_cuenta(self):
        m.Corrida.objects.create(cliente=self.a, fuente='Banco_saldos', inicio=timezone.now(), fin=timezone.now(), estado='ok')
        for cuenta, dia in (('1', '2026-12-21'), ('2', '2026-11-13')):
            c = self.carga('Banco_saldos', banco='GALICIA', cuenta=cuenta, empresa='A', fecha=dia, saldo='5')
            m.Carga.objects.filter(pk=c.pk).update(fecha=dia)
        self.entrar()
        texto = re.sub(r'<[^>]+>|\s+', ' ', self.client.get('/estado/', follow=True).content.decode())
        for parte in ('21/12/2026', '13/11/2026'):
            self.assertIn(parte, texto)

    def test_lo_que_el_comando_no_acepta(self):
        interna = get_user_model().objects.create_user('interna')
        interna.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        for args in (('alta', '--cliente', 'z', '--usuario', 'persona', '--rol', 'dueno', '--direccion', 'https://x.ar'),
                     ('alta', '--cliente', 'a', '--usuario', 'Con Espacio', '--rol', 'dueno', '--direccion', 'https://x.ar'),
                     ('alta', '--cliente', 'a', '--usuario', 'persona', '--rol', 'dueno', '--direccion', 'http://x.ar'),
                     ('clave', '--usuario', 'nadie', '--direccion', 'https://x.ar'), ('clave', '--usuario', 'interna', '--direccion', 'https://x.ar'),
                     ('alta', '--cliente', 'a', '--usuario', 'interna', '--rol', 'dueno', '--direccion', 'https://x.ar', '--es-la-misma-persona'), ('baja', '--cliente', 'a', '--usuario', 'lectura')):
            with self.assertRaises(CommandError):
                self.comando(*args)
        self.assertFalse(get_user_model().objects.filter(username='persona').exists())
