"""Del saldo a sus movimientos, los avisos nuevos de Inicio y el resumen de la mañana."""
import smtplib
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core import mail
from django.test import override_settings

from datos import models as m, resumen_mail
from datos.inicio import afecta, cajas, marca_de
from datos.pruebas.test_inicio import HOY, ZONA, InicioPrueba, solo_lo_suyo
from datos.saldo import explicar

HOY_A_LA_MANANA = datetime(2026, 12, 22, 9, tzinfo=ZONA)


@solo_lo_suyo
class Saldo(InicioPrueba):
    def setUp(self):
        super().setUp()
        self.cuenta = m.Cuenta.objects.create(cliente=self.a, identificador='123', entidad='Galicia', clase='banco', moneda='ARS')
        for dia, saldo in ((date(2026, 12, 1), 1000), (HOY, 1300)):
            m.SaldoDiario.objects.create(cliente=self.a, cuenta=self.cuenta, fuente='galicia_saldo.csv', fecha=dia, moneda='ARS', saldo=saldo)
        self.mueve(500, 'COBRO INVENTADO', date(2026, 12, 10))
        self.mueve(-150, 'PAGO INVENTADO', date(2026, 12, 15))
        self.mueve(99, 'ANTES', date(2026, 12, 1))  # Ya está en el saldo de ese día.

    def mueve(self, monto, que, dia):
        corrida = m.Corrida.objects.filter(cliente=self.a).first() or m.Corrida.objects.create(cliente=self.a, fuente='galicia_movimientos.csv', estado='ok', inicio=datetime(2026, 12, 22, tzinfo=ZONA), fin=datetime(2026, 12, 22, tzinfo=ZONA))
        m.Movimiento.objects.create(corrida=corrida, cliente=self.a, cuenta=self.cuenta, fuente='galicia_movimientos.csv', fecha=dia, moneda='ARS', clave=que, descripcion=que, monto=monto, tipo='otro')

    def test_cierra_o_dice_cuanto_falta(self):
        c = cajas(self.a, HOY)[0]['cuentas'][0]
        r = explicar(self.a, c, 'ARS', 30)
        self.assertEqual((r['empezo'], r['entro'], r['salio'], r['termino'], r['sin_explicar']), (1000, 500, -150, 1300, -50))
        self.mueve(-50, 'OTRO', date(2026, 12, 16))
        self.assertEqual(explicar(self.a, c, 'ARS', 30)['sin_explicar'], 0)

    def test_la_pantalla(self):
        url = f"/c/a/cuenta/ARS/{marca_de('Galicia')}/"
        self.assertContains(self.client.get('/c/a/'), url)
        r = self.client.get(url)
        self.assertContains(r, 'COBRO INVENTADO')
        self.assertContains(r, 'Sin explicar')
        self.assertNotContains(r, 'ANTES')
        for malo in (f"/c/a/cuenta/ARS/{marca_de('Otro')}/", f"/c/a/cuenta/USD/{marca_de('Galicia')}/", f"/c/b/cuenta/ARS/{marca_de('Galicia')}/"):
            self.assertEqual(self.client.get(malo).status_code, 404, malo)


@solo_lo_suyo
class Avisos(InicioPrueba):
    def test_dice_que_numero_queda_incompleto(self):
        fuente = lambda *n: SimpleNamespace(archivos=[SimpleNamespace(nombre=x) for x in n])
        self.assertEqual(afecta([fuente('galicia_saldo.csv')]), ' Puede estar incompleto: la caja, el cash flow.')
        self.assertEqual(afecta([fuente('A cobrar, empresa X'), fuente('Ventas, empresa X')]), ' Puede estar incompleto: el cash flow, las ventas, los pagos y cobros.')
        self.assertEqual(afecta([fuente('Algo nuevo')]), '')

    def test_impuesto_por_vencer_y_pagos_para_aprobar(self):
        m.FechaImpuesto.objects.create(cliente=self.a, impuesto='IVA', dia=23, importe=Decimal(5000), creado_por=self.usuario)
        c = m.Comprobante.objects.create(cliente=self.a, tipo='pagar', quien='Proveedor inventado', importe=700, moneda='ARS', fecha=HOY, vence=HOY, creado_por=self.usuario)
        m.Propuesta.objects.create(cliente=self.a, origen='Comprobante', clave=str(c.pk), importe=700, moneda='ARS', quien='Proveedor inventado', dia=HOY, creado_por=self.usuario)
        r = self.client.get('/c/a/')
        self.assertContains(r, '/c/a/impuestos/fechas/')
        self.assertContains(r, 'Para aprobar')
        self.assertContains(r, 'class="numerito"')
        c.borrado_en = HOY_A_LA_MANANA
        c.save()
        self.assertNotContains(self.client.get('/c/a/'), 'Para aprobar')  # Ya no está entre lo pendiente.


@override_settings(EMAIL_HOST='mail.ejemplo', DEFAULT_FROM_EMAIL='avisos@ejemplo.test')
@solo_lo_suyo
class Resumen(InicioPrueba):
    MANANA = datetime(2026, 12, 22, 8, 0, tzinfo=ZONA)

    def test_apagado_no_manda_nada(self):
        self.assertEqual(resumen_mail.mandar(self.MANANA), ('', True))
        self.assertEqual(mail.outbox, [])

    @override_settings(FINAUTO_RESUMEN_PARA=['uno@ejemplo.test', 'dos@ejemplo.test'])
    def test_uno_por_dia_y_sin_importes(self):
        self.deuda(HOY, importe='987654')
        m.FechaImpuesto.objects.create(cliente=self.a, impuesto='IVA $500.000', dia=23, importe=Decimal(500000), creado_por=self.usuario)
        self.assertEqual(resumen_mail.mandar(self.MANANA - timedelta(hours=2)), ('', True))
        resumen_mail.mandar(self.MANANA)
        resumen_mail.mandar(self.MANANA + timedelta(minutes=5))
        self.assertEqual([x.to for x in mail.outbox], [['uno@ejemplo.test'], ['dos@ejemplo.test']])
        self.assertRegex(mail.outbox[0].body, 'Comercio|- ')
        for no in ('987', 'inventado', '500'):  # Ni importes ni lo que escribió alguien, que puede traer uno.
            self.assertNotIn(no, mail.outbox[0].body)
        resumen_mail.mandar(self.MANANA + timedelta(days=1))
        self.assertEqual(len(mail.outbox), 4)

    @override_settings(FINAUTO_RESUMEN_PARA=['uno@ejemplo.test'])
    def test_si_no_sale_se_reintenta(self):
        conexion = 'django.core.mail.backends.locmem.EmailBackend.'
        for que, falla in (('open', OSError()), ('send_messages', smtplib.SMTPDataError(550, b'no'))):
            with patch(conexion + que, side_effect=falla):
                self.assertFalse(resumen_mail.mandar(self.MANANA)[1])
        self.assertTrue(resumen_mail.mandar(self.MANANA)[1])
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(FINAUTO_RESUMEN_PARA=['uno@ejemplo.test'])
    def test_si_se_corta_en_el_medio_no_se_repite(self):
        with patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=smtplib.SMTPServerDisconnected()):
            self.assertFalse(resumen_mail.mandar(self.MANANA)[1])
        self.assertEqual(resumen_mail.mandar(self.MANANA), ('', True))
        self.assertEqual(mail.outbox, [])
