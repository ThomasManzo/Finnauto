"""Mercado Libre, Mercado Pago y Tiendanube con respuestas inventadas. Ninguna prueba sale a internet."""
import csv
import gzip
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

import openpyxl
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from datos import bajadas as b, conectores, memoria, models as m, permisos
from datos.conectores import preparar as hijo

sys.path.insert(0, str(Path(hijo.__file__).parent))  # Como cuando corre en su propio proceso.
from ingestas import meli_oauth as oauth, meli_ventas as ml, mp_liquidaciones as liquidaciones, mp_saldo, tiendanube as tn  # noqa: E402

AHORA = datetime(2026, 12, 20, 10, tzinfo=ZoneInfo('America/Argentina/Buenos_Aires'))


class Respuesta(io.BytesIO):
    status, headers = 200, {}


class Corte(BaseException):
    """Como si mataran el proceso: ninguna parte del programa lo puede atajar."""


class Api:
    """Contesta como los tres servicios. Trae datos del comprador para comprobar que no se guarden."""

    def __init__(self):
        self.pedidos, self.vencidos, self.renovaciones, self.colgar = [], set(), 0, None
        self.ordenes = [self.orden(1, '2026-12-18', 1000), self.orden(2, '2026-12-19', 500)]
        self.tn_total, self.apertura = '900.00', 1000

    @staticmethod
    def orden(n, dia, precio):
        return dict(id=n, pack_id=None, status='paid', date_closed=dia + 'T10:00:00.000-03:00', date_created=dia + 'T10:00:00.000-03:00',
                    date_last_updated=dia + 'T11:00:00.000-03:00', shipping={'id': 70 + n}, payments=[{'id': 50 + n, 'payer_id': 8}],
                    seller={'id': 77, 'nickname': 'PRIVADO'}, buyer={'nickname': 'PRIVADO', 'first_name': 'PRIVADO'},
                    order_items=[dict(quantity=1, unit_price=precio, sale_fee=9, item=dict(
                        id=f'MLA{n}', title='Lámpara inventada', seller_sku=f'SKU{n}',
                        variation_attributes=[dict(id='COLOR', name='Color', value_name='Rojo')]))])

    def __call__(self, _, pedido, *args, **kwargs):
        url = urllib.parse.urlsplit(pedido.full_url)
        ruta, consulta = url.path, dict(urllib.parse.parse_qsl(url.query))
        self.pedidos.append(ruta)
        if ruta == self.colgar:
            raise Corte()
        if ruta == '/oauth/token':
            return self.permiso(pedido)
        permiso = pedido.get_header('Authorization').removeprefix('Bearer ')
        if permiso in self.vencidos:
            raise urllib.error.HTTPError(pedido.full_url, 401, 'PRIVADO', {}, io.BytesIO(b'PRIVADO'))
        dato = self.contestar(ruta, consulta, pedido)
        return Respuesta(dato if isinstance(dato, bytes) else json.dumps(dato).encode())

    def permiso(self, pedido):
        self.renovaciones += 1
        n = self.renovaciones
        self.ultimo_cuerpo = pedido.data
        return Respuesta(json.dumps(dict(access_token=f'corto-{n}', refresh_token=f'larga-{n}', user_id=77,
                                         expires_in=21600, scope='read offline_access')).encode())

    def contestar(self, ruta, consulta, pedido):
        numero = ruta.split('/')[-1]
        if ruta == '/users/me':
            return dict(id=77, nickname='TIENDA INVENTADA', email='PRIVADO')
        if ruta == '/orders/search':
            return dict(results=self.ordenes, paging=dict(total=len(self.ordenes)))
        if ruta == '/v1/payments/search':
            return dict(results=[])
        if ruta.startswith('/v1/payments/'):
            precio = self.ordenes[int(numero) - 51]['order_items'][0]['unit_price']
            return dict(id=int(numero), status='approved', transaction_amount=precio, payer={'email': 'PRIVADO'},
                        transaction_details=dict(net_received_amount=precio - 100, total_paid_amount=precio),
                        charges_details=[dict(type='fee', name='meli_fee', accounts={'from': 'collector', 'to': 'ml'},
                                              amounts={'original': 100, 'refunded': 0})])
        if ruta.endswith('/costs'):
            return dict(gross_amount=300, receiver={'cost': 0, 'user_id': 8}, senders=[dict(cost=0, save=0, user_id=77)])
        if ruta.startswith('/shipments/'):
            return dict(id=int(numero), status='delivered', logistic_type='fulfillment', substatus=None,
                        receiver_address=dict(state={'id': 'AR-B', 'name': 'Buenos Aires'}, street_name='PRIVADO', receiver_phone='PRIVADO'),
                        status_history={'date_delivered': '2026-12-19T12:00:00.000-03:00'})
        if ruta == '/advertising/advertisers':
            return dict(advertisers=[dict(site_id='MLA', advertiser_id=5)])
        if ruta.endswith('/ads/search'):
            dia = dict(date='2026-12-18', cost=12, clicks=3, total_amount=100)
            if consulta.get('aggregation_type'):
                return dict(results=[dia])
            return dict(results=[dict(item_id='MLA1', metrics=dia)], paging=dict(total=1))
        if '/product_ads/ads/' in ruta:
            return dict(results=[dict(date='2026-12-18', cost=12, clicks=3, total_amount=100)])
        if ruta.endswith('/config'):
            return dict(separator=';' if 'release' in ruta else ',', display_timezone='-03:00', notification_email_list=['PRIVADO'])
        if ruta.endswith('/list'):
            meses = [ml.limites(*mes) for mes in ml.meses(date(2025, 10, 1), date(2026, 12, 19))]
            return [dict(id=i, status='processed', format='CSV', file_name=f'{a.date()}.csv', begin_date=a.isoformat(),
                         end_date=fin.isoformat()) for i, (a, fin) in enumerate(meses)]
        if 'settlement_report' in ruta:
            pago = '51,SETTLEMENT,credit_card,1000,-100,0,900,2026-12-18T10:00:00,2026-12-18T10:00:00,2026-12-19T10:00:00,PRIVADO\n'
            return ('SOURCE_ID,TRANSACTION_TYPE,PAYMENT_METHOD_TYPE,TRANSACTION_AMOUNT,FEE_AMOUNT,TAXES_AMOUNT,REAL_AMOUNT,'
                    'TRANSACTION_DATE,SETTLEMENT_DATE,MONEY_RELEASE_DATE,PAYER_NAME\n' + (pago if '2026-12' in ruta else '')).encode()
        if 'release_report' in ruta:
            inicio = numero[:10]
            saldo = self.apertura if inicio < '2026-12-01' else 900
            filas = [f'{inicio}T00:00:00.000-03:00;;;0;0;{self.apertura};']
            if saldo == 900:
                filas.append('2026-12-05T10:00:00.000-03:00;payout;9;0;100;900;PRIVADO')
            return ('DATE;DESCRIPTION;SOURCE_ID;NET_CREDIT_AMOUNT;NET_DEBIT_AMOUNT;BALANCE_AMOUNT;PAYER_NAME\n' + '\n'.join(filas) + '\n').encode()
        if ruta.endswith('/123/orders'):
            return [dict(id=900, number=10, created_at='2026-12-18T10:00:00-0300', updated_at='2026-12-18T10:00:00-0300', status='open',
                         payment_status='paid', subtotal=self.tn_total, total=self.tn_total, discount='0', contact_name='PRIVADO',
                         payment_details={'installments': 1}, products=[dict(sku='SKU1', name='Lámpara', quantity=1, price=self.tn_total)])]
        raise AssertionError('Pedido inesperado: ' + ruta)


