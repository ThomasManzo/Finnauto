"""«Ventas»: que los cruces sumen lo mismo que «El mes», con ventas inventadas y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date
from decimal import Decimal as D
from unittest.mock import patch

from django.test import TestCase

from datos import models as m
from datos.inicio import ventas_del_mes
from datos.pruebas import test_inicio
from datos.ventas import ONLINE, cruzar, leer_pedido, nombres_de_productos, renglones, repartir, sumar

HOY = test_inicio.HOY
MESES = ['2026-10', '2026-11', '2026-12']


class VentasPrueba(TestCase):
    venta, carga = test_inicio.InicioPrueba.venta, test_inicio.InicioPrueba.carga

    def setUp(self):
        test_inicio.InicioPrueba.setUp(self)

    def vende(self, dia, *productos, cliente=None, **datos):
        """productos: (código, unidades, precio[, estado])"""
        bruto = datos.pop('bruto', sum(D(u) * D(p) for _, u, p, *_ in productos))
        v = self.venta(dia, bruto, cliente, **datos)
        for n, (sku, u, p, *estado) in enumerate(productos):
            m.VentaItem.objects.create(cliente=v.cliente, venta=v, posicion=n, sku=sku, titulo=f'Título {sku}', unidades=u, precio_unitario=p,
                                       moneda=v.moneda, estado=estado[0] if estado else '')
        return v

    def ejemplo(self):
        self.carga('Productos', sku='P-1', producto='Mesa', alias='VIEJO', activo=None)
        self.vende(HOY, ('p1', 2, 100), provincia='Chaco')
        self.vende(HOY, ('VIEJO', 1, 50), ('P2', 3, 10), provincia='Salta', estado='Paquete de 2 productos')
        self.vende(HOY, ('P2', 1, '33.33'), ('P1', 1, '33.33'), ('P3', 1, '33.34', 'Cancelada'), bruto='99.99', provincia='Chaco', estado='Paquete de 3 productos')
        self.vende(HOY, ('P1', 9, 1000), estado='Cancelada', provincia='Chaco')
        self.vende(HOY, ('P1', 9, 1000), estado='pendiente', canal='tiendanube')
        self.vende(HOY, ('P1', 1, 70), estado='pagada', canal='tiendanube', total=60)
        self.vende(date(2026, 11, 30), ('P1', 1, 5), provincia='Chaco')
        self.venta(HOY, 500, canal='mostrador', estado='registrada')
        self.vende(HOY, ('P1', 1, 7777), cliente=self.b)

    def filas(self, desde=date(2026, 11, 1), hasta=HOY):
        return list(renglones(self.a, desde, hasta, nombres_de_productos(self.a)[1]))

    def pantalla(self, consulta='', codigo='a', estado=200):
        r = self.client.get(f'/c/{codigo}/ventas/{consulta}')
        self.assertEqual(r.status_code, estado)
        return r

    def test_todos_los_cruces_suman_lo_mismo_que_el_mes(self):
        self.ejemplo()
        filas = self.filas()
        esperado = ventas_del_mes(self.a, date(2026, 11, 1), HOY)['ARS']
        self.assertEqual(sumar(filas)['plata'], esperado)
        for por in ONLINE:
            for y in set(ONLINE) - {por}:
                g = cruzar(filas, por, y)
                self.assertEqual(sum(v['total']['plata'] for v in g.values()), esperado)
                self.assertEqual(sum(s['plata'] for v in g.values() for s in v['cruce'].values()), esperado)

    def test_que_entra_en_cada_producto(self):
        self.ejemplo()
        g = cruzar(self.filas(), 'producto', 'provincia')
        # El código viejo cuenta con el oficial; lo cancelado, lo no pagado y lo de otro cliente no entran.
        self.assertEqual({k: (v['total']['plata'], v['total']['unidades'], v['total']['ventas']) for k, v in g.items()},
                         {'P1': (D('358.33'), 6, 5), 'P2': (D('63.33'), 4, 2), 'sin-detalle': (D(500), None, 1)})
        self.assertEqual(g['P1']['cruce']['Chaco']['plata'], D('238.33'))
        self.assertEqual(g['P1']['cruce']['sin-dato']['plata'], D(70))

    def test_el_centavo_del_redondeo_no_se_pierde(self):
        # Mercado Libre informa el paquete a un precio que no es la suma exacta de los productos.
        self.vende(HOY, ('A', 1, 1), ('B', 1, 1), ('C', 1, 1), bruto=100, estado='Paquete de 3 productos')
        self.vende(HOY, ('A', 1, 0), bruto=10)
        self.assertEqual(sorted(f['plata'] for f in self.filas()), [D(10), D('33.33'), D('33.33'), D('33.34')])

    def test_lo_que_vale_cero_no_se_lleva_ni_debe_un_centavo(self):
        self.assertEqual(repartir(D('100.01'), [D(50), D(50), D(0)]), [D('50.01'), D(50), D(0)])
        self.assertEqual(repartir(D('0.05'), [D(1)] * 10), [D('0.01')] * 5 + [D(0)] * 5)
        for total, pesos in ((D('99.99'), [D(1), D(2), D(4)]), (D('0.02'), [D(1)] * 3), (D('10.005'), [D(1), D(1)])):
            partes = repartir(total, pesos)
            self.assertEqual((sum(partes), min(partes) >= 0), (total, True))
        # Dos que se cayeron no pueden dejar en menos al que quedó.
        self.vende(date(2026, 11, 3), ('C', 1, 50, 'Cancelada'), ('D', 1, 50, 'Cancelada'), ('GRATIS', 1, 0), bruto=D('99.99'), estado='Paquete de 3 productos')
        self.assertEqual([f['plata'] for f in self.filas()], [D(0)])
        self.assertEqual(sum(f['plata'] for f in self.filas()), ventas_del_mes(self.a, date(2026, 11, 1), HOY)['ARS'])
        m.Venta.objects.all().delete()
        # Sin precios, por unidades; y siempre el mismo reparto, venga como venga de la base.
        self.vende(HOY, ('A', 3, 0), ('B', 1, 0), bruto=100, estado='Paquete de 2 productos')
        self.assertEqual({f['producto']: f['plata'] for f in self.filas()}, {'A': D(75), 'B': D(25)})

    def test_cambiar_de_mes_no_saca_el_filtro(self):
        self.vende(date(2026, 11, 5), ('P1', 1, 5))
        self.vende(HOY, ('P2', 1, 9))
        r = self.pantalla('?producto=P1')
        self.assertContains(r, 'No hubo ventas con esos filtros')
        self.assertNotContains(r, '$ 9,00')
        self.assertEqual(r.context['pedido']['producto'], 'P1')

    def test_una_fecha_de_otro_siglo_no_rompe(self):
        self.vende(date(1999, 12, 5), ('P1', 1, 5))
        self.assertContains(self.pantalla('?desde=1999-12'), 'Todavía no hay ventas cargadas')
        self.vende(HOY, ('P1', 1, 9))
        self.assertContains(self.pantalla('?desde=1999-12'), '$ 9,00')

    def test_dos_productos_con_el_mismo_nombre(self):
        for sku in ('X1', 'X2'):
            self.carga('Productos', sku=sku, producto='Mesa', activo=None)
            self.vende(HOY, (sku, 1, 5), provincia='Chaco')
        r = self.pantalla('?por=provincia&y=producto')
        self.assertEqual(r.context['columnas'], ['Mesa (X1)', 'Mesa (X2)'])
        self.assertContains(r, 'puede diferir en algún peso')

    def test_un_pedido_raro_vuelve_a_lo_normal(self):
        normal = dict(desde='2026-12', hasta='2026-12', por='producto', y='', medida='plata', producto='', provincia='', canal='')
        self.assertEqual(leer_pedido({}, MESES), normal)
        self.assertEqual(leer_pedido(dict(desde='x', hasta='2030-01', por='clave', y='cliente', medida="'; drop"), MESES), normal)
        self.assertEqual(leer_pedido(dict(por='mes', y='mes'), MESES)['y'], '')
        dado_vuelta = leer_pedido(dict(desde='2026-12', hasta='2026-10'), MESES)
        self.assertEqual((dado_vuelta['desde'], dado_vuelta['hasta']), ('2026-10', '2026-12'))

    def test_la_pantalla(self):
        self.ejemplo()
        r = self.pantalla('?desde=2026-11')
        self.assertContains(r, '$ 921,66')
        for texto in ('Mesa', 'Sin detalle de producto', 'el mes no está completo', 'Noviembre 2026 a diciembre 2026'):
            self.assertContains(r, texto)
        self.assertNotContains(r, '7.777')
        r = self.pantalla('?desde=2026-11&por=provincia&y=mes&producto=P1')
        self.assertContains(r, 'Nov 26')
        self.assertContains(r, '$ 358,33')
        self.assertNotContains(r, 'Salta</th>')
        # Un filtro sin ventas sigue puesto y se puede sacar: sacarlo solo mostraría las de los demás.
        r = self.pantalla('?desde=2026-11&provincia=Inventada')
        self.assertContains(r, 'No hubo ventas con esos filtros')
        self.assertContains(r, 'Sacar este filtro')
        self.assertNotContains(r, '$ 921,66')
        self.pantalla('?por=%00&producto=%00&desde=0000-00&y=&medida=1')

    def test_cada_enlace_abre(self):
        self.ejemplo()
        import re
        from html import unescape
        for enlace in set(re.findall(r'href="(\?[^"]*)"', self.pantalla('?desde=2026-11&por=producto&y=provincia').content.decode())):
            self.pantalla(unescape(enlace))

    def test_muchas_columnas_se_juntan_sin_perder_plata(self):
        for n in range(9):
            self.vende(HOY, ('P1', 1, 10 + n), provincia=f'Provincia {n}')
        r = self.pantalla('?por=producto&y=provincia')
        self.assertEqual(r.context['columnas'][-1], 'Los demás')
        self.assertEqual(r.context['pie'], ['$ 18', '$ 17', '$ 16', '$ 15', '$ 14', '$ 13', '$ 33'])
        self.assertEqual(r.context['pie_total'], '$ 126')

    def test_si_no_coincide_con_el_mes_no_muestra_nada(self):
        self.ejemplo()
        with patch('datos.ventas.ventas_del_mes', return_value={'ARS': D(1)}):
            r = self.pantalla()
        self.assertContains(r, 'No mostramos estos números')
        self.assertNotContains(r, 'Mesa')

    def test_solo_aparece_si_hay_ventas_y_en_pesos(self):
        self.assertContains(self.pantalla(), 'Todavía no hay ventas cargadas')
        self.assertNotContains(self.client.get('/c/a/'), '/c/a/ventas/')
        self.vende(HOY, ('P1', 1, 10))
        self.vende(HOY, ('P1', 1, 9999), moneda='USD')
        self.assertContains(self.client.get('/c/a/'), '/c/a/ventas/')
        r = self.pantalla()
        self.assertContains(r, 'Hay 1 venta en otra moneda')
        self.assertNotContains(r, '9.999')
