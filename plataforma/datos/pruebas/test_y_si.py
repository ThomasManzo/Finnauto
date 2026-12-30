"""«¿Y si…?» armado a medida, con datos inventados y el mismo «hoy» fijo: martes 22 de diciembre de 2026."""
import re
from datetime import date
from decimal import Decimal

from datos import models as m
from datos.pruebas.test_caja_futura import CajaFuturaPrueba as Base
from datos.pruebas.test_inicio import HOY


class YSiPrueba(Base):
    def setUp(self):
        super().setUp()
        self.saldo(self.cuenta(), HOY, 1000)

    def probar(self, seguir=True, **datos):
        return self.client.post('/c/a/caja/probar/', datos, follow=seguir)

    def opcion(self, r, lado, quien):
        return next(f['clave'] for g in r.context[lado] for f in g['filas'] if f['quien'] == quien)

    def queda(self, r):
        return r.context['queda']['exacto']

    def test_correr_un_pago_y_no_pagarlo(self):
        self.deuda(self.en(5), importe='300', acreedor='Molino inventado')
        self.deuda(self.en(20), importe='50', acreedor='Molino inventado')
        self.deuda(self.en(5), importe='100', acreedor='Otra empresa')
        r = self.caja()
        self.assertEqual((self.queda(r), r.context['hay_casos'], r.context['comparacion']), ('$ 550,00', False, []))
        clave = self.opcion(r, 'a_pagar', 'Molino inventado')
        r = self.probar(que='pago', quien=clave, cuando='15')
        # Los 300 pasan al día 20; los 50, al 35, que queda afuera.
        self.assertEqual((self.queda(r), [d['fecha'] for d in r.context['detalle']]), ('$ 600,00', [self.en(5), self.en(20)]))
        self.assertContains(r, 'Molino inventado: 15 días más tarde')
        antes, despues = r.context['comparacion']
        self.assertEqual((antes['queda']['exacto'], despues['queda']['exacto']), ('$ 550,00', '$ 600,00'))
        self.assertContains(r, 'Volver a como está')
        # Decir otra cosa del mismo reemplaza lo anterior.
        p = r.context['prueba']
        r = self.probar(que='pago', quien=clave, cuando='no', p=p)
        self.assertEqual((self.queda(r), len(r.context['cambios'])), ('$ 900,00', 1))
        afuera, = [a for a in r.context['afuera'] if a['titulo'].startswith('No se cobra')]
        self.assertEqual([f['texto'] for f in afuera['filas']], ['$ 300,00', '$ 50,00'])
        # Sacarlo deja todo como estaba.
        r = self.probar(sacar='0', p=r.context['prueba'])
        self.assertEqual((self.queda(r), r.context['hay_casos']), ('$ 550,00', False))

    def test_lo_atrasado_se_corre_desde_hoy(self):
        self.deuda(self.en(-40), importe='300', acreedor='Molino inventado')
        r = self.caja()
        r = self.probar(que='pago', quien=self.opcion(r, 'a_pagar', 'Molino inventado'), cuando='7')
        dia, = r.context['detalle']
        self.assertEqual((dia['fecha'], dia['filas'][0]['atrasado']), (self.en(7), None))

    def test_algo_nuevo_una_vez_y_todos_los_meses(self):
        r = self.probar(que='nuevo', signo='sale', importe='1.200,50', dia=str(self.en(3)), veces='una')
        self.assertEqual((self.queda(r), r.context['justo']['fecha']), ('-$ 200,50', self.en(3)))
        r = self.probar(que='nuevo', signo='entra', importe='500', dia=str(self.en(10)), veces='una', p=r.context['prueba'])
        self.assertEqual((self.queda(r), len(r.context['cambios'])), ('$ 299,50', 2))
        # Del 22/12 al 21/01 un gasto mensual cae una sola vez.
        r = self.probar(que='nuevo', signo='sale', importe='100', dia=str(HOY), veces='mes')
        self.assertEqual(self.queda(r), '$ 900,00')
        self.assertContains(r, 'todos los meses')

    def test_mensual_a_fin_de_mes(self):
        from datos.y_si import agregados
        cambio = dict(que='nuevo', signo=-1, importe='10', dia='2027-01-31', mensual=True)
        self.assertEqual([e['fecha'] for e in agregados([cambio], date(2027, 1, 31), date(2027, 3, 2), 'ARS')], [date(2027, 1, 31), date(2027, 2, 28)])
        self.assertEqual([e['fecha'] for e in agregados([dict(cambio, dia='2027-02-01')], date(2027, 2, 1), date(2027, 3, 3), 'ARS')], [date(2027, 2, 1), date(2027, 3, 1)])

    def test_un_cambio_que_ya_no_corresponde_no_rompe(self):
        r = self.probar(que='nuevo', signo='sale', importe='100', dia=str(self.en(1)), veces='una')
        p = r.context['prueba']
        self.assertEqual(self.queda(self.client.get('/c/a/caja/', {'p': p})), '$ 900,00')
        r = self.client.get('/c/a/caja/', {'p': 'no-existe'})
        self.assertEqual(self.queda(r), '$ 1.000,00')
        self.assertContains(r, 'Esa prueba ya no está')

    def test_errores_sin_perder_lo_escrito(self):
        self.deuda(self.en(5), importe='300', acreedor='Molino inventado')
        for datos, dice in ((dict(que='pago', quien='x', cuando='7'), 'Falta elegir a quién'), (dict(que='cobro'), 'Falta elegir de quién'), (dict(que='otra'), 'No se entiende'),
                            (dict(que='nuevo', importe='abc', dia=str(HOY)), 'No se entiende el importe'), (dict(que='nuevo', importe='5', dia='2030-01-01'), 'entre hoy y el')):
            r = self.probar(**datos)
            self.assertContains(r, dice)
            self.assertEqual(self.queda(r), '$ 700,00')
        self.assertContains(self.probar(que='nuevo', importe='777', dia='2030-01-01'), 'value="777"')
        self.assertContains(r, 'action="/c/a/caja/" class="sola casos"' if r.context['casos'] else 'Algo nuevo')

    def test_se_junta_con_las_pruebas_fijas(self):
        mp = self.cuenta('Mercado Pago')
        self.saldo(mp, HOY, 0)
        self.cobro(mp, self.en(3), 5000)
        self.deuda(self.en(5), importe='1500', acreedor='Molino inventado')
        r = self.caja('mp')
        self.assertEqual(r.context['justo']['exacto'], '-$ 500,00')
        r = self.probar(que='pago', quien=self.opcion(r, 'a_pagar', 'Molino inventado'), cuando='7', si='mp')
        self.assertEqual((r.context['elegidos'], r.context['justo']['exacto'], self.queda(r)), ({'mp'}, '$ 1.000,00', '$ 4.500,00'))
        self.assertNotIn('Mercado Pago libera', str(r.context['cobros']))

    def test_no_toca_datos_ni_deja_rastro_en_la_direccion(self):
        self.deuda(self.en(5), importe='300', acreedor='Molino inventado')
        antes = (m.Carga.objects.count(), m.HechoAca.objects.count() if not m.HechoAca._meta.abstract else 0)
        r = self.probar(seguir=False, que='pago', quien=self.opcion(self.caja(), 'a_pagar', 'Molino inventado'), cuando='no')
        self.assertRegex(r.url, r'^/c/a/caja/\?p=[0-9a-f]{8}$')
        self.assertNotIn('Molino', str(dict(self.client.session)))
        self.assertEqual(antes, (m.Carga.objects.count(), m.HechoAca.objects.count() if not m.HechoAca._meta.abstract else 0))
        self.assertEqual(self.ver().context['cajas'][0]['importe']['exacto'], '$ 1.000,00')
        self.assertEqual(self.queda(self.caja()), '$ 700,00')
        # Lo armado para un cliente no sirve en otro.
        self.saldo(self.cuenta(cliente=self.b), HOY, 5)
        otra = self.client.get('/c/b/caja/', {'p': re.search('p=(.*)', r.url)[1]})
        if otra.status_code == 200:
            self.assertEqual((otra.context['cambios'], self.queda(otra)), ([], '$ 5,00'))
        self.assertEqual(self.client.get('/c/a/caja/probar/').status_code, 405)

    def test_lo_elegido_para_un_cliente_manda_sobre_lo_de_todos(self):
        from datos.caja_futura import proyectar
        from datos.cuentas import COBRAR
        from datos.y_si import clave
        uno, otro = (dict(fecha=self.en(2), tipo=COBRAR, quien=q, concepto='factura', importe=Decimal(100), moneda='ARS') for q in ('Uno', 'Otro'))
        entra = lambda *casos, **c: [(d['fecha'], d['entra']) for d in proyectar(Decimal(0), [uno, otro], None, HOY, casos, [dict(que='mover', clave=clave(uno), **c)] if c else ())[0] if d['entra']]
        self.assertEqual(entra('clientes'), [(self.en(17), 200)])
        self.assertEqual(entra('clientes', cuando='7'), [(self.en(9), 100), (self.en(17), 100)])
        self.assertEqual(entra(cuando='no'), [(self.en(2), 100)])

    def test_no_mueve_lo_que_pagan_los_socios(self):
        self.dolar(1)
        self.contenedor(5, '100')
        self.contenedor(6, '300', id='y', pagado_por='socios')
        quien = self.caja().context['a_pagar'][0]['filas'][0]['clave']
        self.assertEqual(self.queda(self.probar(que='pago', quien=quien, cuando='no', si='socios')), '$ 700,00')

    def test_no_sigue_sobre_una_prueba_que_ya_no_esta(self):
        for datos in (dict(que='nuevo', signo='entra', importe='100', dia=str(HOY)), dict(sacar='0')):
            r = self.probar(p='no-existe', **datos)
            self.assertContains(r, 'Esa prueba ya no está')
            self.assertEqual(self.queda(r), '$ 1.000,00')

    def test_los_que_ya_no_corresponden_no_ocupan_lugar(self):
        for n in range(10):
            self.deuda(self.en(5), importe='10', acreedor=f'Proveedor {n}')
        p = ''
        for f in [f for g in self.caja().context['a_pagar'] for f in g['filas']]:
            p = self.probar(que='pago', quien=f['clave'], cuando='no', p=p).context['prueba']
        m.Carga.objects.filter(cliente=self.a, solapa='Deudas').delete()
        r = self.probar(que='nuevo', signo='sale', importe='1', dia=str(HOY), p=p)
        self.assertEqual((self.queda(r), len(r.context['cambios'])), ('$ 999,00', 1))

    def test_hasta_diez_cambios(self):
        p = ''
        for _ in range(11):
            r = self.probar(que='nuevo', signo='sale', importe='1', dia=str(HOY), veces='una', p=p)
            p = r.context['prueba']
        self.assertContains(r, 'hasta 10 cambios')
        self.assertEqual((len(r.context['cambios']), self.queda(r)), (10, '$ 990,00'))


for nombre in [n for n in dir(Base) if n.startswith('test_') and n not in YSiPrueba.__dict__]:
    setattr(YSiPrueba, nombre, None)
del Base
