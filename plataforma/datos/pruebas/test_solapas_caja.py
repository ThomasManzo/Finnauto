"""Las solapas de Cash flow. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from datos import models as m
from datos.cuentas import COBRAR
from datos.deuda import contado_o_cheque, costo, en_dolares, prestamos
from datos.pruebas.test_cobranza import Base
from datos.pruebas.test_inicio import HOY, ZONA
from datos.seguimiento import comparar, elegir, fotografiar

dia = lambda n: HOY + timedelta(days=n)


class SolapasCajaPrueba(Base):
    def en(self, n):
        reloj = patch('django.utils.timezone.now', return_value=datetime(2026, 12, 22, 10, tzinfo=ZONA) + timedelta(days=n))
        reloj.start()
        self.addCleanup(reloj.stop)
        self.client.force_login(self.usuario)

    def cobrar(self, n, dias, importe, quien):
        f = self.tango(n, dias, importe, solapa=COBRAR)
        f.datos['cliente'] = quien
        f.save()
        return f

    def cuota(self, n, dias, capital='100', interes='10', estado='Pendiente', linea='Préstamo 1'):
        return m.Carga.objects.create(cliente=self.a, solapa='Cuotas_prestamos', clave=f'c{linea}{n}', fecha=dia(dias), datos=dict(banco='BANCO INVENTADO', empresa='A', linea=linea, cuota=str(n), vencimiento=str(dia(dias)), capital=capital, interes=interes, estado=estado))

    def test_esperado_y_real(self):
        self.cobrar(1, 2, '500', 'Cumple')
        no_paga = self.cobrar(2, 3, '300', 'No paga')
        self.tango(3, -5, '200', proveedor='Viejo')
        self.tango(4, 4, '50', proveedor='Nuevo')
        self.assertTrue(fotografiar(self.a, HOY))
        self.assertFalse(fotografiar(self.a, HOY))
        self.assertEqual(self.client.get('/c/a/caja/esperado/').context['c'], None)
        # Una semana después: entraron los 500, no los 300; no se le pagó a nadie y hubo 20 de otra cosa.
        self.saldo(self.galicia, dia(6), 1480)
        m.Carga.objects.get(datos__cliente='Cumple').delete()
        self.en(7)
        c = comparar(self.a, dia(7), elegir(self.a, dia(7), 7))
        self.assertEqual((c['hasta'], c['esperado'], c['real'], c['diferencia']), (dia(6), 1550, 1480, -70))
        self.assertEqual((c['no_entro'], dict(c['no_salio'])), ([('No paga', 300)], {'Viejo': 200, 'Nuevo': 50}))
        self.assertEqual(c['otros'], -20)
        r = self.client.get('/c/a/caja/esperado/')
        self.assertContains(r, 'Tenía que entrar y no entró')
        no_paga.delete()
        self.assertEqual(comparar(self.a, dia(7), elegir(self.a, dia(7), 7))['no_entro'], [])
        self.cobrar(9, 3, '300', 'No paga')  # Otra, del mismo cliente y por lo mismo: no es la que se esperaba.
        self.assertEqual(comparar(self.a, dia(7), elegir(self.a, dia(7), 7))['no_entro'], [])

    def test_esperado_en_dolares(self):
        m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='oficial', fecha=HOY, compra=1000, venta=1000, fuente='Inventada')
        self.deuda(dia(3), importe='2', moneda='USD')
        self.assertTrue(fotografiar(self.a, HOY))
        self.saldo(self.galicia, dia(6), 1000)
        self.en(7)
        c = comparar(self.a, dia(7), elegir(self.a, dia(7), 7))
        self.assertEqual([x for _, x in c['no_salio']], [2000])

    def test_sin_saldo_nuevo_no_compara(self):
        fotografiar(self.a, HOY)
        self.en(3)
        self.assertContains(self.client.get('/c/a/caja/esperado/'), 'Falta un saldo posterior')

    def test_prestamos(self):
        self.cuota(1, -20)
        self.cuota(2, 10, '100', '9')
        self.cuota(3, 40, '100', '6')
        self.cuota(4, 70, '100', '3')
        self.cuota(0, -50, estado='Pagado')
        self.cuota(1, 15, '900', None, linea='Sin interés')
        uno, otro = sorted(prestamos(self.a, HOY), key=lambda p: p['total'])
        self.assertEqual((uno['cuotas'], uno['capital'], uno['interes'], uno['total'], uno['vencido'], uno['vencidas']), (4, 400, 28, 428, 110, 1))
        self.assertEqual(round(uno['tasa'], 1), Decimal('36.5'))
        self.assertIsNone(otro['tasa'])
        r = self.client.get('/c/a/caja/deuda/')
        self.assertContains(r, '36,5 %')
        self.assertContains(r, 'Cuotas vencidas')

    def test_costo_de_los_bancos(self):
        for fecha, categoria, concepto, importe in (('2026-10-05', 'GASTOS BANCARIOS', 'INTERESES POR DESCUBIERTO', '-30'), ('2026-11-05', 'GASTOS BANCARIOS', 'COMISION MANTENIMIENTO', '-12'), ('2026-11-06', 'PRESTAMO', 'CUOTA INTERES', '-500'),
                                                    ('2026-11-07', 'PROVEEDORES', 'PAGO', '-99'), ('2026-12-02', 'GASTOS BANCARIOS', 'INTERES', '-7')):
            m.Carga.objects.create(cliente=self.a, solapa='Banco_movimientos', clave=concepto + fecha, fecha=fecha, datos=dict(fecha=fecha, cuenta='NACION', categoria=categoria, concepto=concepto, importe=importe))
        filas, meses = costo(self.a, HOY)
        self.assertEqual([x.month for x in meses], [10, 11])
        self.assertEqual(filas, [('Intereses', [30, 0]), ('Comisiones y gastos', [0, 12])])

    def test_dolares(self):
        self.assertContains(self.client.get('/c/a/caja/dolares/'), 'No hay pagos pendientes en dólares')
        self.deuda(dia(5), importe='100', moneda='USD')
        self.deuda(dia(50), importe='40', moneda='USD')
        self.saldo(self.cuenta('Mercado Pago', moneda='USD'), dia(-1), 120)
        d = en_dolares(self.a, HOY)
        self.assertEqual((d['hay'], d['total'], d['faltan'], [f['queda'] for f in d['filas']]), (120, 140, 20, [20, -20]))
        self.assertContains(self.client.get('/c/a/caja/dolares/'), 'Faltan')
        m.SaldoDiario.objects.all().delete()
        d = en_dolares(self.a, HOY)
        self.assertEqual((d['hay'], d['total'], d['faltan']), (None, 140, None))
        r = self.client.get('/c/a/caja/dolares/')
        self.assertContains(r, 'No hay un saldo en dólares')
        self.assertNotContains(r, 'Faltan')

    def test_contado_o_cheque(self):
        r = contado_o_cheque(Decimal(1000), Decimal(5), 30, Decimal(36), dia(30))
        self.assertEqual((r['contado'], r['conviene'], round(r['equivale'], 1)), (950, 'contado', Decimal('64.0')))
        self.assertEqual(contado_o_cheque(Decimal(1000), Decimal(2), 90, Decimal(36), dia(90))['conviene'], 'cheque')
        bien = dict(importe='1.000', descuento='5', dias='30', tasa='36')
        r = self.client.post('/c/a/caja/contado-o-cheque/', bien)
        self.assertContains(r, 'Contado</p>')
        for malo in (dict(descuento='100'), dict(dias='0'), dict(tasa=''), dict(importe='x')):
            self.assertEqual(self.client.post('/c/a/caja/contado-o-cheque/', dict(bien, **malo)).status_code, 400)