class Base:
    """Reemplaza el proceso aparte por la misma función en este proceso, con internet de mentira."""

    def preparar_todo(self):
        entorno = patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=Fernet.generate_key().decode())
        self.api = Api()
        rescate = TemporaryDirectory()
        self.addCleanup(rescate.cleanup)
        parches = [entorno, patch.object(permisos, 'RESCATE', Path(rescate.name) / 'rescate'), patch.object(b.subprocess, 'run', side_effect=self.proceso),
                   patch('urllib.request.OpenerDirector.open', lambda *a, **k: self.api(*a, **k)),
                   patch.object(oauth, '_llavero', side_effect=AssertionError('Sin llavero en pruebas'))]
        for parche in parches:
            parche.start()
            self.addCleanup(parche.stop)
        self.cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        for fuente in permisos.RENOVABLES:
            permisos.guardar_aplicacion(fuente, '4321', 'clave-de-la-aplicacion')
            permisos.guardar(self.cliente, fuente, self.dato(fuente))
        permisos.guardar(self.cliente, 'tiendanube', dict(access_token='corto-tn', store_id='123', scope='read_orders'))

    @staticmethod
    def dato(fuente, vence=10 ** 10, usuario='77'):
        return dict(access_token='corto-' + fuente, refresh_token='larga-' + fuente, user_id=usuario, scope='offline_access', vence=vence)

    def proceso(self, args, *, env, input, timeout, **resto):
        self.limite = timeout
        carpeta = Path(args[-1])
        for ruta in carpeta.rglob('*'):
            if ruta.is_file():
                self.assertNotIn(b'corto-', ruta.read_bytes())
        self.assertNotIn('corto-', ' '.join(args) + str(env))
        self.assertNotIn(b'larga-', input)
        self.pedido = json.loads((carpeta / 'pedido.json').read_text())
        try:
            with self.modulos_intactos():
                resultado = hijo.principal(carpeta, json.loads(input) if input else {})
        except Corte:
            raise subprocess.TimeoutExpired(args, timeout) from None
        texto = json.dumps(resultado)
        self.assertNotIn('PRIVADO', texto)
        self.assertNotIn('corto-', texto)
        (carpeta / 'resultado.json').write_text(texto)

    @contextmanager
    def modulos_intactos(self):
        import ecommerce
        ecommerce.rechazados.clear()
        with patch.multiple(oauth, access_token=None, estado=None, _aplicacion=None, _llavero=None), patch.object(tn, '_leer'), \
                patch.object(liquidaciones, 'atomico', liquidaciones.atomico), patch.object(mp_saldo, 'atomico', mp_saldo.atomico), \
                patch('time.sleep'):
            yield

    def activar(self, fuente):
        return m.Bajada.objects.create(cliente=self.cliente, fuente=fuente, activa=True)

    def correr(self, bajada, ahora=AHORA, bien=True):
        ok, mensaje = b.correr(bajada, ahora=ahora, forzar=True)
        self.assertEqual(ok, bien, mensaje)
        bajada.refresh_from_db()
        return mensaje

    def guardado(self):
        return b''.join(gzip.decompress(bytes(g.contenido)) for g in m.Guardado.objects.all())


