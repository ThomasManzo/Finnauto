"""Liquidaciones de Mercado Libre, con ventas y pagos inventados. «Hoy» es el martes 22 de diciembre de 2026."""
from datetime import date, datetime
from decimal import Decimal

from datos import models as m
from datos.liquidaciones import del_mes, retenciones, retenido_hoy
from datos.pruebas.test_inicio import HOY, ZONA, InicioPrueba, solo_lo_suyo

URL = '/c/a/ventas/mercado-libre/'


@solo_lo_suyo
class Liquidaciones(InicioPrueba):
    def vende(self, pago, total, entro=(), dia=date(2026, 12, 3), bruto=10000, **datos):
        v = self.venta(dia, bruto, ids_pago_mp=[pago] if pago else [], cargos=-1500, **dict(dict(forma_entrega='correo'), **datos))
        m.Venta.objects.filter(pk=v.pk).update(total=total)
        cuenta, _ = m.Cuenta.objects.get_or_create(cliente=self.a, identificador='mercadopago', defaults=dict(entidad='Mercado Pago', clase='billetera', moneda='ARS'))
        for n, x in enumerate(entro):
            m.Liberacion.objects.create(cliente=self.a, cuenta=cuenta, fuente='mp_liberaciones.csv', fecha=dia, moneda='ARS', clave=f'{pago}-{n}', id_externo=str(pago), instante=datetime(dia.year, dia.month, dia.day, 12, tzinfo=ZONA),
                                        descripcion='payment', saldo=0, credito=max(x, 0), debito=max(-x, 0))
        return v

    def test_separa_lo_que_entro_lo_que_falta_y_lo_que_no_cierra(self):
        self.vende(1, 8500, [8500])
        self.vende(2, 8500, [9000, -500])                 # Entró y después sacó: lo que vale es la suma.
        self.vende(3, 8500, [5000])                       # De menos.
        self.vende(4, 8500, [6000], forma_entrega='Flex')  # En Flex no se reclama venta por venta.
        self.vende(5, 8500)                               # Todavía no.
        self.vende(6, 8500, dia=date(2026, 12, 20), estado='Cancelada por el comprador')
        r = del_mes(self.a, '2026-12', HOY)
        s = r['suma']
        self.assertEqual((r['ventas'], dict(r['cuantas'])), (5, dict(igual=2, otras=1, flex=1, pendiente=1)))
        self.assertEqual((s['vendido'], s['cargos'], s['otros'], s['esperado'], s['entro']), (50000, -7500, 0, 42500, 28000))
        self.assertEqual(s['esperado'] - s['pendiente'] + s['flex'] + s['otras'], s['entro'])
        self.assertEqual([(f['motivo'], f['diferencia']) for f in r['mirar']], [('menos', Decimal(-3500))])

    def retiene(self, pago, importe, que='reserve_for_dispute', n=9, dia=21):
        cuenta = m.Cuenta.objects.get(cliente=self.a, identificador='mercadopago')
        m.Liberacion.objects.create(cliente=self.a, cuenta=cuenta, fuente='mp_liberaciones.csv', fecha=HOY, moneda='ARS', clave=f'{pago}-r{n}', id_externo=str(pago), instante=datetime(2026, 12, dia, 12, tzinfo=ZONA),
                                    descripcion=que, saldo=0, credito=max(-importe, 0), debito=max(importe, 0))

    def test_lo_que_retiene_mercado_pago_va_aparte(self):
        self.vende(1, 8500, [8500])
        self.retiene(1, 8500)                                            # Todo, por un reclamo.
        self.vende(2, 8500, [8000], forma_entrega='Flex')
        self.retiene(2, 3000, 'reserve_for_bpp_shipping_return')         # Una parte, y además la diferencia de siempre en Flex.
        self.vende(3, 8500, [8500])
        self.retiene(3, 8500)
        self.retiene(3, -8500, n=8)                                      # Ya la devolvieron: está todo bien.
        self.vende(4, 8500, [8500])
        self.retiene(4, 2000, 'refund')                                  # Un reembolso no es una retención.
        r = del_mes(self.a, '2026-12', HOY)
        s = r['suma']
        self.assertEqual((s['retenido'], s['flex'], s['otras'], s['pendiente']), (11500, -500, -2000, 0))
        self.assertEqual(s['esperado'] - s['pendiente'] - s['retenido'] + s['flex'] + s['otras'], s['entro'])
        self.assertEqual([(f['motivo'], f['diferencia']) for f in r['mirar']], [('menos', -2000)])
        self.vende(5, 8500, [8500], dia=date(2026, 11, 9))
        self.retiene(5, 4000)                                            # De otro mes: se ve igual.
        self.retiene(99, 100)                                            # Sin la venta cargada, también.
        self.assertEqual([(f['pago'], f['motivo'], f['importe'], bool(f['venta'])) for f in retenido_hoy(self.a)], [('1', 'reclamo', 8500, True), ('5', 'reclamo', 4000, True), ('2', 'devolucion', 3000, True), ('99', 'reclamo', 100, False)])
        self.assertEqual(retenciones(self.b), [])
        self.assertEqual((r['cuantas']['igual'], r['cuantas']['retenido']), (1, 2))
        p = self.client.get(URL)
        for texto in ('Retenido hoy', 'Reclamo', 'Devolución', '15.600,00', 'Pago 99', 'Retenido por Mercado Pago', 'Entró de menos'):
            self.assertContains(p, texto)
        self.assertEqual([(t, i['exacto']) for t, i, _ in p.context['numeros']][-2:], [('Retenido', '$ 11.500,00'), ('Para consultar', '$ 2.000,00')])
        inicio = self.client.get('/c/a/')
        self.assertContains(inicio, 'Mercado Pago retiene')
        self.assertContains(inicio, URL + '#retenido')
        self.assertNotContains(self.client.get('/c/b/'), 'Mercado Pago retiene')

    def test_desde_cuando_esta_retenido_y_sin_ventas_cargadas(self):
        m.Cuenta.objects.create(cliente=self.a, identificador='mercadopago', entidad='Mercado Pago', clase='billetera', moneda='ARS')
        self.retiene(1, 9000, dia=1)
        self.retiene(1, -9000, n=1, dia=5)
        self.retiene(1, 5000, n=2, dia=10)
        self.retiene(1, -2000, n=3, dia=15)                              # Devolvieron una parte: el resto sigue desde el 10.
        self.retiene(1, 500, 'reserve_for_bpp_shipping_return', n=4, dia=16)  # Dos motivos, un solo cobro.
        self.assertEqual(retenciones(self.a), [dict(pago='1', desde=date(2026, 12, 10), importe=3500, motivo='reclamo')])
        p = self.client.get(URL)
        self.assertContains(p, 'Retenido hoy')
        self.assertContains(p, 'No hay ventas de Mercado Libre')
        self.assertContains(self.client.get('/c/a/'), '1 cobro')

    def test_un_pago_de_varias_ventas_se_cuenta_una_vez(self):
        self.vende(1, 8500, [17000])
        self.vende(1, 8500)
        self.vende(2, 5000, [3000])
        v = self.vende(3, 5000, [1000])
        m.Venta.objects.filter(pk=v.pk).update(ids_pago_mp=[2, 3])
        r = del_mes(self.a, '2026-12', HOY)
        self.assertEqual((r['suma']['entro'], dict(r['cuantas'])), (21000, dict(igual=2, otras=2)))
        self.assertEqual([(f['motivo'], f['diferencia']) for f in r['mirar']], [('menos', Decimal(-6000))])

    def test_un_pago_de_dos_meses_se_reparte(self):
        self.vende(1, 6000, [9000], dia=date(2026, 11, 30))
        self.vende(1, 3000, dia=date(2026, 12, 1))
        self.assertEqual([del_mes(self.a, mes, HOY)['suma']['entro'] for mes in ('2026-11', '2026-12')], [6000, 3000])
        self.assertEqual(dict(del_mes(self.a, '2026-12', HOY)['cuantas']), dict(igual=1))

    def test_lo_viejo_sin_liberar_se_consulta(self):
        self.vende(1, 8500, dia=date(2026, 10, 5))
        self.vende(None, 8500, dia=date(2026, 10, 6))
        self.assertEqual([f['motivo'] for f in del_mes(self.a, '2026-10', HOY)['mirar']], ['demora', 'demora'])

    def test_la_pantalla(self):
        self.assertContains(self.client.get(URL), 'No hay ventas de Mercado Libre')
        self.vende(1, 8500, [8500])
        self.assertContains(self.client.get(URL), 'Tenía que entrar')  # Con todo en orden también abre.
        self.vende(3, 8500, [5000])
        r = self.client.get(URL)
        self.assertContains(r, 'Entró de menos')
        self.assertContains(r, '3.500')
        self.assertContains(self.client.get('/c/a/ventas/'), URL)
        self.assertContains(self.client.get('/c/b/ventas/mercado-libre/'), 'No hay ventas de Mercado Libre')
