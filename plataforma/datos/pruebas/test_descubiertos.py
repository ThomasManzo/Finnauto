"""Cargar cuándo vence un descubierto. Todo inventado y un «hoy» fijo: martes 22 de diciembre de 2026."""
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission

from datos import models as m
from datos.adaptadores.saldos_banco import leer_lecturas, lo_que_da, recordar
from datos.bancos import acuerdos, acuerdos_por_vencer, segun_banco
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

    # --- Lo que el bot ve en la pantalla del banco: disponible menos saldo.

    def pantalla(self, *lecturas, banco='Galicia', cuenta='0001234-5 070-1'):
        carpeta = self.carpeta / 'Bancos' / banco.lower()
        carpeta.mkdir(parents=True, exist_ok=True)
        for n, da in lecturas:
            dia = HOY + timedelta(days=n)
            datos = dict(banco=banco, fecha=str(dia), empresas=[dict(empresa='A', cuenta=cuenta, saldo_actual=-300.5, saldo_disponible=None if da is None else -300.5 + da)])
            (carpeta / f'_SALDOS_{banco}_{dia:%d-%m}.json').write_text(json.dumps(datos))
        return recordar(self.a, self.carpeta)

    def dice(self):
        return [(d['banco'], int(d['anotado']), int(d['da']), d['desde'] and (d['desde'] - HOY).days) for d in segun_banco(self.a, HOY).values()]

    def test_avisa_si_el_banco_lo_saco_y_se_va_al_corregir_la_lista(self):
        self.poner(('GALICIA', 1000, HOY + timedelta(days=3)), ('MACRO', 500, None))
        self.pantalla(*((n, 1000) for n in range(-20, -10)))
        self.assertEqual(self.dice(), [])
        self.pantalla(*((n, 0) for n in range(-10, 0)))
        self.assertEqual(self.dice(), [('Galicia', 1000, 0, -10)])
        r = self.client.get('/c/a/')
        self.assertContains(r, 'Galicia ya no da el descubierto')
        self.assertContains(r, 'Desde el 12 de diciembre')
        self.assertNotContains(r, 'Vence el descubierto de Galicia')
        r = self.client.get(URL)
        self.assertContains(r, 'El banco ya no lo da', 1)
        self.assertContains(r, 'desde el 12/12/2026')
        self.poner(('MACRO', 500, None))
        self.assertEqual(self.dice(), [])

    def test_avisa_si_da_menos_y_si_da_mas_solo_lo_muestra(self):
        self.poner(('GALICIA', 1000, None))
        self.pantalla(*((n, 600) for n in range(-8, 1)))
        self.assertEqual(self.dice(), [('Galicia', 1000, 600, None)])
        self.assertContains(self.client.get('/c/a/'), 'Galicia bajó el descubierto a')
        self.poner(('GALICIA', 400, None))
        self.assertNotContains(self.client.get('/c/a/'), 'bajó el descubierto')
        self.assertContains(self.client.get(URL), 'El banco da')

    def test_lo_que_no_es_firme_no_avisa(self):
        self.poner(('GALICIA', 1000, None))
        self.pantalla(*((n, 1000) for n in range(-20, -2)))
        self.pantalla((-2, 700), (-1, 700), (0, 700))  # Un cheque retenido: pocos días.
        self.assertEqual(self.dice(), [])
        self.pantalla((-2, None), (-1, None), (0, None))  # El banco no mostró el saldo: vale lo último que se vio.
        m.Guardado.objects.all().delete()
        self.pantalla()
        self.assertEqual(self.dice(), [])
        self.assertEqual(lo_que_da(leer_lecturas(self.a), HOY + timedelta(days=30)), {})  # Una lectura vieja tampoco dice nada.

    def test_lecturas_sueltas_en_el_ano_no_son_firmes(self):
        self.poner(('GALICIA', 1000, None))
        self.pantalla((-300, 700), (-150, 700), (0, 700))
        self.assertEqual(self.dice(), [])

    def test_un_banco_que_nunca_lo_sumo_no_se_da_por_caido(self):
        self.poner(('GALICIA', 1000, None))
        self.pantalla((-21, -500), *((n, 0) for n in range(-20, 1)))  # El primer día había un cheque retenido.
        self.assertEqual(self.dice(), [])

    def test_varios_acuerdos_de_una_cuenta_se_comparan_sumados_y_dos_cuentas_no_se_adivinan(self):
        self.poner(('GALICIA', 600, None), ('GALICIA', 400, None))
        self.pantalla(*((n, 1000) for n in range(-8, 1)))
        self.assertEqual(self.dice(), [])
        self.poner(('GALICIA', 5000, None))
        self.assertEqual(len(self.dice()), 1)
        self.pantalla((0, 1000), cuenta='0009999-9 070-9')  # Alcanza con haber visto la otra una vez.
        self.assertEqual(len(self.dice()), 0)

    def test_un_archivo_roto_no_frena_la_importacion(self):
        self.poner(('GALICIA', 1000, None))
        self.pantalla(*((n, 600) for n in range(-8, 0)))
        for n, texto in enumerate(('{', '[]', '{"fecha": "2026-12-22", "banco": "Galicia", "empresas": [{"cuenta": "1", "saldo_actual": "x", "saldo_disponible": 1}]}', '[' * 99999)):
            (self.carpeta / f'_SALDOS_Roto_{n}.json').write_text(texto)
        self.bancos([], [])
        self.assertEqual(self.dice(), [('Galicia', 1000, 600, None)])

    def test_una_cuenta_ilegible_no_tapa_a_las_demas(self):
        self.poner(('GALICIA', 1000, None))
        self.pantalla(*((n, 600) for n in range(-8, 1)))
        for ruta in (self.carpeta / 'Bancos' / 'galicia').glob('*.json'):
            datos = json.loads(ruta.read_text())
            datos['empresas'].insert(0, dict(empresa='B', cuenta='1', saldo_actual='x', saldo_disponible=1))
            ruta.write_text(json.dumps(datos))
        m.Guardado.objects.all().delete()
        self.pantalla()
        self.assertEqual(self.dice(), [('Galicia', 1000, 600, None)])