class BajadasEcommerce(Base, TestCase):
    def setUp(self):
        self.preparar_todo()

    def test_las_cinco_de_punta_a_punta(self):
        for fuente in ('mercadolibre', 'tiendanube', 'mercadolibre_publicidad', 'mercadopago', 'mercadopago_saldo'):
            with self.subTest(fuente=fuente):
                bajada = self.activar(fuente)
                self.assertEqual(self.correr(bajada), 'Bajada publicada.')
                self.assertEqual(self.correr(bajada), 'Repetida, sin cambios.')
        self.assertEqual({v.id_externo: v.bruto for v in m.Venta.objects.filter(canal='mercadolibre')}, {'1': 1000, '2': 500})
        self.assertEqual(m.Venta.objects.get(id_externo='1').cargos, -100)
        self.assertEqual(m.Venta.objects.get(canal='tiendanube').total, 900)
        self.assertEqual(m.PublicidadDiaria.objects.get().costo, 12)
        movimiento = m.Movimiento.objects.get()
        self.assertEqual((movimiento.monto, movimiento.referencia), (900, '1'))  # Vinculado con la venta recién bajada.
        self.assertEqual(m.Liberacion.objects.get().debito, 100)
        self.assertEqual(m.SaldoDiario.objects.get(fecha='2026-12-04').disponible, 1000)
        self.assertEqual(m.SaldoDiario.objects.get(fecha='2026-12-19').disponible, 900)
        self.assertNotIn(b'PRIVADO', self.guardado())
        self.assertFalse(m.Corrida.objects.filter(detalle_control__has_key='marca').exists())

    def test_ventas_completa_una_vez_por_dia_y_cortas_el_resto(self):
        ventas = self.activar('mercadolibre')
        self.correr(ventas)
        self.assertFalse(self.pedido['rapida'])
        self.assertEqual(self.limite, 45 * 60)
        self.assertEqual(ventas.proximo_intento, AHORA + timedelta(minutes=30))
        self.api.pedidos.clear()
        self.api.ordenes.append(Api.orden(3, '2026-12-20', 700))
        self.correr(ventas, AHORA + timedelta(minutes=30))
        self.assertTrue(self.pedido['rapida'])
        self.assertEqual(self.limite, 10 * 60)
        self.assertEqual([p for p in self.api.pedidos if p.startswith('/v1/payments/')], ['/v1/payments/53'])
        self.assertEqual(m.Venta.objects.count(), 3)
        for ahora, rapida in ((AHORA.replace(day=21, hour=3), True), (AHORA.replace(day=21, hour=8), False)):
            self.correr(ventas, ahora)
            self.assertEqual(self.pedido['rapida'], rapida)

    def test_corte_por_tiempo_guarda_lo_bajado_y_sigue(self):
        ventas = self.activar('mercadolibre')
        self.api.colgar = '/v1/payments/52'
        self.assertIn('sigue desde ahí', self.correr(ventas, bien=None))
        self.assertEqual((ventas.fallos_seguidos, ventas.proximo_intento), (0, None))
        self.assertTrue(m.Guardado.objects.filter(nombre='orden-1.json').exists())
        self.assertFalse(m.Guardado.objects.filter(nombre__in=['orden-2.json', memoria.MARCA]).exists())
        self.assertFalse(m.Venta.objects.exists())
        # Si no avanza nada, es una falla como cualquier otra.
        self.assertIn('tiempo máximo', self.correr(ventas, bien=False))
        self.assertEqual(ventas.fallos_seguidos, 1)
        self.api.colgar = None
        self.correr(ventas)
        self.assertEqual(m.Venta.objects.count(), 2)

    def test_la_pasada_larga_no_vuelve_a_empezar(self):
        ventas = self.activar('mercadolibre')
        self.correr(ventas)
        manana = AHORA + timedelta(days=1)
        pagos = lambda: [p for p in self.api.pedidos if p.startswith('/v1/payments/5')]
        # Repasa lo reciente aunque no haya cambiado nada, y se corta después de la primera venta.
        self.api.colgar = '/v1/payments/52'
        self.api.pedidos.clear()
        self.assertIn('sigue desde ahí', self.correr(ventas, manana, bien=None))
        self.assertEqual(pagos(), ['/v1/payments/51', '/v1/payments/52'])
        self.api.colgar = None
        self.api.pedidos.clear()
        self.correr(ventas, manana)
        self.assertEqual(pagos(), ['/v1/payments/52'])
        # Al otro día se vuelve a preguntar todo.
        self.api.pedidos.clear()
        with patch.object(memoria.time, 'time', return_value=time.time() + 86400):
            self.correr(ventas, manana + timedelta(days=1))
        self.assertEqual(pagos(), ['/v1/payments/51', '/v1/payments/52'])

    def test_si_se_amplia_el_periodo_no_alcanza_la_rapida(self):
        ventas = self.activar('mercadolibre')
        self.correr(ventas)
        with patch.object(b, 'DESDE', '2025-09-01'):
            self.correr(ventas, AHORA + timedelta(minutes=30))
            self.assertFalse(self.pedido['rapida'])
            self.assertEqual(memoria.leer_marca(self.cliente, 'mercadolibre')['desde'], '2025-09-01')
            self.correr(ventas, AHORA + timedelta(minutes=60))
            self.assertTrue(self.pedido['rapida'])

    def test_si_cambia_la_cuenta_no_se_mezcla(self):
        ventas = self.activar('mercadolibre')
        self.correr(ventas)
        permisos.guardar(self.cliente, 'mercadolibre', self.dato('mercadolibre', usuario='66'))
        self.api.ordenes = [Api.orden(1, '2026-12-18', 1000)]
        antes = m.Venta.objects.count(), m.Guardado.objects.count()
        for minutos in (30, 90):                                  # Ni la primera vez ni al reintentar.
            self.correr(ventas, AHORA + timedelta(minutes=minutos), bien=False)
            self.assertIn('es de otra cuenta', m.Bajada.objects.get(fuente='mercadolibre').motivo)
        self.assertEqual((m.Venta.objects.count(), m.Guardado.objects.count()), antes)
        permisos.guardar(self.cliente, 'mercadolibre', self.dato('mercadolibre'))
        self.correr(ventas, AHORA + timedelta(hours=9))           # Con la de siempre sigue donde estaba.

    def test_saldo_de_otra_cuenta_no_se_suma_a_la_historia(self):
        saldo = self.activar('mercadopago_saldo')
        self.correr(saldo)
        antes = list(m.SaldoDiario.objects.order_by('fecha').values_list('fecha', 'disponible'))
        permisos.guardar(self.cliente, 'mercadopago', self.dato('mercadopago', usuario='66'))
        self.api.apertura = 5000
        self.correr(saldo, AHORA + timedelta(days=1), bien=False)
        self.assertEqual(list(m.SaldoDiario.objects.order_by('fecha').values_list('fecha', 'disponible')), antes)

    def test_ventas_de_antes_sin_estado_por_producto(self):
        """La base guardó ventas cuando el archivo no traía el estado de cada producto: la bajada sigue y lo completa, sin frenarse ni duplicar."""
        ventas = self.activar('mercadolibre')
        # Un paquete con uno de sus dos productos cancelado: es el único caso en que el producto lleva su propio estado.
        self.api.ordenes = [dict(Api.orden(1, '2026-12-18', 1000), pack_id=900), dict(Api.orden(2, '2026-12-18', 500), pack_id=900, status='cancelled', shipping={'id': 71})]
        self.correr(ventas)
        cuantas = m.Venta.objects.count()
        con_estado = sorted(m.VentaItem.todos.values_list('venta__id_externo', 'estado'))
        self.assertTrue(any(estado for _, estado in con_estado))
        m.VentaItem.todos.update(estado='')
        self.correr(ventas, AHORA + timedelta(minutes=30))
        self.assertEqual((m.Venta.objects.count(), sorted(m.VentaItem.todos.values_list('venta__id_externo', 'estado'))), (cuantas, con_estado))

    def test_saldo_corregido_se_avisa_y_no_se_pisa(self):
        saldo = self.activar('mercadopago_saldo')
        self.correr(saldo)
        self.assertEqual(m.Corrida.objects.get(fuente='mercadopago_saldo').detalle_control['saldos_corregidos'], [])
        self.api.apertura = 1100
        m.Guardado.objects.exclude(nombre__startswith='2026-12').delete()
        with patch.object(self.api, 'contestar', side_effect=lambda ruta, *a: Api.contestar(self.api, ruta, *a).replace(b';100;900', b';200;900')
                          if 'release_report/2' in ruta else Api.contestar(self.api, ruta, *a)):
            m.Guardado.objects.all().delete()
            self.correr(saldo)
        corregidos = m.Corrida.objects.get(fuente='mercadopago_saldo').detalle_control['saldos_corregidos']
        self.assertEqual((corregidos[0], corregidos[-1]), ('2025-10-01', '2026-12-04'))
        self.assertEqual(m.SaldoDiario.objects.get(fecha='2026-12-04').disponible, 1000)
        from datos.estado_bajadas import semaforo
        color, motivo = semaforo('mercadopago_saldo', m.Corrida.objects.get(fuente='mercadopago_saldo'), None, [], timezone.now())
        self.assertEqual(color, 'amarillo')
        self.assertIn('desde el 01/10/2025; se conserva el guardado', motivo)

    def test_ventas_que_se_cortaron_tambien_repiten_mercado_pago(self):
        ventas, cobros = self.activar('mercadolibre'), self.activar('mercadopago')
        self.correr(ventas)
        m.Bajada.objects.filter(pk=ventas.pk).update(ultimo_intento=AHORA + timedelta(days=1))  # Se cortó por tiempo: avanzó y no cuenta como falla.
        self.correr(cobros)
        self.assertIsNotNone(cobros.proximo_intento)
        self.correr(ventas, AHORA + timedelta(days=1))
        cobros.refresh_from_db()
        self.assertIsNone(cobros.proximo_intento)

    def test_si_falla_al_anotar_el_exito_no_queda_un_exito(self):
        ventas = self.activar('mercadolibre')
        m.Bajada.objects.filter(pk=ventas.pk).update(fallos_seguidos=2)
        with patch.object(memoria, 'guardar_marca', side_effect=OperationalError('privado')):
            self.correr(ventas, bien=False)
        self.assertEqual((ventas.fallos_seguidos, ventas.ultimo_exito), (3, None))

    def test_si_no_se_publica_no_avanza_la_marca(self):
        ventas = self.activar('mercadolibre')
        with patch.object(b, 'publicar', side_effect=b.Fallo('no se publicó')):
            self.correr(ventas, bien=False)
        self.assertEqual(memoria.leer_marca(self.cliente, 'mercadolibre'), {})
        self.assertTrue(m.Guardado.objects.filter(nombre='orden-1.json').exists())

    def test_ventas_que_se_recuperan_repiten_mercado_pago(self):
        cobros = self.activar('mercadopago')
        self.correr(cobros)
        self.assertEqual(m.Movimiento.objects.get().referencia, '')
        self.assertIsNotNone(cobros.proximo_intento)
        self.correr(self.activar('mercadolibre'))
        cobros.refresh_from_db()
        self.assertIsNone(cobros.proximo_intento)
        self.correr(cobros)
        self.assertEqual(m.Movimiento.objects.get().referencia, '1')

    def test_permiso_rechazado_se_renueva_en_el_proximo_intento(self):
        ventas = self.activar('mercadolibre')
        self.api.vencidos.add('corto-mercadolibre')
        self.assertIn('se renueva', self.correr(ventas, bien=False))
        self.assertEqual(self.api.renovaciones, 0)
        self.correr(ventas)
        self.assertEqual(self.api.renovaciones, 1)
        self.assertEqual(permisos.leer(self.cliente, 'mercadolibre')['refresh_token'], 'larga-1')

    def test_saldo_no_pisa_lo_que_ya_estaba_si_falta_la_memoria(self):
        saldo = self.activar('mercadopago_saldo')
        self.correr(saldo)
        original = m.Corrida.objects.filter(fuente='mp_saldo.csv', es_control=False).latest('pk').original
        texto = gzip.decompress(bytes(original.contenido)).replace(b'2026-12-04,1000.00,,', b'2026-12-04,1000.00,55.00,')
        from datos.adaptadores.csv_ecommerce import importar_archivo
        from datos.integridad import ArchivoMemoria
        self.assertEqual(importar_archivo(self.cliente, ArchivoMemoria('mp_saldo.csv', texto)).estado, 'ok')
        m.Guardado.objects.all().delete()
        self.correr(saldo)
        self.assertEqual(m.SaldoDiario.objects.get(fecha='2026-12-04').a_liberar, 55)
        self.assertGreater(m.Guardado.objects.count(), 15)

    def test_sin_autorizar_ni_bajar(self):
        m.Secreto.objects.filter(nombre='tiendanube-permiso').delete()
        self.assertEqual(self.correr(self.activar('tiendanube'), bien=False), 'Falta autorizar Tiendanube.')
        self.assertEqual(self.api.pedidos, [])

    def test_memoria_y_permisos_no_cruzan_clientes(self):
        self.correr(self.activar('mercadolibre'))
        otro = m.Cliente.objects.create(codigo='otro', nombre='Otro')
        ajena = m.Bajada.objects.create(cliente=otro, fuente='mercadolibre', activa=True)
        self.assertEqual(self.correr(ajena, bien=False), 'Falta autorizar Mercado Libre.')
        with TemporaryDirectory() as carpeta:
            self.assertEqual(memoria.sacar(otro, 'mercadolibre', Path(carpeta)), {})
        self.assertEqual(memoria.leer_marca(otro, 'mercadolibre'), {})

    def test_comparar_cuenta_ventas_con_sus_productos(self):
        self.correr(self.activar('mercadolibre'))
        original = gzip.decompress(bytes(m.Original.objects.get(fuente='ml_ventas.csv').contenido))
        fechas = b.comparar(self.cliente, 'ml_ventas.csv', original)['fechas']
        self.assertEqual([(f['fecha'], f['coinciden'], f['difieren']) for f in fechas], [('2026-12-18', 1, 0), ('2026-12-19', 1, 0)])
        fechas = b.comparar(self.cliente, 'ml_ventas.csv', original.replace(b'SKU1', b'SKU9'))['fechas']
        self.assertEqual([f['difieren'] for f in fechas], [1, 0])

    def test_traer_lo_que_ya_bajo_la_mac(self):
        with TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            cache, reportes = raiz / 'mercadolibre/cache', raiz / 'mercadopago/liquidaciones'
            cache.mkdir(parents=True)
            reportes.mkdir(parents=True)
            (cache / 'orden-1.json').write_text(json.dumps(Api.orden(1, '2026-12-18', 1000)))
            (cache / 'tmpabc').write_text('a medio escribir')
            (reportes / 'ultima-mercadolibre.json').write_text(json.dumps(dict(corrida=AHORA.isoformat(), desde='2025-10-01')))
            for fin in ('05', '19'):
                (reportes / f'2026-12-01_2026-12-{fin}.csv').write_text('SOURCE_ID,REAL_AMOUNT,PAYER_NAME\n1,2,PRIVADO\n')
                (reportes / f'2026-12-01_2026-12-{fin}.config.json').write_text('{}')
            antes = {r: r.read_bytes() for r in raiz.rglob('*') if r.is_file()}
            call_command('memoria', 'traer', cliente='ejemplo', carpeta=carpeta, stdout=io.StringIO())
            self.assertEqual(antes, {r: r.read_bytes() for r in raiz.rglob('*') if r.is_file()})
            self.assertEqual(set(m.Guardado.objects.values_list('nombre', flat=True)),
                             {'orden-1.json', 'ultima.json', 'cuenta.json', '2026-12-01_2026-12-19.csv', '2026-12-01_2026-12-19.config.json'})
            self.assertNotIn(b'PRIVADO', self.guardado())
            self.assertEqual(memoria.leer_marca(self.cliente, 'mercadolibre')['desde'], '2025-10-01')
            permisos.guardar(self.cliente, 'mercadolibre', self.dato('mercadolibre', usuario='66'))
            with self.assertRaisesMessage(CommandError, 'es de otra cuenta'):
                call_command('memoria', 'traer', cliente='ejemplo', carpeta=carpeta, stdout=io.StringIO())
            permisos.guardar(self.cliente, 'mercadolibre', self.dato('mercadolibre'))
            (cache / 'raro-1.json').write_text('{}')
            with self.assertRaisesMessage(CommandError, 'formato inesperado'):
                call_command('memoria', 'traer', cliente='ejemplo', carpeta=carpeta, stdout=io.StringIO())


