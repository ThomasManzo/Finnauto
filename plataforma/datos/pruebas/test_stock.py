"""Stock, con datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import datetime, timedelta
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import CommandError

from datos import models as m
from datos.pruebas.test_inicio import HOY, InicioPrueba as Base, ZONA
from datos.stock import calcular, codigo


class StockPrueba(Base):
    def en(self, dias):
        return HOY + timedelta(days=dias)

    def producto(self, sku='P-1', **datos):
        return self.carga('Productos', **dict(dict(sku=sku, producto=f'Producto {sku}', alias=None, activo=None), **datos))

    def conteo(self, unidades, dias=-10, sku='P-1', **datos):
        return self.carga('Stock_conteo', **dict(dict(fecha=str(self.en(dias)), sku=sku, unidades=str(unidades)), **datos))

    def vende(self, unidades, dias=0, sku='P-1', **datos):
        v = self.venta(self.en(dias), 1, **datos)
        return m.VentaItem.objects.create(cliente=v.cliente, venta=v, posicion=0, sku=sku, unidades=unidades, precio_unitario=1, moneda='ARS')

    def contenedor(self, unidades, llega=None, real=None, estado='en camino', sku='P-1', nombre='C1', cliente=None, **datos):
        self.carga('Contenedores', cliente, contenedor=nombre, estado=estado, llegada_estimada=llega is not None and str(self.en(llega)) or None,
                   llegada_real=real is not None and str(self.en(real)) or None)
        return self.carga('Contenedor_productos', cliente, **dict(dict(contenedor=nombre.lower() + ' ', sku=sku, unidades=str(unidades)), **datos))

    def uno(self, plazo=100, factor=None, sku='P1'):
        return next(p for p in calcular(self.a, HOY, plazo, factor)[0] if p['sku'] == sku)

    def pantalla(self, consulta='', codigo='a'):
        r = self.client.get(f'/c/{codigo}/stock/{consulta}')
        self.assertEqual(r.status_code, 200)
        return r

    def test_la_cuenta_arranca_despues_del_ultimo_conteo(self):
        self.producto()
        self.conteo(999, -20)
        self.conteo(60, ubicacion='Depósito')
        self.conteo(40, ubicacion='Local')
        self.conteo(5000, 1)                       # Un conteo con fecha futura todavía no vale.
        for dias, unidades in ((-11, 7), (-10, 8), (-9, 3), (0, 2)):
            self.vende(unidades, dias)
            self.carga('Mermas', fecha=str(self.en(dias)), sku='p 1', unidades='1')
        self.contenedor(50, real=-10, nombre='Mismo día')
        self.contenedor(20, real=-9, nombre='Después')
        self.contenedor(70, real=3, nombre='Futuro')
        p = self.uno()
        self.assertEqual([p[k] for k in ('contadas', 'llegaron', 'vendidas', 'mermas', 'cuenta')], [100, 20, 5, 2, 113])
        self.assertEqual(p['por_dia'], Decimal(20) / 30)
        self.assertEqual(p['camino'], 0)

    def test_que_ventas_cuentan(self):
        self.producto(alias='P1-VIEJO, otro')
        self.conteo(100)
        for estado in ('Cancelada', 'Devuelta', 'anulada', 'cancelled'):
            self.vende(50, estado=estado)
        self.vende(1, sku=' p_1 ')
        self.vende(2, sku='p1.viejo', canal='tiendanube', estado='pagada')
        self.vende(4, sku='OTRO', canal='mostrador')
        self.vende(8, sku='NADIE')
        self.vende(16, sku='', dias=-61)
        self.vende(3, sku='P-1', cliente=self.b)
        productos, desconocidos, _ = calcular(self.a, HOY, 100, None)
        self.assertEqual((productos[0]['vendidas'], desconocidos), (7, {'NADIE': 8}))
        self.assertEqual(codigo(' ab-1_2.3 '), 'AB123')

    def test_paquete_con_un_producto_cancelado(self):
        self.producto()
        self.producto('P-2')
        self.conteo(100)
        self.conteo(100, sku='P-2')
        v = self.vende(5, estado='Paquete de 2 productos').venta
        for posicion, sku, estado in ((1, 'P-1', 'Cancelada'), (2, 'P-2', 'Devuelta'), (3, 'P-2', 'Entregada')):
            m.VentaItem.objects.create(cliente=v.cliente, venta=v, posicion=posicion, sku=sku, unidades=7, precio_unitario=1, moneda='ARS', estado=estado)
        self.assertEqual((self.uno()['cuenta'], self.uno(sku='P2')['cuenta']), (95, 93))

    def test_por_llegar(self):
        self.producto('NUEVO')
        self.producto('AGOTADO')
        self.producto('SEVENDE')
        self.conteo(0, sku='AGOTADO')
        for n, sku in enumerate(('NUEVO', 'AGOTADO', 'SEVENDE')):
            self.contenedor(9, llega=20, sku=sku, nombre=f'C{n}')
        self.vende(1, sku='SEVENDE')               # Se vende y nadie lo contó: eso es lo que hay que avisar.
        self.assertEqual({p['sku']: p['estado'] for p in calcular(self.a, HOY, 100, None)[0]},
                         {'NUEVO': 'llega', 'AGOTADO': 'llega', 'SEVENDE': 'sin_conteo'})

    def test_un_codigo_oficial_le_gana_a_un_alias(self):
        self.producto('A', alias='B')
        self.producto('B')
        self.conteo(10, sku='B')
        self.assertEqual((self.uno(sku='B')['cuenta'], self.uno(sku='A')['cuenta']), (10, None))

    def test_ritmo_de_30_y_de_60_dias(self):
        self.producto()
        self.conteo(100)
        self.vende(30, -30)                        # Hace 30 días: ya no entra en los últimos 30, contando el de hoy.
        self.vende(1, 0, sku='P-2')
        self.assertEqual(self.uno()['por_dia'], Decimal('0.5'))
        self.vende(30, -29)
        self.assertEqual(self.uno()['por_dia'], 1)

    def test_pedir_justo_en_el_limite(self):
        self.producto()
        self.conteo(100, 0)
        self.vende(30, 0)
        self.assertEqual((self.uno(100)['estado'], self.uno(100)['pedir']), ('bien', 0))
        self.assertEqual((self.uno(101)['estado'], self.uno(101)['pedir']), ('pedir', 1))
        self.assertEqual(self.uno(None)['estado'], 'bien')
        self.contenedor(50, llega=20)
        self.assertEqual((self.uno(150)['estado'], self.uno(151)['pedir']), ('bien', 1))

    def test_no_pide_una_de_mas(self):
        self.producto()
        self.conteo(5, 0)
        self.vende(5, 0)                            # 5 en 30 días: con 5 alcanza justo para 30.
        self.assertEqual((self.uno(30)['estado'], self.uno(30)['pedir'], self.uno(31)['pedir']), ('bien', 0, 1))

    def test_sin_stock_y_con_ventas_no_alcanza(self):
        self.producto()
        self.conteo(5, -1)
        self.vende(5, 0)
        self.assertEqual((self.uno(None)['estado'], self.uno(30)['estado']), ('agotado', 'pedir'))
        self.contenedor(100, llega=5)
        self.assertEqual(self.uno(30)['estado'], 'agotado')     # Lo que viene cubre el plazo, pero hoy no hay.

    def test_pago_reintegrado_vuelve_y_contenedor_que_no_existe(self):
        self.producto()
        self.conteo(100)
        for estado in ('refunded', 'voided', 'Reintegrada'):
            self.vende(9, canal='tiendanube', estado=estado)
        self.vende(1, canal='tiendanube', estado='partially_refunded')
        self.carga('Contenedor_productos', contenedor='Fantasma', sku='P-1', unidades='70', costo_nacionalizado_unitario_usd='9')
        p = self.uno()
        self.assertEqual((p['vendidas'], p['camino'], p['costo']), (1, 0, None))
        self.assertContains(self.pantalla(), 'no están en la lista de Contenedores: Fantasma')

    def test_contado_y_sin_ficha(self):
        self.conteo(10)
        self.vende(3)
        r = self.pantalla()
        self.assertEqual((r.context['filas'][0]['hay_texto'], r.context['desconocidos']), ('7', []))
        self.assertContains(r, 'pero no están en Productos: P1. Sus ventas sí se restan.')

    def test_parado(self):
        self.producto()
        self.conteo(365, 0)
        self.vende(1, -60)
        self.vende(1, 0, sku='P-2')
        self.assertEqual(self.uno()['estado'], 'parado')          # Vendió hace más de 60 días.
        self.vende(30, 0)
        self.conteo(365, 0, ubicacion='x')
        self.assertEqual(self.uno()['estado'], 'parado')          # 730 días.
        m.Carga.objects.filter(datos__ubicacion='x').delete()
        self.assertEqual(self.uno()['estado'], 'bien')            # 365 justos.

    def test_corte_antes_de_que_llegue(self):
        self.producto()
        self.conteo(10, 0)
        self.vende(30, 0)
        self.contenedor(5, llega=10, nombre='Justo')
        self.assertIsNone(self.uno()['corte'])
        self.contenedor(50, llega=30, nombre='Tarde')
        self.assertEqual(self.uno()['corte'], dict(desde=self.en(15), llega=self.en(30), dias=15))
        self.assertContains(self.pantalla(), 'Sin stock 15 días: del 06/01/2027 hasta que llegue, el 21/01/2027.')
        self.contenedor(1, llega=-2, nombre='Atrasado')
        self.assertIsNone(self.uno()['corte'])
        self.assertContains(self.pantalla(), 'Se esperaba el 20/12/2026')

    def test_que_contenedores_vienen(self):
        self.producto()
        for n, estado in enumerate(('nacionalizado', 'Planeado', 'cancelado')):
            self.contenedor(100, llega=5, estado=estado, nombre=f'No {n}')
        self.contenedor(100, llega=5, real=-1, nombre='Llegó')
        self.contenedor(7, estado='en aduana', nombre='Sí')
        self.assertEqual(self.uno()['camino'], 7)
        self.assertContains(self.pantalla(), 'Sin fecha de llegada, en aduana')

    def test_costo(self):
        self.producto()
        self.conteo(10, 0)
        self.contenedor(1, estado='en camino', nombre='Uno', fob_unitario_usd='4')
        self.assertEqual((self.uno()['costo'], self.uno(factor=Decimal('1.5'))['costo'], self.uno(factor=2)['costo_estimado']), (None, 6, True))
        self.assertContains(self.pantalla(), 'No suma 1 producto sin costo cargado')
        self.contenedor(30, estado='nacionalizado', nombre='Dos', costo_nacionalizado_unitario_usd='10')
        self.contenedor(10, real=0, nombre='Tres', costo_nacionalizado_unitario_usd='20')
        self.contenedor(99, nombre='Cuatro', costo_nacionalizado_unitario_usd='90')
        p = self.uno(factor=2)
        self.assertEqual((p['costo'], p['costo_estimado']), (Decimal('12.5'), False))
        self.assertEqual(self.pantalla().context['valor']['exacto'], 'US$ 125')

    def test_negativo_no_resta_plata_y_se_avisa(self):
        self.producto()
        self.conteo(2, -1)
        self.vende(5, 0)
        self.contenedor(40, estado='nacionalizado', costo_nacionalizado_unitario_usd='10')
        r = self.pantalla('?plazo=60')
        self.assertEqual((r.context['filas'][0]['hay_texto'], r.context['valor']['exacto'], r.context['filas'][0]['pedir']), ('0', 'US$ 0', 13))
        self.assertContains(r, 'Se vendieron 3 más de las que había')
        self.assertContains(r, '1 producto vendió más de lo que había')

    def test_sin_conteo_inactivos_y_fuera_de_productos(self):
        self.producto('SIN')
        self.producto('BAJA', activo=False)
        self.conteo(3, sku='SUELTO')
        self.vende(1, sku='SIN')
        self.venta(HOY, 1, canal='mostrador')
        r = self.pantalla()
        self.assertEqual({f['sku']: f['estado'] for f in r.context['filas']}, {'SIN': 'sin_conteo', 'SUELTO': 'parado'})
        for texto in ('Falta contarlo', 'No está en Productos', 'Las ventas de mostrador se cargan sin el detalle', 'falta cuánto tarda en reponer'):
            self.assertContains(r, texto)

    def test_plazo_del_cliente_y_prueba(self):
        self.producto()
        self.conteo(100, 0)
        self.vende(30, 0)
        call_command('parametro', cliente='a', nombre='plazo_reposicion', valor='150')
        self.assertEqual(self.pantalla().context['cuantos']['pedir'], 1)
        r = self.pantalla('?plazo=90&ver=pedir')
        self.assertEqual((r.context['cuantos']['pedir'], r.context['ver'], r.context['probando']), (0, '', True))
        self.assertContains(r, 'Volver a 150')
        for malo in ('0', '731', '-5', 'x', '9999', '١٢'):
            self.assertEqual(self.pantalla(f'?plazo={malo}').context['plazo'], 150)
        self.assertEqual(m.ParametroCliente.objects.get().valor, 150)
        for nombre, valor in (('plazo_reposicion', '1.5'), ('plazo_reposicion', '0'), ('factor_costo', '0.9'), ('factor_costo', 'x')):
            with self.assertRaises(CommandError):
                call_command('parametro', cliente='a', nombre=nombre, valor=valor)

    def test_filtros_vacio_y_otro_cliente(self):
        self.assertContains(self.pantalla(), 'Todavía no hay productos ni conteos')
        self.producto(producto='<b>malo</b>')
        self.conteo(5)
        self.contenedor(9, cliente=self.b, sku='AJENO')
        r = self.pantalla('?ver=parado')
        self.assertEqual([f['sku'] for f in r.context['filas']], ['P1'])
        self.assertContains(r, '&lt;b&gt;malo')
        self.assertNotContains(r, 'AJENO')
        self.assertEqual(self.pantalla('?ver=loquesea').context['ver'], '')
        self.assertContains(self.client.get('/c/a/'), 'href="/c/a/stock/"')

    def test_avisa_un_canal_parado_y_una_llegada_sin_fecha(self):
        self.producto()
        self.conteo(100)
        self.vende(3, -8)
        self.vende(1, 0, canal='tiendanube', estado='pagada')
        self.importado('ml_ventas.csv', fin=datetime(2026, 12, 14, 8, tzinfo=ZONA))
        self.importado('tn_ordenes.csv', 'ml_ventas.csv', fin=datetime(2026, 12, 22, 8, tzinfo=ZONA), estado='fallo')
        self.importado('tn_ordenes.csv')
        for nombre, estado, real in (('Sin fecha', 'Recibido', None), ('Futuro', 'en camino', 3), ('Bien', 'recibido', -1), ('Anulado', 'anulado', None), ('Viene', 'en camino', None)):
            self.contenedor(5, estado=estado, real=real, nombre=nombre)
        r = self.pantalla()
        self.assertContains(r, 'Las ventas de Mercado Libre llegan hasta el 14/12/2026')
        self.assertNotContains(r, 'Las ventas de Tiendanube')
        self.assertEqual(r.context['dudosos'], ['Sin fecha', 'Futuro'])
        self.importado('ml_ventas.csv')
        self.assertNotContains(self.pantalla(), 'llegan hasta')

    def test_que_comprar_primero(self):
        for sku, hay, costo in (('P-1', 10, '10'), ('P-2', 5, '20'), ('P-3', 50, None)):
            self.producto(sku)
            self.conteo(hay, 0, sku=sku)
            self.vende(30, sku=sku)
            if costo:
                self.contenedor(1, estado='nacionalizado', sku=sku, nombre=f'De {sku}', costo_nacionalizado_unitario_usd=costo)
        self.assertIsNone(self.pantalla('?plazo=100').context['comprar'])  # Sin saldo no se puede decir si alcanza.
        self.saldo(self.cuenta(), HOY, 2_000_000)
        self.assertIsNone(self.pantalla('?plazo=100').context['comprar'])  # Sin dólar, tampoco.
        m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='oficial', fecha=HOY, compra=1000, venta=1000, fuente='Inventada')
        ver = lambda c: ([(f['sku'], f['unidades'], f['costo'], f['alcanza'], f.get('entran')) for f in c['filas']], c['total'], c['libre']['exacto'], c['falta'] and c['falta']['exacto'], c['sin_costo'])
        r = self.pantalla('?plazo=100')
        self.assertEqual(ver(r.context['comprar']), ([('P2', '95', 'US$ 1.900', 'si', '95'), ('P1', '90', 'US$ 900', 'parte', '10'), ('P3', '50', None, None, None)], 'US$ 2.800', '$ 2.000.000,00', '$ 800.000,00', 1))
        self.assertContains(r, 'Alcanza para 10')
        # Una deuda dentro de cinco días baja lo que se puede usar hoy.
        self.deuda(self.en(5), importe='500000')
        self.assertEqual([(f['alcanza'], f.get('entran')) for f in self.pantalla('?plazo=100').context['comprar']['filas']], [('parte', '75'), ('no', '0'), (None, None)])
        self.saldo(self.cuenta(moneda='USD', identificador='dolares'), HOY, 5000)
        self.assertEqual(ver(self.pantalla('?plazo=100').context['comprar'])[2:4], ('$ 6.500.000,00', None))
        # Con la caja ya en rojo, lo que falta incluye ese rojo.
        self.deuda(self.en(6), importe='7000000')
        self.assertEqual(ver(self.pantalla('?plazo=100').context['comprar'])[2:4], ('$ 0,00', '$ 3.300.000,00'))
        # El botón lleva la compra entera a Cash flow.
        r = self.client.post('/c/a/caja/probar/', dict(que='nuevo', signo='sale', veces='una', importe=self.pantalla('?plazo=100').context['comprar']['importe'], dia=str(HOY)), follow=True)
        self.assertContains(r, 'Salen $ 2.800.000,00 el 22/12')
        self.assertIsNone(self.pantalla('?plazo=1').context['comprar'])  # Nada que pedir.

    def test_no_consulta_por_cada_producto(self):
        for n in range(30):
            self.producto(f'P-{n}')
            self.conteo(5, sku=f'P-{n}')
            self.vende(1, sku=f'P-{n}')
        with self.assertNumQueries(9):
            calcular(self.a, HOY, 100, None)


# Heredar trae las pruebas de Inicio: acá solo hacen falta sus ayudas.
for nombre in [n for n in dir(Base) if n.startswith('test_') and n not in StockPrueba.__dict__]:
    setattr(StockPrueba, nombre, None)
del Base
