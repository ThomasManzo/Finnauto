"""Cargar cuándo vence un descubierto. Todo inventado y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission

from datos import models as m
from datos.bancos import acuerdos, acuerdos_por_vencer
from datos.pruebas.test_bancos import BancosPrueba
from datos.pruebas.test_inicio import HOY

URL = '/c/a/descubiertos/'


class Descubiertos(BancosPrueba):
    def setUp(self):
        super().setUp()
        self.interno = get_user_model().objects.get(pk=self.client.session['_auth_user_id'])
        self.interno.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))

    def poner(self, *filas, cliente=None):
        """Lo que trae la planilla: cada bajada vuelve a escribir los renglones."""
        cliente = cliente or self.a
        m.Carga.todos.filter(cliente=cliente, solapa='Descubiertos').delete()
        corrida = m.Corrida.objects.create(cliente=cliente, fuente='Descubiertos', inicio='2026-12-22T12:00Z', fin='2026-12-22T12:00Z', estado='ok')
        for n, (cuenta, importe, vence) in enumerate(filas):
            m.Carga.objects.create(cliente=cliente, corrida_alta=corrida, solapa='Descubiertos', clave=f'{n}', datos=dict(cuenta=cuenta, linea='Descubierto', importe=str(importe), **({'vence': str(vence)} if vence else {})))

    def cargar(self, dia, n=0, cliente='a'):
        return self.client.post(f'/c/{cliente}/descubiertos/', dict(acuerdo=acuerdos(self.a)[n]['pk'], dia=str(dia)), follow=True)

    def avisa(self):
        return [(v, b, int(i)) for v, b, i in acuerdos_por_vencer(self.a, HOY, 30)]

    def test_se_carga_avisa_y_la_proxima_bajada_no_la_pisa(self):
        self.poner(('GALICIA', 1000, None), ('MACRO', 500, None))
        self.assertContains(self.client.get(URL), 'Sin vencimiento', 2)
        self.assertEqual(self.avisa(), [])
        dia = HOY + timedelta(days=10)
        r = self.cargar(dia)
        self.assertContains(r, 'El descubierto de Galicia vence el')
        self.assertContains(r, 'Vence en 10 días')
        self.assertEqual(self.avisa(), [(dia, 'Galicia', 1000)])
        self.poner(('GALICIA', 1200, None), ('MACRO', 500, None))
        self.assertEqual(self.avisa(), [(dia, 'Galicia', 1200)])
        self.assertContains(self.client.get('/c/a/'), 'Vence el descubierto de Galicia')
        self.assertContains(self.client.get('/c/a/'), URL)

    def test_si_la_planilla_trae_otra_fecha_manda_la_planilla(self):
        vieja, mia, nueva = (HOY + timedelta(days=d) for d in (5, 20, 25))
        self.poner(('GALICIA', 1000, vieja))
        self.cargar(mia)
        self.assertEqual(self.avisa(), [(mia, 'Galicia', 1000)])
        self.poner(('GALICIA', 1000, nueva))
        self.assertEqual(self.avisa(), [(nueva, 'Galicia', 1000)])

    def test_corregir_guarda_las_dos_y_repetir_no_agrega(self):
        self.poner(('GALICIA', 1000, None))
        for d in (10, 12, 12):
            self.cargar(HOY + timedelta(days=d))
        self.assertEqual((m.Vencimiento.objects.count(), self.avisa()[0][0]), (2, HOY + timedelta(days=12)))

    def test_fechas_malas_y_un_acuerdo_que_no_es(self):
        self.poner(('GALICIA', 1000, None))
        for dia in ('', '2026-02-31', '1990-01-01', '2090-01-01'):
            self.assertEqual(self.cargar(dia).status_code, 400)
        for otro in ('', '0', 'x'):
            self.assertContains(self.client.post(URL, dict(acuerdo=otro, dia=str(HOY))), 'ya no está', status_code=400)
        self.assertFalse(m.Vencimiento.objects.exists())

    def test_dos_iguales_no_se_mezclan(self):
        self.poner(('GALICIA', 1000, None))
        self.cargar(HOY + timedelta(days=9))
        self.poner(('GALICIA', 1000, None), ('GALICIA', 5000, None))
        self.assertEqual(self.avisa(), [])
        self.assertNotContains(self.client.get(URL), 'Cargar vencimiento')
        self.assertContains(self.client.post(URL, dict(acuerdo=acuerdos(self.a)[0]['pk'], dia=str(HOY))), 'dos descubiertos iguales', status_code=400)

    def test_solo_el_dueno_y_cada_cliente_lo_suyo(self):
        self.poner(('GALICIA', 1000, None))
        self.cargar(HOY + timedelta(days=3))
        otro = m.Cliente.objects.create(codigo='zeta', nombre='Otro')
        self.poner(('GALICIA', 7, None), cliente=otro)
        self.assertEqual(acuerdos_por_vencer(otro, HOY, 30), [])
        for rol, codigo in (('operativo', 404), ('dueno', 200)):
            u = get_user_model().objects.create_user(rol, password='inventada-larga-1')
            m.Membresia.objects.create(usuario=u, cliente=self.a, rol=rol)
            self.client.force_login(u)
            self.assertEqual((self.client.get(URL).status_code, self.client.post(URL, dict(acuerdo='0', dia='x')).status_code), (codigo, 400 if codigo == 200 else 404))
            self.assertEqual(self.client.get('/c/zeta/descubiertos/').status_code, 404)