class PermisosPrueba(Base, TransactionTestCase):
    def setUp(self):
        self.preparar_todo()

    def vencido(self):
        permisos.guardar(self.cliente, 'mercadolibre', self.dato('mercadolibre', time.time() + 600))

    def test_renueva_y_guarda_antes_de_entregar(self):
        self.vencido()
        self.assertEqual(permisos.vigente(self.cliente, 'mercadolibre')['access_token'], 'corto-1')
        self.assertIn(b'refresh_token=larga-mercadolibre', self.api.ultimo_cuerpo)
        self.assertEqual(permisos.leer(self.cliente, 'mercadolibre')['refresh_token'], 'larga-1')
        permisos.vigente(self.cliente, 'mercadolibre')
        self.assertEqual(self.api.renovaciones, 1)

    def test_no_gasta_la_llave_si_no_puede_guardar(self):
        self.vencido()
        with patch.object(permisos, 'guardar_secreto', side_effect=OperationalError('privado')):
            with self.assertRaisesMessage(b.Fallo, 'no se renovó'):
                permisos.vigente(self.cliente, 'mercadolibre')
        self.assertEqual(self.api.renovaciones, 0)

    def test_insiste_si_la_base_se_corta_justo_despues(self):
        self.vencido()
        real, veces = permisos.guardar_secreto, []

        def guardar(*args):
            veces.append(1)
            if len(veces) in (2, 3):
                raise OperationalError('privado')
            return real(*args)
        with patch.object(permisos, 'guardar_secreto', side_effect=guardar), patch('time.sleep'):
            permisos.vigente(self.cliente, 'mercadolibre')
        self.assertEqual((self.api.renovaciones, len(veces)), (1, 4))
        self.assertEqual(permisos.leer(self.cliente, 'mercadolibre')['refresh_token'], 'larga-1')

    def test_si_la_base_no_vuelve_la_llave_nueva_queda_a_salvo(self):
        self.vencido()
        real, veces = permisos.guardar_secreto, []

        def guardar(*args):
            veces.append(1)
            if len(veces) > 1:
                raise OperationalError('privado')
            return real(*args)
        with patch.object(permisos, 'guardar_secreto', side_effect=guardar), patch('time.sleep'), \
                self.assertRaisesMessage(b.Fallo, 'quedó a salvo'):
            permisos.vigente(self.cliente, 'mercadolibre')
        ruta = permisos.lugar_de_rescate(self.cliente, 'mercadolibre')
        self.assertEqual((ruta.stat().st_mode & 0o777, ruta.parent.stat().st_mode & 0o777), (0o600, 0o700))
        self.assertNotIn(b'larga', ruta.read_bytes())
        # La próxima vez se guarda y se usa, sin gastar otra.
        self.assertEqual(permisos.vigente(self.cliente, 'mercadolibre')['refresh_token'], 'larga-1')
        self.assertEqual((self.api.renovaciones, ruta.exists()), (1, False))

    def test_un_reintento_demorado_no_pisa_un_permiso_mas_nuevo(self):
        self.vencido()
        anterior = permisos.huella(permisos.leer(self.cliente, 'mercadolibre'))
        permisos.guardar(self.cliente, 'mercadolibre', dict(self.dato('mercadolibre'), refresh_token='larga-nueva'))
        with self.assertRaises(permisos.Superado):
            permisos.guardar_insistiendo(self.cliente, 'mercadolibre', self.dato('mercadolibre'), anterior=anterior)
        permisos.rescatar(self.cliente, 'mercadolibre', self.dato('mercadolibre'), anterior)
        self.assertEqual(permisos.vigente(self.cliente, 'mercadolibre')['refresh_token'], 'larga-nueva')
        self.assertFalse(permisos.lugar_de_rescate(self.cliente, 'mercadolibre').exists())

    def test_un_rechazo_viejo_no_vence_el_permiso_nuevo(self):
        permisos.vencer(self.cliente, 'mercadolibre', 'corto-de-antes')
        self.assertEqual(permisos.leer(self.cliente, 'mercadolibre')['vence'], 10 ** 10)
        permisos.vencer(self.cliente, 'mercadolibre', 'corto-mercadolibre')
        self.assertEqual(permisos.leer(self.cliente, 'mercadolibre')['vence'], 0)

    def test_la_misma_cuenta_a_la_vez_para_dos_clientes(self):
        otro = m.Cliente.objects.create(codigo='otro', nombre='Otro')
        m.Secreto.objects.filter(nombre='mercadolibre-permiso').delete()
        resultados, juntos = [], threading.Barrier(2)

        def autorizar(cliente):
            juntos.wait()
            try:
                permisos.autorizar(cliente, 'mercadolibre', 'TG-inventado')
                resultados.append('bien')
            except b.Fallo as fallo:
                resultados.append(str(fallo))
            finally:
                connection.close()
        hilos = [threading.Thread(target=autorizar, args=(c,)) for c in (self.cliente, otro)]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join()
        self.assertEqual(sorted(resultados), ['Esa cuenta de Mercado Libre ya es de otro cliente. No se guardó.', 'bien'])
        self.assertEqual(m.Secreto.objects.filter(nombre='mercadolibre-permiso').count(), 1)

    def test_no_se_guarda_dentro_de_otra_operacion(self):
        with transaction.atomic(), self.assertRaises(RuntimeError):
            permisos.guardar(self.cliente, 'mercadolibre', self.dato('mercadolibre'))

    def test_dos_a_la_vez(self):
        from datos.auditoria import conexion_independiente
        self.vencido()
        with conexion_independiente() as otra, patch.object(permisos, 'ESPERA', 0):
            otra.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [f'permiso:{self.cliente.pk}:mercadolibre'])
            with self.assertRaisesMessage(b.Fallo, 'Otro programa'):
                permisos.vigente(self.cliente, 'mercadolibre')
        self.assertEqual(self.api.renovaciones, 0)

    def test_revocado_pide_link_sin_mostrar_nada(self):
        self.vencido()
        error = urllib.error.HTTPError('x', 400, 'x', {}, io.BytesIO(b'{"error":"invalid_grant","message":"larga-mercadolibre"}'))
        with patch.object(self.api, 'permiso', side_effect=error), self.assertRaises(b.Fallo) as fallo:
            permisos.vigente(self.cliente, 'mercadolibre')
        self.assertIn('hay que mandar el link de nuevo', str(fallo.exception))
        self.assertNotIn('larga', str(fallo.exception))

    def comando(self, *args, entrada=''):
        salida = io.StringIO()
        with patch('sys.stdin', io.StringIO(entrada)):
            call_command('permiso', *args, stdout=salida)
        for privado in ('corto-', 'larga-', 'clave-de-la-aplicacion'):
            self.assertNotIn(privado, salida.getvalue())
        return salida.getvalue()

    def test_link_canje_y_estado(self):
        link = self.comando('link', '--fuente', 'mercadopago')
        self.assertIn('client_id=4321', link)
        self.assertIn('platform_id=mp', link)
        m.Secreto.objects.filter(nombre='mercadolibre-permiso').delete()
        self.assertIn('Mercado Libre: falta autorizar.', self.comando('estado', '--cliente', 'ejemplo'))
        salida = self.comando('canjear', '--cliente', 'ejemplo', '--fuente', 'mercadolibre', entrada='ML: TG-inventado\n')
        self.assertIn('autorizada la cuenta 77', salida)
        self.assertIn('se renueva solo', salida)
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='permiso_autorizado').exists())
        with self.assertRaisesMessage(CommandError, 'no corresponde'):
            self.comando('canjear', '--cliente', 'ejemplo', '--fuente', 'mercadopago', entrada='ML:TG-inventado\n')

    def test_cuenta_equivocada_no_se_guarda(self):
        permisos.guardar(self.cliente, 'mercadolibre', self.dato('mercadolibre', usuario='66'))
        with self.assertRaisesMessage(b.Fallo, 'otra cuenta'):
            permisos.autorizar(self.cliente, 'mercadolibre', 'TG-inventado')
        self.assertEqual(permisos.leer(self.cliente, 'mercadolibre')['user_id'], '66')
        permisos.autorizar(self.cliente, 'mercadolibre', 'TG-inventado', cambiar=True)
        otro = m.Cliente.objects.create(codigo='otro', nombre='Otro')
        with self.assertRaisesMessage(b.Fallo, 'ya es de otro cliente'):
            permisos.autorizar(otro, 'mercadolibre', 'TG-inventado')
        self.assertIsNone(permisos.leer(otro, 'mercadolibre'))

    def test_tiendanube_solo_se_copia(self):
        with self.assertRaises(CommandError):
            self.comando('canjear', '--cliente', 'ejemplo', '--fuente', 'tiendanube')
        with patch.object(tn, '_leer', return_value=dict(access_token='corto-copiado', store_id='123', scope='read_orders')):
            self.assertIn('no vence', self.comando('copiar-tiendanube', '--cliente', 'ejemplo', '--llavero', 'ejemplo-mac'))
        self.assertEqual(permisos.leer(self.cliente, 'tiendanube')['access_token'], 'corto-copiado')
        self.assertEqual(self.api.pedidos, [])


