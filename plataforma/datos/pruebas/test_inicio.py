"""Inicio y el aspecto nuevo, con datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.staticfiles import finders
from django.test import TestCase

from datos import models as m
from datos.templatetags.colores import tono
from datos.caja_mensual import caja_mes_a_mes
from datos.estado_bajadas import FUENTES
from datos.inicio import cajas, comparar_ventas, corto, linea, por_resolver
from datos.tablas import importe

ZONA = ZoneInfo('America/Argentina/Buenos_Aires')
HOY = date(2026, 12, 22)


class InicioPrueba(TestCase):
    def setUp(self):
        reloj = patch('django.utils.timezone.now', return_value=datetime(2026, 12, 22, 10, tzinfo=ZONA))
        reloj.start()
        self.addCleanup(reloj.stop)
        self.a = m.Cliente.objects.create(codigo='a', nombre='Comercio A')
        self.b = m.Cliente.objects.create(codigo='b', nombre='Comercio B')
        self.usuario = get_user_model().objects.create_user(username='lectura')
        self.usuario.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        self.client.force_login(self.usuario)

    def cuenta(self, entidad='Galicia', cliente=None, moneda='ARS', identificador=None):
        return m.Cuenta.objects.create(cliente=cliente or self.a, identificador=identificador or entidad.lower().replace(' ', '-'),
            clase=m.Cuenta.Clase.values[0], entidad=entidad, moneda=moneda)

    def saldo(self, cuenta, dia, valor):
        galicia = cuenta.entidad == 'Galicia'
        return m.SaldoDiario.objects.create(cliente=cuenta.cliente, cuenta=cuenta, moneda=cuenta.moneda, fecha=dia,
            fuente='galicia_saldo.csv' if galicia else 'mp_saldo.csv', **{'saldo' if galicia else 'disponible': valor})

    def venta(self, dia, bruto, cliente=None, **datos):
        n = m.Venta.objects.count()
        return m.Venta.objects.create(**dict(dict(cliente=cliente or self.a, fuente='ejemplo', tienda='ejemplo', canal='mercadolibre',
            id_externo=f'v{n}', fecha=datetime(dia.year, dia.month, dia.day, 12, tzinfo=ZONA), estado='entregada',
            bruto=bruto, total=bruto, moneda='ARS'), **datos))

    def carga(self, solapa, cliente=None, **datos):
        return m.Carga.objects.create(cliente=cliente or self.a, solapa=solapa, clave=f'k{m.Carga.objects.count()}', datos=datos)

    def deuda(self, vencimiento, pagada=False, importe='100', **datos):
        return self.carga('Deudas', **dict(dict(fecha='2026-12-01', acreedor='Proveedor inventado', concepto='envases', moneda='ARS',
            importe=importe, vencimiento=vencimiento and str(vencimiento), pagada=pagada), **datos))

    def ver(self, consulta='', codigo='a'):
        r = self.client.get(f'/c/{codigo}/{consulta}')
        self.assertEqual(r.status_code, 200)
        return r

    def importado(self, *archivos, fin=None, **datos):
        """Una importación buena de cada archivo: sin eso no se sabe hasta qué día están las ventas."""
        fin = fin or datetime(2026, 12, 22, 8, tzinfo=ZONA)
        for archivo in archivos or ('ml_ventas.csv',):
            m.Corrida.objects.create(**dict(dict(cliente=self.a, fuente=archivo, inicio=fin, fin=fin, estado='ok', parametros=dict(desde='2025-01-01', hasta='2026-01-01')), **datos))
            self.bajada_bien(archivo, fin)

    def bajada_bien(self, archivo, fin, cliente=None):
        """La bajada automática que trae ese archivo dijo que terminó bien. Un archivo suelto no la tiene."""
        for fuente in (f for f, (_, *suyos) in FUENTES.items() if archivo in suyos):
            m.Corrida.objects.update_or_create(cliente=cliente or self.a, fuente=fuente, es_control=True, defaults=dict(inicio=fin, fin=fin, estado='ok'))

    def test_cliente_sin_datos(self):
        r = self.ver()
        self.assertContains(r, 'Este cliente todavía no tiene cuentas con saldo')
        self.assertContains(r, 'Nada pendiente por ahora')
        self.assertNotContains(r, 'class="marco"')
        for opcion in ('ventas', 'pagos'):
            self.ver(f'?primero={opcion}')

    def test_caja_suma_repite_y_no_inventa(self):
        g, mp = self.cuenta(), self.cuenta('Mercado Pago')
        self.saldo(g, HOY - timedelta(days=40), 100)
        self.saldo(g, HOY - timedelta(days=2), 500)
        self.saldo(mp, HOY - timedelta(days=5), 30)
        self.saldo(mp, HOY, -10)
        self.saldo(mp, HOY + timedelta(days=1), 9999)  # Un saldo futuro es un error de carga: no se usa.
        grupo, = cajas(self.a, HOY)
        serie = dict(grupo['serie'])
        self.assertEqual((grupo['total'], grupo['ultimo'], len(serie)), (Decimal(490), HOY, 30))
        self.assertIsNone(serie[HOY - timedelta(days=6)])  # Mercado Pago todavía no tenía saldo.
        self.assertEqual([serie[HOY - timedelta(days=n)] for n in (5, 3, 2, 1, 0)], [130, 130, 530, 530, 490])
        self.assertIsNone(grupo['hace_un_mes'])
        self.assertEqual(grupo['repetidos'], 6)
        r = self.ver()
        self.assertContains(r, '$ 490')
        self.assertContains(r, 'Saldo del 20/12/2026')
        self.assertNotContains(r, 'que 30 días antes')

    def test_caja_monedas_cuenta_sin_saldo_y_cero(self):
        self.saldo(self.cuenta(), HOY, 0)
        self.cuenta('Mercado Pago')
        self.saldo(self.cuenta(moneda='USD', identificador='galicia-usd'), HOY, 70)
        pesos, dolares = sorted(cajas(self.a, HOY), key=lambda g: g['moneda'])
        self.assertEqual((pesos['total'], pesos['faltan'], dolares['total']), (0, ['Mercado Pago'], 70))
        r = self.ver()
        for texto in ('$ 0,00<', 'Falta el saldo de Mercado Pago', 'US$ 70,00<', 'Caja en dólares al 22 de diciembre'):
            self.assertContains(r, texto)

    def test_caja_negativa_y_linea(self):
        g = self.cuenta()
        self.saldo(g, HOY - timedelta(days=1), 100)
        self.saldo(g, HOY, -100)
        r = self.ver()
        self.assertContains(r, 'grande plata rojo')
        # El cero queda en el medio: la línea baja de punta a punta y se escribe el más alto y el más bajo.
        self.assertContains(r, 'y1="50.00" y2="50.00"')
        self.assertContains(r, 'Más alto: <strong class="plata">$ 100,00</strong>, 21 dic')
        self.assertContains(r, 'Más bajo: <strong class="plata">-$ 100,00</strong>, 22 dic')

    def test_linea_no_inventa_dias(self):
        serie = [(HOY, None if v is None else Decimal(v)) for v in (None, 10, 5, None, 0, None)]
        grafico = linea(serie)
        self.assertEqual([len(t['borde'].split()) for t in grafico['tramos']], [2, 2])  # El día suelto se repite: es un punto.
        self.assertEqual([d['y'] for d in grafico['dias']], [None, '100.00', '50.00', None, '0.00', None])
        self.assertEqual(grafico['cero'], '100.00')
        self.assertEqual((linea([(HOY, None)])['tramos'], linea([(HOY, Decimal(0))])['cero']), ([], '100.00'))

    def test_comparacion_con_30_dias_antes_y_mep(self):
        g = self.cuenta()
        self.saldo(g, HOY - timedelta(days=30), 1_000_000)
        self.saldo(g, HOY, 6_200_000)
        for dia, venta in ((HOY - timedelta(days=1), 1000), (HOY, 1100)):
            m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='mep', fecha=dia, compra=venta - 10, venta=venta, fuente='Inventada')
        r = self.ver()
        self.assertContains(r, '<span class="plata">$ 5,2 millones</span> más que 30 días antes, el 22 de noviembre')
        self.assertContains(r, 'US$ 5.636')
        self.assertContains(r, 'subió 10,0%')

    def test_cotizacion_sola_o_vieja(self):
        m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='blue', fecha=HOY - timedelta(days=3), compra=10, venta=10, fuente='Inventada')
        r = self.ver()
        self.assertContains(r, 'Dólar blue al 19/12')
        self.assertNotContains(r, 'subió')
        self.assertNotContains(r, 'Dólar MEP')

    def test_una_cotizacion_mal_cargada_no_se_usa(self):
        g = self.cuenta()
        self.saldo(g, HOY, 1_000_000)
        for dia, compra, venta in ((HOY - timedelta(days=1), 990, 1000), (HOY, 960, 1200)):
            m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='mep', fecha=dia, compra=compra, venta=venta, fuente='Inventada')
        r = self.ver()
        self.assertContains(r, 'Dólar MEP al 21/12')
        self.assertContains(r, 'el del 22/12 vino mal y no se usa')
        self.assertContains(r, 'US$ 1.000')
        self.assertNotContains(r, '1.200,00')
        for compra, venta in ((1100, 1050), (0, 1010), (-5, 1010), (0, 0)):   # Al revés, en cero o negativa.
            with self.subTest(compra=compra):
                m.Cotizacion.objects.filter(fecha=HOY).update(compra=compra, venta=venta)
                self.assertContains(self.ver(), 'Dólar MEP al 21/12')

    def test_vencimientos(self):
        for dias in (-1, 0, 1, 7, 8):
            self.deuda(HOY + timedelta(days=dias), acreedor=f'Proveedor {dias}')
        self.deuda(HOY, pagada=True, acreedor='Pagado')
        self.deuda(None, acreedor='Sin vencimiento')
        r = self.ver('?primero=pagos')
        self.assertEqual([a['grave'] for a in r.context['avisos']], [True, True, True, False])
        titulos = ' '.join(a['titulo'] for a in r.context['avisos'])
        self.assertIn('Proveedor 7', titulos)
        self.assertNotIn('Proveedor 8', titulos)
        self.assertContains(r, 'Venció ayer, el 21 de diciembre')
        self.assertContains(r, 'Vencida ayer')
        self.assertEqual((r.context['pagos_total'], [s['exacto'] for s in r.context['pagos_sumas']]), (6, ['$ 600,00']))
        self.assertEqual(r.context['pagos'][-1]['quien'], 'Sin vencimiento')
        self.assertNotContains(r, 'Pagado')

    def test_avisos_se_cortan_en_cinco(self):
        for n in range(7):
            self.deuda(HOY + timedelta(days=3), acreedor=f'Proveedor {n}')
        r = self.ver()
        self.assertEqual((len(r.context['avisos']), r.context['avisos_mas']), (5, 2))
        self.assertContains(r, '<summary>Y 2 más</summary>')
        # Los urgentes se ven todos, aunque sean más de cinco.
        for n in range(6):
            self.deuda(HOY, acreedor=f'Urgente {n}')
        r = self.ver()
        self.assertEqual(([a['grave'] for a in r.context['avisos']], r.context['avisos_mas']), ([True] * 6, 7))

    def test_contenedores(self):
        base = dict(proveedor='X', llegada_real=None, estado='en camino')
        self.carga('Contenedores', **dict(base, contenedor='ATRASADO', llegada_estimada='2026-12-21'))
        self.carga('Contenedores', **dict(base, contenedor='LLEGA-HOY', llegada_estimada='2026-12-22'))
        self.carga('Contenedores', **dict(base, contenedor='RECIBIDO', llegada_estimada='2026-12-01', llegada_real='2026-12-02'))
        self.carga('Contenedores', **dict(base, contenedor='NACIONALIZADO', llegada_estimada='2026-12-01', estado='Nacionalizado'))
        for estado, contenedor in (('previsto', 'P'), ('pagado', 'Q'), (None, 'R')):
            self.carga('Contenedor_pagos', id=contenedor, fecha='2026-12-20', contenedor=contenedor, concepto='saldo',
                       moneda='USD', importe='50', estado=estado)
        r = self.ver()
        self.assertEqual([str(a['titulo']) for a in r.context['avisos']],
                         ['Contenedor P: <span class="plata">US$ 50,00</span>', 'Contenedor ATRASADO: pasó la fecha de llegada'])
        self.assertContains(r, 'Estaba previsto hace 2 días')
        self.assertContains(r, '2 contenedores')
        self.assertEqual(r.context['llegada'], HOY)

    def test_fuentes_agrupadas(self):
        fuentes = [SimpleNamespace(nombre=f'Fuente {n}', color=c, motivo='Motivo')
                   for n, c in enumerate(('rojo', 'rojo', 'amarillo', 'verde'))]
        avisos = por_resolver(self.a, fuentes, [], [], HOY)
        self.assertEqual([(a['titulo'], a['grave']) for a in avisos],
                         [('2 fuentes no se están actualizando', True), ('Fuente 2 necesita una mirada', False)])

    def test_numeros_iguales_a_el_mes_y_comparacion(self):
        self.venta(date(2026, 11, 5), 100)
        self.venta(date(2026, 11, 25), 5000)
        self.venta(date(2026, 12, 3), 150)
        self.venta(date(2026, 12, 4), 70, estado='cancelada')
        self.venta(date(2026, 12, 22), 80)
        self.importado()
        inicio = self.ver('?primero=ventas').context['ventas_mes']
        mes = {i['tecnico']: i['valor'] for i in self.client.get('/c/a/mes/?mes=2026-12').context['arriba']}
        for nombre, tecnico in (('ventas', 'venta_sin_canceladas_ni_devueltas'), ('neto', 'neto_cobrado_total'), ('publicidad', 'publicidad_mes')):
            self.assertEqual(inicio[nombre]['exacto'], mes[tecnico])
        # Hoy no entra en la comparación, tampoco lo vendido en noviembre después del 21.
        self.assertEqual(inicio['comparacion'], '50% más que en noviembre, del 1 al 21.')

    def comparar(self):
        return comparar_ventas(self.a, date(2026, 12, 1), HOY, HOY)

    def test_comparacion_solo_con_canales_completos(self):
        self.venta(date(2026, 11, 5), 100)
        self.venta(date(2026, 11, 6), 1000, canal='tiendanube', estado='paid')
        self.venta(date(2026, 12, 3), 150)
        self.assertEqual(self.comparar(), '')                     # Sin importaciones no se sabe hasta cuándo hay datos.
        self.importado()
        self.assertEqual(self.comparar(), '50% más que en noviembre, del 1 al 21, sin contar Tiendanube.')
        self.importado('tn_ordenes.csv', fin=datetime(2026, 12, 15, 8, tzinfo=ZONA))
        self.assertIn('sin contar Tiendanube', self.comparar())   # Una importación vieja no alcanza.
        self.importado('tn_ordenes.csv')
        self.assertEqual(self.comparar(), '86% menos que en noviembre, del 1 al 21.')
        self.importado('tn_ordenes.csv', fin=datetime(2026, 12, 22, 9, tzinfo=ZONA), estado='fallo')
        self.assertNotIn('sin contar', self.comparar())           # Un intento fallido no guarda nada: lo de antes sigue completo.
        self.importado('tn_ordenes.csv', fin=datetime(2026, 12, 22, 10, tzinfo=ZONA), rechazadas=2)
        self.assertIn('sin contar Tiendanube', self.comparar())

    def test_una_bajada_de_ayer_no_vio_la_tarde(self):
        self.venta(date(2026, 11, 5), 100)
        self.venta(date(2026, 12, 21), 150)
        self.importado(fin=datetime(2026, 12, 21, 10, tzinfo=ZONA))
        self.assertEqual(self.comparar(), '')
        self.importado(fin=datetime(2026, 12, 22, 0, 10, tzinfo=ZONA))
        self.assertEqual(self.comparar(), '50% más que en noviembre, del 1 al 21.')

    def test_mostrador_de_un_mes_todavia_sin_cargar(self):
        for canal in ('mercadolibre', 'mostrador'):
            for dia in (1, 3, 5):
                self.venta(date(2026, 11, dia), 100, canal=canal)
        self.venta(date(2026, 12, 3), 300)
        self.importado('ml_ventas.csv', 'Ventas_mostrador')
        corte = date(2026, 12, 5)
        self.assertEqual(comparar_ventas(self.a, date(2026, 12, 1), corte, HOY), 'Igual que en noviembre, del 1 al 5, sin contar Mostrador.')

    def test_dolar_del_mes_en_cero_no_se_usa(self):
        for dia, compra in ((1, 1000), (2, 0)):
            m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='oficial', fecha=date(2026, 12, dia), compra=compra, venta=1100, fuente='Inventada')
        from datos.resumen import indicadores_mes
        d, = [i for i in indicadores_mes(self.a, '2026-12') if i['nombre'] == 'dolar_oficial_comprador']
        self.assertEqual((d['valor'], d['fecha']), (1000, date(2026, 12, 1)))

    def test_comparacion_mostrador_sin_cargar(self):
        self.venta(date(2026, 11, 5), 100)
        self.venta(date(2026, 11, 5), 900, canal='mostrador')
        self.venta(date(2026, 12, 3), 100)
        self.importado('ml_ventas.csv', 'Ventas_mostrador')
        self.assertEqual(self.comparar(), 'Igual que en noviembre, del 1 al 21, sin contar Mostrador.')
        self.venta(date(2026, 12, 4), 1900, canal='mostrador')
        self.assertIn('sin contar Mostrador', self.comparar())     # Un solo día por mes: el resto puede estar sin cargar.
        for mes in (11, 12):
            for dia in (6, 12, 18):
                self.venta(date(2026, mes, dia), 100 * (mes - 10), canal='mostrador')
        self.assertEqual(self.comparar(), '100% más que en noviembre, del 1 al 21.')

    def test_un_archivo_nuevo_con_dias_que_faltan_no_alcanza(self):
        """Lo importado hoy puede no traer todo el período: la fecha de la importación no lo prueba."""
        for mes in (11, 12):
            for dia in range(1, 22):
                self.venta(date(2026, mes, dia), 10 * (mes - 10))
        fin = datetime(2026, 12, 22, 8, tzinfo=ZONA)
        suelto = lambda desde, hasta: m.Corrida.objects.create(cliente=self.a, fuente='ml_ventas.csv', inicio=fin, fin=fin, estado='ok', parametros=dict(desde=desde, hasta=hasta))
        suelto('2026-10-01', '2026-12-10')
        self.assertEqual(self.comparar(), '')                       # Llega hasta el 10.
        suelto('2026-11-08', '2026-12-21')
        self.assertEqual(self.comparar(), '')                       # Empieza con noviembre ya andando.
        suelto('2026-10-01', '2026-12-21')
        self.assertEqual(self.comparar(), '100% más que en noviembre, del 1 al 21.')
        m.Venta.objects.filter(fecha__date__gte=date(2026, 11, 5), fecha__date__lte=date(2026, 11, 9)).delete()
        self.assertEqual(self.comparar(), '')                       # Cinco días seguidos sin nada en el medio.
        self.bajada_bien('ml_ventas.csv', fin)
        self.assertIn('más que en noviembre', self.comparar())      # Con la bajada entera, no vender esos días es un dato.

    def test_caja_un_solo_saldo_y_dias_repetidos(self):
        g = self.cuenta()
        self.saldo(g, HOY, 100)
        r = self.ver()
        self.assertContains(r, 'últimos 30 días: hay saldo de 1<')
        self.assertNotContains(r, 'Más bajo')
        self.saldo(g, HOY - timedelta(days=30), 80)                # El día 31 solo sirve para comparar: no está en el gráfico.
        self.assertEqual(cajas(self.a, HOY)[0]['repetidos'], 29)
        self.saldo(g, HOY - timedelta(days=60), 70)
        self.assertEqual(cajas(self.a, HOY)[0]['repetidos'], 29)
        r = self.ver()
        self.assertContains(r, 'últimos 30 días<')
        self.assertContains(r, 'Con un saldo repetido', count=29)

    def test_falta_pagar_avisa_lo_dudoso_y_junta_monedas(self):
        self.deuda(HOY + timedelta(days=20), moneda='ars')
        self.deuda(HOY + timedelta(days=20), importe='50', fecha_pago='2026-12-10')
        self.deuda(HOY + timedelta(days=20), importe='1', concepto=None)
        self.carga('Contenedor_pagos', id='P', fecha='2026-12-20', contenedor='C1', concepto='saldo', moneda='USD', importe='30', estado='previsto')
        for vista in ('', '?primero=pagos'):
            r = self.ver(vista)
            self.assertEqual([s['exacto'] for s in r.context['pagos_sumas']], ['$ 151,00', 'US$ 30,00'])
            self.assertContains(r, 'Incluye <span class="plata">$ 50,00</span> de deudas con fecha de pago cargada')
            self.assertContains(r, 'Incluye <span class="plata">US$ 30,00</span> de pagos previstos para una fecha que ya pasó')

    def test_el_logo_conserva_el_cliente(self):
        self.assertContains(self.ver(codigo='b'), '<a class="logo" href="/c/b/"')

    def test_comparacion_sin_base(self):
        self.venta(date(2026, 12, 1), 10)
        self.assertEqual(comparar_ventas(self.a, date(2026, 12, 1), date(2026, 12, 1), HOY), '')
        self.assertEqual(comparar_ventas(self.a, date(2026, 12, 1), date(2026, 12, 1), date(2026, 12, 1)), '')
        self.assertEqual(comparar_ventas(self.a, date(2026, 3, 1), date(2026, 3, 30), date(2026, 4, 2)), '')

    def test_no_mezcla_clientes_y_escapa(self):
        self.saldo(self.cuenta(cliente=self.b), HOY, 777)
        self.venta(HOY, 888, cliente=self.b)
        self.carga('Deudas', cliente=self.b, fecha='2026-12-01', acreedor='DEL-OTRO', concepto='x', moneda='ARS', importe='999',
                   vencimiento='2026-12-22', pagada=False)
        self.deuda(HOY, acreedor='<b>malo</b>')
        r = self.ver()
        for ajeno in ('777', '888', 'DEL-OTRO', '999', '<b>malo'):
            self.assertNotContains(r, ajeno)
        self.assertContains(r, '&lt;b&gt;malo')

    def test_cookie_y_registro(self):
        self.assertNotIn('ver_primero', self.ver('?primero=cualquiera').cookies)
        r = self.ver('?primero=pagos')
        self.assertTrue(r.cookies['ver_primero']['httponly'])
        self.assertEqual(self.ver().context['primero'], 'pagos')
        self.client.cookies['ver_primero'] = '"><script>'
        self.assertEqual(self.ver().context['primero'], 'caja')
        self.assertTrue(m.RegistroAcceso.objects.filter(cliente=self.a, accion='consulta').exists())

    def test_formatos(self):
        self.assertEqual([corto(Decimal(n), 'ARS') for n in ('999999.6', '1000000', '-28700000', '1040000', '12.4')],
                         ['$ 1.000.000', '$ 1 millón', '-$ 28,7 millones', '$ 1 millón', '$ 12'])
        self.assertEqual([(i['corto'], i['exacto']) for i in (importe(None if n is None else Decimal(n), 'ARS') for n in
                          ('1234.5', '12345678.9', '58000000', '-57990000.5', None))],
                         [('$ 1.234,50', '$ 1.234,50'), ('$ 12,3 M', '$ 12.345.678,90'), ('$ 58 M', '$ 58.000.000,00'),
                          ('-$ 58 M', '-$ 57.990.000,50'), ('Sin dato', 'Sin dato')])

    def test_colores_dicen_lo_mismo_que_los_numeros(self):
        self.assertEqual([tono(t) for t in ('-$ 1,00', '$ 1,00', '$ 0,00', '-$ 0,00', 'Sin dato', '—', None)],
                         ['rojo', 'verde', '', '', '', '', ''])
        g = self.cuenta()
        self.saldo(g, HOY - timedelta(days=30), 100)
        self.saldo(g, HOY, 40)
        self.venta(date(2026, 11, 2), 100)
        self.venta(date(2026, 12, 3), 150)
        self.deuda(HOY)
        self.importado()
        r = self.ver()
        self.assertContains(r, 'class="cambio baja"><span class="plata">$ 60</span> menos que 30 días antes')
        self.assertContains(r, 'class="cambio sube">50% más que en noviembre')
        self.assertContains(r, 'caja resolver urgente')
        self.assertContains(r, 'class="linea baja"')
        self.assertContains(r, f'class="cuantos">{r.context["avisos_total"]}<')

    def test_un_solo_aviso_por_contenedor(self):
        self.carga('Contenedores', proveedor='X', contenedor='El ATRASADO', llegada_estimada='2026-12-20', llegada_real=None, estado='en camino')
        for dias in (0, 3):
            self.carga('Contenedor_pagos', id=str(dias), fecha=str(HOY + timedelta(days=dias)), contenedor=' el  atrasado', concepto='saldo',
                       moneda='USD', importe='50', estado='previsto')
        r = self.ver()
        aviso, = r.context['avisos']
        self.assertEqual((aviso['grave'], len(aviso['lineas']), [a for _, a in aviso['enlaces']]),
                         (False, 3, ['Ver los contenedores', 'Ver el pago']))
        self.assertEqual(r.context['avisos_total'], 1)
        for texto in ('Pasó la fecha de llegada: se esperaba', '<span class="plata">US$ 50,00</span>: Saldo. Está previsto hoy'):
            self.assertContains(r, texto)

    def test_por_liberar_va_al_lado_y_no_se_suma(self):
        mp = self.cuenta('Mercado Pago')
        self.saldo(mp, HOY, 100)
        self.movimiento(mp, date(2026, 12, 20), 7_500_000, None, fuente='mp_movimientos.csv', fecha_acreditacion=date(2026, 12, 20),
                        liberado_en=datetime(2026, 12, 28, 12, tzinfo=ZONA))
        r = self.ver()
        grupo, = r.context['cajas']
        self.assertEqual((grupo['total'], [l['corto'] for l in grupo['liberar']]), (100, ['$ 7,5 M']))
        del_mes, = [i for i in self.client.get('/c/a/mes/?mes=2026-12').context['arriba'] if i['tecnico'] == 'mp_a_liberar']
        self.assertEqual(grupo['liberar'][0]['exacto'], del_mes['valor'])
        self.assertContains(r, 'No está sumado en la caja')

    def movimiento(self, cuenta, dia, monto, saldo, orden=1, **datos):
        n = m.Movimiento.objects.count()
        corrida, _ = m.Corrida.objects.get_or_create(cliente=cuenta.cliente, fuente='galicia_movimientos.csv', es_control=False, defaults=dict(estado='ok',
            inicio=datetime(2026, 12, 1, tzinfo=ZONA), fin=datetime(2026, 12, 1, tzinfo=ZONA)))
        self.bajada_bien('galicia_movimientos.csv', datetime(2026, 12, 1, tzinfo=ZONA), cuenta.cliente)
        return m.Movimiento.objects.create(**dict(dict(cliente=cuenta.cliente, cuenta=cuenta, corrida=corrida, moneda='ARS', fecha=dia, clave=f'm{n}',
            fuente='galicia_movimientos.csv', descripcion='x', monto=monto, saldo=saldo, orden_origen=orden, tipo='otro'), **datos))

    def test_caja_mes_a_mes(self):
        g = self.cuenta()
        self.movimiento(g, date(2026, 11, 3), 40, 140)
        self.movimiento(g, date(2026, 11, 3), -10, 130, 2)
        self.movimiento(g, date(2026, 12, 1), 5, 135)
        tabla, = caja_mes_a_mes(self.a, '2026-12', ['2026-10', '2026-11', '2026-12'])
        self.assertEqual([[c[k] for k in ('nombre', 'empezo', 'entro', 'salio', 'termino', 'diferencia')] for c in tabla['meses']],
                         [['Noviembre', 100, 40, -10, 130, 0], ['Diciembre', 130, 5, 0, 135, 0]])
        r = self.client.get('/c/a/mes/?mes=2026-12')
        self.assertContains(r, 'Saldo al terminar')
        self.assertNotContains(r, 'Diferencia sin explicar')
        # Falta un movimiento en el medio: no se tapa.
        self.movimiento(g, date(2026, 12, 2), 1, 236)
        r = self.client.get('/c/a/mes/?mes=2026-12')
        self.assertContains(r, 'Diferencia sin explicar')
        self.assertContains(r, 'Diciembre: Galicia, <strong class="plata">$ 100,00</strong>.')
        self.assertEqual(r.context['caja_meses'][0]['meses'][-1]['diferencia'], 100)
        # Una cuenta de la que no hay datos todavía: no se arma una caja a medias.
        self.cuenta('Mercado Pago')
        self.assertEqual(caja_mes_a_mes(self.a, '2026-12', ['2026-12']), [])

    def libera(self, cuenta, dia, credito=0, debito=0, descripcion='payment'):
        n = m.Liberacion.objects.count()
        inicio = datetime(2026, 12, 1, tzinfo=ZONA)
        m.Corrida.objects.get_or_create(cliente=cuenta.cliente, fuente='mp_liberaciones.csv', es_control=False, defaults=dict(estado='ok', inicio=inicio, fin=inicio))
        self.bajada_bien('mp_liberaciones.csv', inicio, cuenta.cliente)
        return m.Liberacion.objects.create(cliente=cuenta.cliente, cuenta=cuenta, moneda='ARS', fuente='mp_liberaciones.csv', clave=f'l{n}', fecha=dia, descripcion=descripcion,
            instante=datetime(dia.year, dia.month, dia.day, 9, tzinfo=ZONA), credito=credito, debito=debito, saldo=0)

    def dos_cuentas(self):
        g, mp = self.cuenta(), self.cuenta('Mercado Pago')
        self.movimiento(g, date(2026, 10, 30), 1, 100)
        self.libera(mp, date(2026, 10, 30), 1)
        for dia, valor in ((date(2026, 10, 31), 500), (date(2026, 11, 30), 440), (HOY, 440)):
            self.saldo(mp, dia, valor)
        return g, mp

    def test_un_pase_que_cruza_de_mes_no_es_una_diferencia(self):
        g, mp = self.dos_cuentas()
        self.libera(mp, date(2026, 11, 30), debito=60, descripcion='payout')
        self.movimiento(g, date(2026, 12, 1), 60, 160)
        tabla, = caja_mes_a_mes(self.a, '2026-12', ['2026-11', '2026-12'])
        self.assertEqual([[c[k] for k in ('empezo', 'entro', 'salio', 'pases', 'termino', 'diferencia', 'no_cierran')] for c in tabla['meses']],
                         [[600, 0, 0, -60, 540, 0, []], [540, 0, 0, 60, 600, 0, []]])
        self.assertIn('Pases propios que cruzan de mes', [f['nombre'] for f in tabla['filas']])

    def test_dos_errores_opuestos_no_se_tapan(self):
        g, mp = self.dos_cuentas()
        self.movimiento(g, date(2026, 11, 10), 5, 125)                # Sobran 20 en Galicia…
        self.libera(mp, date(2026, 11, 10), debito=40)                # …y faltan 20 en Mercado Pago.
        c = caja_mes_a_mes(self.a, '2026-11', ['2026-11'])[0]['meses'][0]
        self.assertEqual((c['diferencia'], c['no_cierran']), (0, [('Galicia', '$ 20,00'), ('Mercado Pago', '-$ 20,00')]))

    def test_un_mes_sin_bajada_no_termina_con_el_saldo_viejo(self):
        g, mp = self.dos_cuentas()
        m.Corrida.objects.update(fin=datetime(2026, 11, 5, tzinfo=ZONA))
        m.SaldoDiario.objects.exclude(fecha=date(2026, 10, 31)).delete()
        c = caja_mes_a_mes(self.a, '2026-11', ['2026-11'])[0]['meses'][0]
        self.assertEqual((c['empezo'], c['termino'], c['diferencia'], len(c['avisos'])), (600, None, None, 2))
        c = caja_mes_a_mes(self.a, '2026-10', ['2026-10'])[0]['meses'][0]
        self.assertEqual(c['avisos'], ['Galicia tiene datos desde el 30/10.', 'Mercado Pago tiene datos desde el 30/10.'])

    def test_por_liberar_en_cero_sin_dato_y_con_dos_cuentas(self):
        self.saldo(self.cuenta('Mercado Pago', identificador='uno'), HOY, 100)
        self.cuenta('Mercado Pago', identificador='dos')
        self.saldo(self.cuenta(), HOY - timedelta(days=30), 5)
        r = self.ver()
        grupo, = r.context['cajas']
        self.assertEqual([(l['cuenta'], l['sin_dato'], l.get('exacto')) for l in grupo['liberar']], [('dos', True, None), ('uno', False, '$ 0,00')])
        self.assertContains(r, 'Falta el saldo de esta cuenta')
        self.assertContains(self.client.get('/c/a/mes/?mes=2026-12'), '<span> · uno</span>')

    def test_lo_repetido_va_punteado(self):
        serie = [(HOY + timedelta(days=n), Decimal(n)) for n in range(4)]
        partes = linea(serie, repite={HOY + timedelta(days=2)})['tramos'][0]['partes']
        self.assertEqual([(p['repite'], len(p['borde'].split())) for p in partes], [(False, 2), (True, 2), (False, 2)])
        g = self.cuenta()
        self.saldo(g, HOY - timedelta(days=5), 5)
        self.saldo(g, HOY, 5)
        self.assertContains(self.ver(), 'class="repite"')

    def test_todo_viejo_se_avisa(self):
        self.saldo(self.cuenta(), HOY - timedelta(days=9), 5)
        self.saldo(self.cuenta('Mercado Pago'), HOY - timedelta(days=9), 5)
        self.assertEqual([c['vieja'] for c in cajas(self.a, HOY)[0]['cuentas']], [True, True])

    def test_el_mes_cuatro_arriba_y_el_resto_plegado(self):
        self.venta(date(2026, 12, 3), 150)
        self.saldo(self.cuenta('Mercado Pago'), HOY, 10)
        r = self.client.get('/c/a/mes/?mes=2026-12')
        (moneda, filas), = r.context['destacados']
        self.assertEqual((moneda, filas[0]['titulo'], filas[1]['titulo']), ('ARS', 'Ventas', 'Ventas menos comisiones y envíos'))
        arriba = {i['tecnico'] for i in r.context['arriba']}
        vistos = [i['tecnico'] for grupo in ('destacados', 'grupos_arriba') for _, f in r.context[grupo] for i in f]
        vistos += [i['tecnico'] for g in ('publicidad_mes', 'dolar') for i in r.context[g]]
        self.assertEqual((set(vistos), len(vistos)), (arriba, len(r.context['arriba'])))  # Ningún número se perdió ni se repite.
        self.assertContains(r, '<button id="ver-mes">Ver mes</button>')  # Sin JavaScript el mes se cambia con el botón.
        for prohibido in ('Te quedó', 'quedó del mes', 'anancia'):
            self.assertNotContains(r, prohibido)

    def test_menu(self):
        r = self.ver()
        for texto in ('Conexiones', 'Solo para vos', 'aria-pressed="false"', 'Cerrar sesión', 'Mercadería en camino'):
            self.assertContains(r, texto)
        self.assertNotContains(self.client.get('/estado/'), 'Estado de las bajadas')

    def test_nada_sale_a_otro_sitio(self):
        paginas = [self.client.get(u).content.decode() for u in
                   ('/c/a/', '/c/a/caja/', '/c/a/stock/', '/c/a/mes/', '/c/a/ventas/', '/c/a/tablas/', '/c/a/tablas/ventas/', '/c/a/historial/', '/estado/')]
        self.client.logout()
        paginas.append(self.client.get('/cuentas/entrar/').content.decode())
        carpeta = Path(finders.find('datos/estilo.css')).parent
        for texto in paginas:
            self.assertFalse(re.findall(r'(?:src|href|action)="(?:https?:)?//', texto))
            for archivo in re.findall(r'(?:src|href)="/static/([^"]+)"', texto):
                self.assertTrue(finders.find(archivo), archivo)
        estilo = (carpeta / 'estilo.css').read_text()
        self.assertNotIn('http', estilo)
        for letra in re.findall(r'url\("([^"]+)"\)', estilo):
            self.assertTrue((carpeta / letra).is_file())
