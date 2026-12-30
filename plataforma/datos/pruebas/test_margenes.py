"""Márgenes por producto, con datos inventados. Hoy es martes 22 de diciembre de 2026."""
from decimal import Decimal as D

from datos import models as m
from datos.margenes import cuenta, leer_suba, vendido
from datos.pruebas import test_inicio, test_stock
from datos.pruebas.test_inicio import HOY

URL = '/c/a/stock/margenes/'
IVA = D('0.21')


class Margenes(test_inicio.InicioPrueba):
    for _n in ('en', 'producto', 'contenedor'):
        locals()[_n] = getattr(test_stock.StockPrueba, _n)
    del _n

    def preparar(self, costo='10'):
        self.producto()
        self.contenedor(100, real=-30, costo_nacionalizado_unitario_usd=costo)
        for parametro in ('iva_ventas', 'iva_cargos_ml'):
            self.carga('Impuestos_parametros', parametro=parametro, tasa='0.21')
        m.Cotizacion.objects.create(cliente=self.a, origen='dolar.csv', fecha=HOY, tipo='oficial', compra=990, venta=1000, fuente='x')

    def vende(self, unidades=1, bruto=24200, cargos=-2420, envio=-1210, dias=0, sku='P-1', **datos):
        v = self.venta(self.en(dias), 1, **datos)
        m.Venta.objects.filter(pk=v.pk).update(bruto=bruto, cargos=cargos, costo_envio=envio, total=bruto + cargos + envio)
        m.VentaItem.objects.create(cliente=v.cliente, venta=v, posicion=0, sku=sku, unidades=unidades, precio_unitario=D(bruto) / unidades, moneda='ARS')
        return v

    def test_la_cuenta_a_mano(self):
        """24.200 con IVA son 20.000. Le descuentan 3.630 (3.000 sin IVA). Quedan 17.000 y el producto cuesta 10.000: deja 7.000, el 35 %."""
        s = dict(unidades=D(1), venta=D(24200), comision=D(2420), fijo=D(1210))
        c = cuenta(s, D(10000), IVA, IVA, D('0.1'))
        self.assertEqual((round(c['queda'], 2), round(c['margen'], 2), round(c['parte'], 4), round(c['con_suba'], 2), round(c['parte_con_suba'], 4)), (17000, 7000, D('0.35'), 6000, D('0.3')))
        # Con el precio propuesto y el costo nuevo, el porcentaje vuelve a ser el mismo: la comisión acompaña al precio y el envío no.
        p = c['mantener']
        otra = cuenta(dict(s, venta=p, comision=p * D('0.1')), D(11000), IVA, IVA)
        self.assertEqual(round(otra['parte'], 8), D('0.35'))
        self.assertGreater(p, 24200)
        self.assertIsNone(cuenta(s, None, IVA, IVA)['margen'])

    def test_solo_lo_que_quedo_en_pie_y_todo_repartido(self):
        self.preparar()
        self.producto('P-2')
        self.vende()
        self.vende(estado='cancelada')
        self.vende(dias=-40)
        v = self.vende(2, 40000, -4000, -1001)
        m.VentaItem.objects.create(cliente=v.cliente, venta=v, posicion=1, sku='p2', unidades=1, precio_unitario=10000, moneda='ARS')
        suma, _ = vendido(self.a, self.en(-29), HOY)
        self.assertEqual({k: s['unidades'] for k, s in suma.items()}, {'P1': 3, 'P2': 1})
        self.assertEqual(sum(s['venta'] - s['comision'] - s['fijo'] for s in suma.values()), 24200 - 3630 + 40000 - 5001)

    def test_la_pantalla(self):
        self.preparar()
        self.vende()
        self.vende(sku='X9')
        r = self.client.get(URL)
        self.assertEqual((r.context['total']['exacto'], r.context['parte'], r.context['sin_costo'], r.context['pierden']), ('$ 7.000,00', '35,0 %', 1, 0))
        self.assertNotContains(r, 'Precio para mantenerlo')
        r = self.client.get(URL + '?sube=80')
        f = r.context['filas'][0]
        self.assertEqual((f['margen'], f['con_suba'], f['parte_con_suba'], f['pierde_con_suba'], r.context['menos']['exacto'], r.context['pierden_con_suba']), ('$ 7.000', '-$ 1.000', '-5,0 %', True, '$ 8.000,00', 1))
        self.assertContains(self.client.get('/c/a/stock/'), URL)
        for mala in ('x', '-5', '0', '999', '1e2', '1' * 50):
            self.assertEqual(self.client.get(URL, dict(sube=mala, dias=mala)).context['sube'], '')
        self.assertEqual(leer_suba('12,5'), D('0.125'))

    def test_sin_datos_lo_dice(self):
        self.assertEqual(self.client.get(URL).status_code, 404)
        self.producto()
        self.assertContains(self.client.get(URL), 'Falta cargar el IVA')
        self.carga('Impuestos_parametros', parametro='iva_ventas', tasa='0.21')
        self.carga('Impuestos_parametros', parametro='iva_cargos_ml', tasa='0.21')
        self.assertContains(self.client.get(URL), 'Falta el dólar')

    def test_el_operativo_no_ve_margenes(self):
        self.preparar()
        self.vende()
        self.usuario.user_permissions.set([])
        m.Membresia.objects.create(cliente=self.a, usuario=self.usuario, rol='operativo')
        self.assertEqual(self.client.get(URL).status_code, 404)
        self.assertNotContains(self.client.get('/c/a/stock/'), 'margenes')