class MemoriaPrueba(SimpleTestCase):
    def test_el_recorte_no_cambia_las_cuentas(self):
        api = Api()
        orden = api.ordenes[0]
        crudos = dict(orden=orden, pago=api.contestar('/v1/payments/51', {}, None), envio=api.contestar('/shipments/71', {}, None),
                      costos=api.contestar('/shipments/71/costs', {}, None))
        cortos = {t: json.loads(memoria.limpiar('mercadolibre', t + '-1.json', json.dumps(d).encode())) for t, d in crudos.items()}
        armar = lambda d: ml.armar_venta([d['orden']], [d['pago']], d['envio'], d['costos'], [])
        self.assertEqual(armar(cortos), armar(crudos))
        self.assertNotIn('PRIVADO', json.dumps(cortos))
        self.assertEqual({t: memoria.recortar(d, memoria.MOLDES[t]) for t, d in cortos.items()}, cortos)

    def test_faltante_vacio_e_inesperado(self):
        self.assertEqual(memoria.recortar({'status': None, 'otro': 1}, memoria.MOLDES['envio']), {'status': None})
        with self.assertRaises(ValueError):
            memoria.recortar({'receiver': 'PRIVADO'}, memoria.MOLDES['costos'])
        for nombre in ('../orden-1.json', 'orden', 'a/b.json', '.json'):
            self.assertIsNone(memoria.NOMBRE.fullmatch(nombre))

    def test_el_recorte_de_los_reportes_no_junta_ni_pierde_movimientos(self):
        cabeza = 'SOURCE_ID,REAL_AMOUNT,TRANSACTION_DATE,PAYER_NAME\n'
        filas = ['1,10,2026-12-01T10:00:00,PRIVADO', '1,10,2026-12-01T10:00:00,PRIVADA', '1,10,2026-12-01T10:00:00,PRIVADO', '2,"5,5",2026-12-02T10:00:00,x']
        crudo = (cabeza + '\n'.join(filas) + '\n').encode()
        corto = memoria.limpiar('mercadopago', '2026-12-01_2026-12-19.csv', crudo)
        self.assertNotIn(b'PRIVAD', corto)
        self.assertEqual(memoria.limpiar('mercadopago', '2026-12-01_2026-12-19.csv', corto), corto)
        leer = lambda c: liquidaciones.leer_reporte(c.decode(), {}, (), set())
        self.assertEqual(leer(corto), leer(crudo))
        self.assertEqual(len(leer(corto)), 3)  # Dos iguales salvo el nombre siguen siendo dos; el repetido entero, no.
        libro, excel = openpyxl.Workbook(), io.BytesIO()
        for fila in csv.reader(crudo.decode().splitlines()):
            libro.active.append(fila)
        libro.save(excel)
        corto = memoria.limpiar('mercadopago', '2026-12-01_2026-12-19.xlsx', excel.getvalue())
        leer = lambda c: liquidaciones.leer_archivo(c, 'XLSX', {}, (), set())
        self.assertEqual(leer(corto), leer(excel.getvalue()))
        self.assertNotIn('PRIVAD', str([f for f in openpyxl.load_workbook(io.BytesIO(corto)).active.iter_rows(values_only=True)]))

    def test_reportes_superados(self):
        nombres = {'2026-12-01_2026-12-05.csv', '2026-12-01_2026-12-05.pedido.json', '2026-12-01_2026-12-19.csv',
                   '2026-12-01_2026-12-20.pedido.json', '2026-11-01_2026-11-30.csv'}
        self.assertEqual(memoria.vigentes(nombres), nombres - {'2026-12-01_2026-12-05.csv', '2026-12-01_2026-12-05.pedido.json'})


class ProcesoReal(SimpleTestCase):
    def test_arranca_solo_y_recibe_el_permiso_por_la_entrada(self):
        """El programa de verdad. Una tienda con un número imposible lo frena justo antes de consultar."""
        with TemporaryDirectory() as carpeta:
            (Path(carpeta) / 'pedido.json').write_text(json.dumps(dict(fuente='tiendanube', desde='2026-12-01', hasta='2026-12-02',
                                                                       ahora=AHORA.isoformat(), marca={}, rapida=False)))
            entorno = {k: v for k, v in os.environ.items() if not k.startswith(('FINAUTO_', 'PG', 'DJANGO'))}
            permiso = dict(tiendanube=dict(access_token='corto-tn', store_id='1?', scope=''))
            subprocess.run([sys.executable, hijo.__file__, carpeta], env=entorno, input=json.dumps(permiso).encode(), check=True, timeout=100, capture_output=True)
            resultado = json.loads((Path(carpeta) / 'resultado.json').read_text())
            self.assertIn('Tiendanube', resultado['error'])
            self.assertNotIn('corto', str(resultado))
