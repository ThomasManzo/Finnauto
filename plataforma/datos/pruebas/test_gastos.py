"""Gastos y caja en efectivo. Todo inventado y un «hoy» fijo: martes 22 de diciembre de 2026."""
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile

from datos import models as m
from datos.caja_futura import gastos_fijos
from datos.gastos import leer_renglon
from datos.gestion import cuentas_de_pago, falta_en_el_saldo
from datos.inicio import cajas
from datos.pruebas.test_bancos import BancosPrueba
from datos.pruebas.test_inicio import HOY

URL = '/c/a/gastos/'
EFECTIVO = 'ARS efectivo'


class Gastos(BancosPrueba):
    def setUp(self):
        super().setUp()
        self.interno = get_user_model().objects.get(pk=self.client.session['_auth_user_id'])
        self.interno.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))

    def banco(self, saldo=1000, dia=HOY - timedelta(days=1), entidad='Galicia', numero='1'):
        cuenta, _ = m.Cuenta.objects.get_or_create(cliente=self.a, identificador=numero, clase='banco', entidad=entidad, moneda='ARS')
        m.SaldoDiario.objects.create(cliente=self.a, cuenta=cuenta, moneda='ARS', fuente='galicia_saldo.csv', fecha=dia, saldo=saldo)
        return f'ARS {entidad} {numero}'

    def contar(self, importe, **otros):
        return self.client.post(URL, dict(dict(accion='contar', moneda='ARS', importe=importe, envio=uuid4()), **otros), follow=True)

    def guardar(self, concepto='Nafta', importe='100', **otros):
        return self.client.post(URL, dict(dict(accion='guardar', tipo='gasto', concepto=concepto, importe=importe, moneda='ARS', dia=str(HOY), cuenta=EFECTIVO, envio=uuid4()), **otros), follow=True)

    def hay(self, moneda='ARS'):
        return next((g['total'] for g in cajas(self.a, HOY) if g['moneda'] == moneda), None)

    def leer(self, texto):
        return leer_renglon(self.a, texto, cuentas_de_pago(self.a, HOY), HOY)

    # --- El renglón ---

    def test_entiende_como_escribe_la_gente(self):
        self.contar('500.000')
        galicia = self.banco()
        for texto, espera in {
            'nafta 45 mil, caja': ('gasto', 'Nafta', 45000, HOY, EFECTIVO, 'Viajes y combustible'),
            'Nafta $45.000 ayer': ('gasto', 'Nafta', 45000, HOY - timedelta(days=1), EFECTIVO, 'Viajes y combustible'),
            'pagué 12.500,50 de librería con galicia el 18/12': ('gasto', 'Librería', Decimal('12500.50'), date(2026, 12, 18), galicia, 'Oficina y limpieza'),
            '2 bidones de agua 4500': ('gasto', '2 bidones de agua', 4500, HOY, EFECTIVO, 'Comida'),
            'flete 1,2 millones el viernes': ('gasto', 'Flete', 1200000, date(2026, 12, 18), EFECTIVO, 'Fletes y envíos'),
            'alquiler 1 millón 200 mil': ('gasto', 'Alquiler', 1200000, HOY, EFECTIVO, 'Alquiler y servicios'),
            'plomero 80k el 5': ('gasto', 'Plomero', 80000, date(2026, 12, 5), EFECTIVO, 'Arreglos'),
            'peaje 28/12 900': ('gasto', 'Peaje', 900, date(2025, 12, 28), EFECTIVO, 'Viajes y combustible'),
            'entraron 300 mil de una venta': ('ingreso', 'Una venta', 300000, HOY, EFECTIVO, ''),
            'venta mostrador 30.000': ('ingreso', 'Venta mostrador', 30000, HOY, EFECTIVO, ''),
            'retiro de socios 500 mil': ('gasto', 'Retiro de socios', 500000, HOY, EFECTIVO, 'Retiro de socios'),
            'cosa rara 700': ('gasto', 'Cosa rara', 700, HOY, EFECTIVO, ''),
        }.items():
            with self.subTest(texto):
                x = self.leer(texto)
                self.assertEqual((x['tipo'], x['concepto'], x['importe'], x['dia'], x['cuenta'], x['categoria']), espera)

    def test_los_pases_saben_de_donde_a_donde(self):
        self.contar('1000')
        galicia = self.banco()
        for texto, de, a in (('saqué 200 mil del galicia', galicia, EFECTIVO), ('deposité 200 mil en galicia', EFECTIVO, galicia), ('pasé 200 mil de galicia a la caja', galicia, EFECTIVO)):
            with self.subTest(texto):
                x = self.leer(texto)
                self.assertEqual((x['tipo'], x['importe'], x['cuenta'], x['hacia']), ('pase', 200000, de, a))

    def test_lo_que_no_esta_claro_queda_vacio(self):
        self.banco(numero='1')
        self.banco(numero='2')
        self.assertIsNone(self.leer('factura 12345 nafta 45000')['importe'])
        self.assertIsNone(self.leer('nafta')['importe'])
        self.assertEqual(self.leer('nafta 45 mil galicia')['cuenta'], '')  # Hay dos.
        self.assertEqual(self.leer('nafta 45 mil')['cuenta'], '')          # Sin caja abierta no se supone ninguna.
        self.assertEqual((self.leer('hotel 200 usd')['moneda'], self.leer('hotel u$s 200')['importe']), ('USD', 200))
        for raro in ('', '   ', '$', '....', '0', '%s {{ x }}', '٣٤ mil', 'el 31/2 nafta 100 mil', 'ñ' * 500, '1' * 200):
            self.leer(raro)

    def test_aprende_la_categoria_y_la_cuenta(self):
        galicia = self.banco()
        self.guardar('Don José', '100', cuenta=galicia, categoria='Arreglos')
        x = self.leer('don josé 900')
        self.assertEqual((x['categoria'], x['cuenta']), ('Arreglos', galicia))

    def test_leer_no_guarda_nada(self):
        r = self.client.post(URL, dict(accion='leer', renglon='nafta 45 mil'))
        self.assertContains(r, 'value="45.000"')
        self.assertContains(r, 'value="Nafta"')
        self.assertFalse(m.Gasto.objects.exists())

    # --- La caja ---

    def test_la_caja_se_mueve_en_el_momento_y_entra_en_el_total(self):
        self.banco(1000)
        self.assertEqual(self.hay(), 1000)
        self.contar('500')
        self.assertEqual(self.hay(), 1500)
        self.guardar(importe='100')
        self.guardar('Venta mostrador', '40', tipo='ingreso')
        self.assertEqual(self.hay(), 1440)
        self.assertEqual(falta_en_el_saldo(self.a, HOY), [])
        self.assertContains(self.client.get('/c/a/'), 'Efectivo')

    def test_abrir_la_caja_no_borra_el_grafico_ni_inventa_un_salto(self):
        self.banco(1000, HOY - timedelta(days=60))
        self.banco(1000, HOY)
        antes = next(g for g in cajas(self.a, HOY))
        self.contar('500')
        g = next(g for g in cajas(self.a, HOY))
        self.assertTrue(all(v == 1500 for _, v in g['serie']))
        self.assertEqual((antes['hace_un_mes'], g['hace_un_mes']), (1000, 1500))

    def test_contar_dice_cuanto_falta_y_un_gasto_tarde_lo_explica(self):
        self.contar('1.000')
        self.guardar(importe='100')
        r = self.contar('850')
        self.assertContains(r, 'Faltan $ 50,00')
        self.assertEqual(self.hay(), 850)
        self.guardar('Peaje', '50', dia=str(HOY - timedelta(days=1)))   # Es de antes del primer conteo: ya estaba descontado.
        self.assertEqual(self.hay(), 850)
        self.assertContains(self.client.get(URL), 'Faltan')
        m.Gasto.objects.filter(concepto='Conteo', importe=1000).update(dia=HOY - timedelta(days=5))
        self.assertEqual(self.hay(), 850)
        self.assertNotContains(self.client.get(URL), 'Faltan')

    def test_vacia_tambien_se_cuenta_y_no_dos_veces(self):
        envio = uuid4()
        for _ in range(2):
            self.assertContains(self.contar('0', envio=envio), 'Hay $ 0,00')
        self.assertEqual(m.Gasto.objects.count(), 1)
        for malo in ('', '-5', 'diez'):
            self.assertEqual(self.contar(malo).status_code, 400)

    def test_si_las_cajas_llegan_del_sistema_no_se_abre_otra(self):
        self.cerrar('CAJA', HOY - timedelta(days=2), 700) if hasattr(self, 'cerrar') else m.Carga.objects.create(
            cliente=self.a, solapa='Cierres_caja', clave='1', fecha=HOY - timedelta(days=2), datos=dict(cuenta='CAJA', fecha=str(HOY - timedelta(days=2)), saldo='700'))
        self.assertEqual(self.contar('500').status_code, 400)
        self.assertEqual(self.hay(), 700)
        self.guardar(importe='100')   # Todavía no está en el sistema: se resta aparte.
        self.assertEqual((self.hay(), [e['importe'] for e in falta_en_el_saldo(self.a, HOY)]), (700, [-100]))

    def test_dolares_aparte(self):
        self.contar('300', moneda='USD')
        self.guardar('Hotel', '100', moneda='USD', cuenta='USD efectivo')
        self.assertEqual((self.hay('USD'), self.hay()), (200, None))
        self.assertEqual(self.guardar('Hotel', '100', cuenta='USD efectivo').status_code, 400)

    def test_un_pago_marcado_en_efectivo_sale_de_la_caja(self):
        self.contar('1.000')
        m.Comprobante.objects.create(cliente=self.a, quien='Taller', importe=300, moneda='ARS', fecha=HOY, vence=HOY)
        clave = m.Comprobante.objects.get().pk
        self.client.post(f'/c/a/pagos/Comprobante/{clave}/', dict(accion='pagar', queda='300.00', importe='300', dia=str(HOY), cuenta=EFECTIVO))
        self.assertEqual((m.Marca.objects.count(), self.hay(), falta_en_el_saldo(self.a, HOY)), (1, 700, []))

    # --- El banco ---

    def test_lo_del_banco_se_resta_hasta_que_el_saldo_lo_muestre(self):
        galicia = self.banco(1000, HOY - timedelta(days=1))
        self.guardar(importe='100', cuenta=galicia)
        self.assertEqual([e['importe'] for e in falta_en_el_saldo(self.a, HOY)], [-100])
        self.assertContains(self.client.get(URL), 'Falta verlo en el banco')
        self.guardar('Otra cosa', importe='70', cuenta=galicia, dia=str(HOY - timedelta(days=1)))
        self.assertEqual(len(falta_en_el_saldo(self.a, HOY)), 1)

    def test_un_pase_no_cambia_el_total(self):
        galicia = self.banco(1000)
        self.contar('500')
        self.guardar('', '200', tipo='pase', cuenta=galicia, hacia=EFECTIVO)
        self.assertEqual((self.hay(), sum(e['importe'] for e in falta_en_el_saldo(self.a, HOY))), (1700, -200))
        self.assertNotContains(self.client.get(URL), 'En qué se fue')
        self.assertEqual(self.guardar('', '200', tipo='pase', hacia=EFECTIVO).status_code, 400)

    def test_un_pase_entre_dos_bancos_con_saldo_de_hoy(self):
        uno, otro = self.banco(1000, HOY), self.banco(500, HOY, numero='2')
        self.guardar('', '200', tipo='pase', cuenta=uno, hacia=otro)
        self.assertEqual(falta_en_el_saldo(self.a, HOY), [])

    def test_si_el_banco_ya_muestra_el_movimiento_de_hoy_no_se_resta(self):
        galicia = self.banco(900, HOY)
        cuenta, ahora = m.Cuenta.objects.get(cliente=self.a, entidad='Galicia'), '2026-12-22T12:00Z'
        corrida = m.Corrida.objects.create(cliente=self.a, fuente='galicia_movimientos.csv', inicio=ahora, fin=ahora, estado='ok')
        m.Movimiento.objects.create(cliente=self.a, cuenta=cuenta, fuente='galicia_movimientos.csv', fecha=HOY, moneda='ARS', clave='1', descripcion='x', monto=-100, tipo='otro', corrida=corrida, corrida_alta=corrida, corrida_cambio=corrida)
        self.guardar(importe='100', cuenta=galicia)
        self.assertEqual(falta_en_el_saldo(self.a, HOY), [])
        self.guardar('Otra cosa', importe='100', cuenta=galicia)  # Un movimiento explica uno solo.
        self.assertEqual([e['importe'] for e in falta_en_el_saldo(self.a, HOY)], [-100])
        m.SaldoDiario.objects.update(fecha=HOY - timedelta(days=1))  # Sin el saldo de hoy no alcanza.
        self.assertEqual(len(falta_en_el_saldo(self.a, HOY)), 2)

    def test_el_mismo_movimiento_por_dos_lados_explica_uno_solo(self):
        ids = ['ARS Galicia 1', 'ARS GALICIA 1']
        self.guardar(importe='100', cuenta=self.banco(900, HOY))
        self.guardar('Otra cosa', importe='100', cuenta='ARS Galicia 1')
        cuentas = {ids[0]: dict(nombre='Galicia', moneda='ARS', hasta=HOY, aca=False, ids=ids)}
        with patch('datos.gestion.cuentas_de_pago', return_value=cuentas), patch('datos.gestion.de_hoy', return_value=(Counter({(ids[0], -100): 1}), Counter({(ids[1], -100): 1}))):
            self.assertEqual(len(falta_en_el_saldo(self.a, HOY)), 1)

    def test_otra_cuenta_no_toca_la_caja(self):
        self.contar('500')
        self.guardar(cuenta='otra')
        self.assertEqual((self.hay(), falta_en_el_saldo(self.a, HOY)), (500, []))

    # --- No contar dos veces ---

    def test_avisa_si_ya_estaba_por_pagar_o_ya_se_cargo(self):
        self.contar('5.000')
        m.Comprobante.objects.create(cliente=self.a, quien='Taller Sur', importe=300, moneda='ARS', fecha=HOY, vence=HOY)
        r = self.guardar('Taller Sur', '300')
        self.assertContains(r, 'Marcarlo pagado')
        self.assertFalse(m.Gasto.objects.filter(tipo='gasto').exists())
        self.guardar('Taller Sur', '300', igual='si')
        self.assertContains(self.guardar('taller sur', '300', igual=''), 'Parece que ya está')
        self.assertEqual(m.Gasto.objects.filter(tipo='gasto').count(), 1)

    def test_el_gasto_fijo_pagado_no_se_resta_de_nuevo(self):
        corrida = m.Corrida.objects.create(cliente=self.a, fuente='Gastos_fijos', inicio='2026-12-22T12:00Z', fin='2026-12-22T12:00Z', estado='ok')
        m.Carga.objects.create(cliente=self.a, corrida_alta=corrida, solapa='Gastos_fijos', clave='1', datos=dict(concepto='Alquiler', importe_mensual='1000', moneda='ARS', desde='2026-01-01'))
        hoy = date(2027, 1, 4)
        suma = lambda: sum(e['importe'] for e in gastos_fijos(self.a, hoy, date(2027, 1, 31)) if not e['sin_confirmar'])
        self.assertEqual(suma(), -1000)
        poner = lambda importe: m.Gasto.objects.create(cliente=self.a, tipo='gasto', concepto='ALQUILER', importe=importe, moneda='ARS', dia=hoy, cuenta='otra', envio=uuid4())
        poner(400)
        self.assertEqual(suma(), -600)
        poner(700)
        self.assertEqual(suma(), 0)

    # --- La pantalla ---

    def test_quitar_devuelve_la_plata_y_queda_en_la_base(self):
        self.contar('500')
        self.guardar(ticket=SimpleUploadedFile('t.pdf', b'%PDF-1.4 x'))
        g = m.Gasto.objects.get(tipo='gasto')
        self.assertContains(self.client.get(URL), 'Ver ticket')
        self.client.post(URL, dict(accion='quitar', gasto=g.pk))
        g.refresh_from_db()
        self.assertEqual((self.hay(), g.borrado_en is None, m.Adjunto.objects.get().borrado_en is None), (500, False, False))
        for otro in ('', 'x', g.pk, 99999):
            self.assertEqual(self.client.post(URL, dict(accion='quitar', gasto=otro)).status_code, 400)

    def test_errores_que_se_entienden(self):
        self.contar('500')
        for cambio, dice in ((dict(concepto=''), 'Falta en qué se gastó'), (dict(importe=''), 'Falta poner'), (dict(dia=str(HOY + timedelta(days=1))), 'no puede ser futuro'), (dict(cuenta=''), 'de dónde salió'),
                             (dict(cuenta='ARS inventada'), 'de dónde salió'), (dict(tipo='conteo'), 'Elegí si es'), (dict(categoria='<b>'), 'categoría')):
            with self.subTest(dice):
                self.assertContains(self.guardar(**dict(dict(concepto='Nafta', importe='1'), **cambio)), dice, status_code=400)
        self.assertEqual(self.client.post(URL, dict(accion='x')).status_code, 400)
        self.assertEqual(self.client.get(URL + '?mes=2026-99').status_code, 200)

    def test_otro_cliente_no_ve_ni_toca(self):
        self.contar('500')
        g = m.Gasto.objects.get()
        self.assertEqual(self.client.post('/c/b/gastos/', dict(accion='quitar', gasto=g.pk)).status_code, 400)
        self.assertNotContains(self.client.get('/c/b/gastos/'), 'Conteo')
        self.interno.user_permissions.clear()
        self.assertEqual(self.client.get(URL).status_code, 404)
