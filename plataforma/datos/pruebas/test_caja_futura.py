"""La caja hacia adelante, con datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date, datetime, timedelta
from decimal import Decimal

from datos import models as m
from datos.caja_futura import DIAS, gastos_fijos, liberaciones, mas_justo, por_semana, proyectar
from datos.pruebas.test_inicio import HOY, ZONA, InicioPrueba as Base


class CajaFuturaPrueba(Base):
    def en(self, dias):
        return HOY + timedelta(days=dias)

    def cobro(self, cuenta, libera, monto, acreditada=HOY):
        return self.movimiento(cuenta, acreditada, monto, None, fuente='mp_movimientos.csv', fecha_acreditacion=acreditada,
                               liberado_en=datetime(libera.year, libera.month, libera.day, 9, tzinfo=ZONA))

    def contenedor(self, dias, importe='10', moneda='USD', **datos):
        return self.carga('Contenedor_pagos', **dict(dict(id='x', fecha=str(self.en(dias)), contenedor='C', concepto='saldo', moneda=moneda,
                          importe=importe, estado='previsto', pagado_por='empresa'), **datos))

    def gasto(self, concepto='Sueldo', importe='7', **datos):
        return self.carga('Gastos_fijos', **dict(dict(concepto=concepto, proveedor=None, moneda='ARS', importe_mensual=importe, desde='2026-01-01', hasta=None), **datos))

    def dolar(self, venta=1000):
        m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='oficial', fecha=HOY, compra=venta, venta=venta, fuente='Inventada')

    def caja(self, *casos):
        r = self.client.get('/c/a/caja/', {'si': casos})
        self.assertEqual(r.status_code, 200)
        return r

    def test_todo_junto_y_las_semanas_encadenan(self):
        mp = self.cuenta('Mercado Pago')
        self.saldo(self.cuenta(), HOY, 1000)
        self.saldo(mp, HOY, 100)
        self.dolar()
        self.cobro(mp, self.en(0), 9999)   # Ya está en el saldo de hoy: no se suma dos veces.
        self.cobro(mp, self.en(2), 50)
        self.cobro(mp, self.en(2), -5)
        self.cobro(mp, self.en(DIAS + 1), 30)
        self.deuda(self.en(-3), importe='200')
        self.deuda(self.en(1), importe='999', pagada=True)
        self.deuda(None, importe='888')
        self.contenedor(8, '0.5')
        self.gasto()
        r = self.caja()
        self.assertEqual([r.context[k]['exacto'] for k in ('saldo', 'entra', 'sale', 'queda')],
                         ['$ 1.100,00', '$ 45,00', '-$ 707,00', '$ 438,00'])
        semanas = r.context['semanas']
        self.assertEqual([(s['desde'], s['hasta']) for s in semanas][:2], [(HOY, date(2026, 12, 27)), (date(2026, 12, 28), date(2027, 1, 3))])
        self.assertEqual((semanas[0]['empieza'], semanas[-1]['termina'], semanas[-1]['hasta']), (1100, 438, self.en(DIAS)))
        # La tabla por semana suma lo mismo que los totales de arriba.
        entra, sale = r.context['renglones']
        self.assertEqual((entra['total'], sale['total'], sum(h['suma'] for h in entra['hijos']), sum(h['suma'] for h in sale['hijos'])), ('45', '707', 45, 707))
        self.assertTrue(all(a['termina'] == b['empieza'] for a, b in zip(semanas, semanas[1:])))
        self.assertEqual({a['titulo']: [f['texto'] for f in a['filas']] for a in r.context['afuera']},
                         {'No tiene fecha cargada': ['$ 888,00'], 'Era para el 10 y no se sabe si se pagó: si falta, hay que restarlo': ['$ 7,00'], 'Es después del 21 de enero': ['$ 30,00']})
        # Lo que entra más lo posterior es exactamente «Por liberar» de El mes.
        del_mes, = [i for i in self.client.get('/c/a/mes/?mes=2026-12').context['arriba'] if i['tecnico'] == 'mp_a_liberar']
        self.assertEqual(del_mes['numero'], 75)
        self.assertContains(r, 'Era para el 19/12')
        self.assertContains(r, 'oficial vendedor de $ 1.000,00, del 22/12/2026')

    def test_inicio_y_caja_parten_del_mismo_saldo(self):
        self.saldo(self.cuenta(), HOY, 1234)
        inicio = self.ver()
        self.assertEqual(inicio.context['cajas'][0]['importe'], self.caja().context['saldo'])
        self.assertContains(inicio, 'href="/c/a/caja/"')

    def test_gastos_fijos(self):
        self.gasto('Vigente')
        self.gasto('Terminado', hasta='2026-11-30')
        self.gasto('Todavía no', desde='2027-01-01')
        self.gasto('Ya es deuda', proveedor='Proveedor  inventado')
        self.deuda(HOY, fecha='2026-12-05', pagada=True)
        self.gasto('Otro mes', proveedor='Ajeno')
        self.deuda(HOY, fecha='2026-11-05', acreedor='Ajeno')
        self.gasto('Alquiler', proveedor='El dueño')
        self.deuda(HOY, fecha='2026-12-05', acreedor='Otra empresa', concepto='Alquiler')   # Mismo concepto, otra deuda.
        # Los de noviembre eran para el 10: se nombran, pero no se sabe si se pagaron y no se restan.
        self.assertEqual([(e['quien'], e['fecha'].month, e['sin_confirmar']) for e in gastos_fijos(self.a, HOY, self.en(DIAS))],
                         [(q, 12, True) for q in ('Vigente', 'Terminado', 'Ya es deuda', 'Alquiler')] + [(q, 1, False) for q in ('Vigente', 'Otro mes', 'Alquiler')])
        # El mismo 10 todavía cuentan.
        self.assertEqual({e['sin_confirmar'] for e in gastos_fijos(self.a, date(2026, 12, 11), date(2027, 1, 9))}, {True})
        self.assertEqual({e['sin_confirmar'] for e in gastos_fijos(self.a, date(2026, 12, 10), date(2027, 1, 9))}, {False})
        self.assertIn('Terminado', [e['quien'] for e in gastos_fijos(self.a, date(2026, 12, 10), date(2026, 12, 11))])

    def test_casos(self):
        mp = self.cuenta('Mercado Pago')
        self.saldo(mp, HOY, 100)
        self.dolar()
        self.cobro(mp, self.en(3), 5000)
        self.contenedor(5, '2')
        self.contenedor(6, '3', id='y', concepto='flete', pagado_por='socios')
        queda = lambda *c: self.caja(*c).context['queda']['exacto']
        self.assertEqual(queda(), '$ 3.100,00')
        self.assertEqual(self.caja().context['justo']['fecha'], HOY)
        r = self.caja('mp')
        self.assertEqual((r.context['queda']['exacto'], r.context['justo']['exacto'], r.context['justo']['fecha']), ('$ 3.100,00', '-$ 1.900,00', self.en(5)))
        self.assertContains(r, 'Peor día: 27 dic')
        self.assertContains(r, 'Sin los cambios')
        self.assertEqual((queda('dolar'), queda('socios'), queda('dolar', 'socios', 'mp')), ('$ 2.900,00', '$ 100,00', '-$ 400,00'))
        self.assertContains(self.caja('dolar'), 'Pasaría a $ 1.100,00')
        self.assertEqual([a['titulo'] for a in self.caja().context['afuera']], ['Lo pagan los socios'])
        self.assertEqual(self.caja('socios').context['afuera'], [])
        self.assertEqual(queda('"><script>'), '$ 3.100,00')
        self.assertContains(self.caja(), '<button class="bt">Probar</button>')  # Sin JavaScript se manda con el botón.

    def test_el_dolar_solo_se_ofrece_si_cambia_algo(self):
        self.saldo(self.cuenta(), HOY, 100)
        self.dolar()
        self.contenedor(5, pagado_por='Socios')
        self.assertEqual([c['codigo'] for c in self.caja().context['casos']], ['socios'])
        self.assertEqual([c['codigo'] for c in self.caja('socios').context['casos']], ['dolar', 'socios'])

    def test_sin_cotizacion_y_sin_saldo(self):
        self.assertContains(self.caja(), 'Falta el saldo en pesos')
        self.saldo(self.cuenta(), HOY, 100)
        self.cuenta('Mercado Pago')
        self.contenedor(5)
        r = self.caja()
        self.assertEqual((r.context['queda']['exacto'], [a['titulo'] for a in r.context['afuera']], r.context['casos']),
                         ('$ 100,00', ['Falta la cotización para pasarlo a pesos'], []))
        self.assertContains(r, 'Falta el saldo de Mercado Pago')

    def test_una_liberacion_atrasada_cuenta_hoy(self):
        mp = self.cuenta('Mercado Pago')
        self.saldo(mp, self.en(-4), 100)
        self.cobro(mp, self.en(-4), 1, self.en(-9))
        self.cobro(mp, self.en(-2), 10, self.en(-9))
        dias, _ = proyectar(Decimal(100), liberaciones(self.a, HOY), None, HOY)
        self.assertEqual((dias[0]['termina'], len(por_semana(dias)), mas_justo(dias)['fecha']), (110, 5, HOY))
        # Si libera una semana más tarde, la que era para hace dos días cae en cinco.
        dias, _ = proyectar(Decimal(100), liberaciones(self.a, HOY), None, HOY, ('mp',))
        self.assertEqual([d['fecha'] for d in dias if d['entra']], [self.en(5)])

    def test_una_devolucion_de_mercado_pago_no_es_un_pago(self):
        mp = self.cuenta('Mercado Pago')
        self.saldo(mp, HOY, 100)
        self.cobro(mp, self.en(2), -30)
        self.cobro(mp, self.en(4), 50)
        self.cobro(mp, self.en(DIAS + 2), -7)
        r = self.caja()
        self.assertEqual([r.context[k]['exacto'] for k in ('entra', 'sale', 'queda')], ['$ 20,00', '$ 0,00', '$ 120,00'])
        self.assertEqual([f['texto'] for f in r.context['afuera'][0]['filas']], ['-$ 7,00'])

    def test_dos_pagos_iguales_uno_de_los_socios(self):
        self.saldo(self.cuenta(), HOY, 1000)
        self.dolar(10)
        self.contenedor(5, '1')
        self.contenedor(5, '1', id='y', pagado_por='Socios')
        self.assertEqual((self.caja().context['sale']['exacto'], self.caja('socios').context['sale']['exacto']), ('-$ 10,00', '-$ 20,00'))

    def test_no_mezcla_clientes_y_escapa(self):
        otra = self.cuenta('Mercado Pago', cliente=self.b)
        self.saldo(otra, HOY, 45678)
        self.saldo(self.cuenta(), HOY, 1)
        self.gasto('<b>malo</b>')
        self.carga('Deudas', cliente=self.b, fecha='2026-12-01', acreedor='DEL-OTRO', concepto='x', moneda='ARS', importe='98765', vencimiento='2026-12-24', pagada=False)
        r = self.caja()
        # Con punto: tres cifras sueltas pueden aparecer de casualidad en las claves de la página.
        for ajeno in ('45.678', 'DEL-OTRO', '98.765', '<b>malo'):
            self.assertNotContains(r, ajeno)
        self.assertContains(r, '&lt;b&gt;malo')


# Heredar trae las pruebas de Inicio: acá solo hacen falta sus ayudas.
for nombre in [n for n in dir(Base) if n.startswith('test_') and n not in CajaFuturaPrueba.__dict__]:
    setattr(CajaFuturaPrueba, nombre, None)
del Base
