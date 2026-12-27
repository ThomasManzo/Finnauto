"""«Por cobrar»: la otra mitad de «Por pagar». Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date, datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from datos import models as m
from datos.cuentas import COBRAR, TERCEROS
from datos.gestion import COBRO, OTRA, por_cobrar, por_pagar
from datos.pruebas import test_gestion
from datos.pruebas.test_gestion import GALICIA
from datos.pruebas.test_inicio import HOY

DE_ALLA = ('cuenta', 'saldo', 'venta', 'carga', 'deuda', 'setUp', 'corrida', 'hacer', 'pagar', 'deshacer', 'caja', 'archivo')


class CobrosPrueba(TestCase):
    cuenta, saldo, venta, carga, deuda, setUp, corrida, hacer, pagar, deshacer, caja, archivo = (getattr(test_gestion.GestionPrueba, n) for n in DE_ALLA)

    def factura(self, n=1, dias=5, pendiente='100', llega=-1, **otros):
        vence = str(HOY + timedelta(days=dias))
        return self.lista_tango(COBRAR, vence, llega, dict(empresa='A', cliente='Cliente inventado', codigo='C1', tipo='FAC', comprobante=f'A{n}', emision='2026-12-01', vencimiento=vence, total=pendiente, pendiente=pendiente, numero_interno=str(n)), otros)

    def cheque(self, n=1, dias=5, importe='100', llega=-1, **otros):
        fecha = str(HOY + timedelta(days=dias))
        return self.lista_tango(TERCEROS, fecha, llega, dict(empresa='A', cliente='Cliente inventado', codigo='C1', numero=str(n), banco='Banco inventado', fecha=fecha, importe=importe, estado='En cartera', codigo_estado='C', numero_interno=f'9{n}'), otros)

    def lista_tango(self, solapa, dia, llega, datos, otros):
        f = m.Carga.objects.create(cliente=self.a, solapa=solapa, clave=f'k{m.Carga.todos.count()}', datos=dict(datos, **otros))
        f.corrida_alta, f.fecha = self.corrida(llega), date.fromisoformat(dia)
        f.save()
        return f

    def ruta(self, f, codigo='a'):
        origen, clave = (f.solapa, f.clave) if isinstance(f, m.Carga) else (COBRO, f.pk)
        return f'/c/{codigo}/pagos/{origen}/{clave}/'

    def cargar(self, estado=302, **datos):
        base = dict(quien='Comercio inventado', concepto='bolsas', importe='100', moneda='ARS', fecha='2026-12-20', vence='2026-12-27')
        r = self.client.post('/c/a/cobros/cargar/', dict(base, **datos))
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    def lista(self):
        return [(f['clase'], f['importe'], (f['cuando'] - HOY).days, f['aparte']) for f in por_cobrar(self.a, HOY)]

    def test_todo_junto_y_ordenado(self):
        self.factura(1, -3)
        self.factura(2, 3)
        self.factura(3, -900)              # Muy vieja: va a revisar en «Pagos y cobros».
        self.factura(4, 3, pendiente='-50')  # A favor del cliente.
        self.cheque(1, 10)
        self.cheque(2, -10)
        self.cheque(3, 4, estado='Depositado', codigo_estado='D')
        self.cargar(vence='2026-12-31')
        self.assertEqual(self.lista(), [('Cheques', 100, -10, True), ('Facturas', 100, -3, False), ('Facturas', 100, 3, False), ('Cargado a mano', 100, 9, False), ('Cheques', 100, 10, False)])
        r = self.client.get('/c/a/cobros/')
        self.assertEqual([(s['nombre'], s['cantidad']) for s in r.context['secciones']], [('Vencido', 1), ('Próximos 7 días', 1), ('De 8 a 30 días', 2), ('Cheques para revisar', 1)])
        self.assertEqual([n for _, _, n, _ in r.context['numeros']], [1, 1, 3, 4])
        self.assertEqual([n for _, n in r.context['clases']], ['Facturas', 'Cheques', 'Cargado a mano'])
        self.assertEqual(por_pagar(self.a, HOY), [])
        self.assertNotContains(self.client.get('/c/a/pagos/'), 'Cliente inventado')

    def test_un_cobro_se_suma_hasta_que_el_banco_lo_muestre(self):
        f = self.factura()
        self.assertEqual(self.caja(), [(5, 1100)])
        self.pagar(f)
        self.assertEqual(self.caja(), [(0, 1100)])
        self.assertEqual(self.lista(), [])
        marca = m.Marca.objects.get()
        marca.dia = HOY - timedelta(days=1)
        marca.save()
        self.assertEqual(self.caja(), [])  # El saldo de ayer ya lo tiene.
        self.deshacer()
        self.assertEqual(self.caja(), [(5, 1100)])

    def test_otra_cuenta_no_toca_la_caja(self):
        self.pagar(self.factura(), cuenta=OTRA)
        self.assertEqual((self.caja(), self.lista()), ([], []))

    def test_si_la_cuenta_ya_no_esta_no_se_suma(self):
        self.pagar(self.factura())
        m.Marca.objects.update(cuenta='ARS Banco que no está')
        self.assertEqual(self.caja(), [])

    def test_parcial_y_lo_que_despues_carga_tango(self):
        f = self.factura()
        self.pagar(f, '40')
        self.assertEqual(self.lista(), [('Facturas', 60, 5, False)])
        self.assertEqual(self.caja(), [(0, 1040), (5, 1100)])
        f.datos['pendiente'] = '60'
        f.save()
        self.assertEqual(self.lista(), [('Facturas', 60, 5, False)])

    def test_con_retencion_la_factura_queda_saldada(self):
        f = self.factura()
        self.pagar(f, '90', saldar='1')
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 1090)]))
        r = self.client.get('/c/a/cobros/?ver=cobrado')
        self.assertContains(r, 'entraron')
        self.assertContains(r, 'Falta cargarlo en Tango')
        # En los pagos es igual.
        self.deshacer()
        self.deuda(HOY + timedelta(days=5), importe='100')
        d = m.Carga.objects.get(solapa='Deudas')
        self.pagar(d, '90', saldar='1')
        self.assertEqual((por_pagar(self.a, HOY), self.caja()[0]), ([], (0, 910)))

    def test_lo_vencido_no_se_cuenta_hasta_ponerle_fecha(self):
        f = self.factura(dias=-3)
        self.assertEqual(self.caja(), [])
        self.hacer(f, 'pasar', dia=str(HOY + timedelta(days=8)))
        self.assertEqual((self.caja(), self.lista()), ([(8, 1100)], [('Facturas', 100, 8, False)]))

    def test_cobrar_con_un_cheque(self):
        f = self.factura()
        self.pagar(f, cuenta='cheque', bien=False)  # Falta la fecha del cheque.
        self.assertFalse(m.Marca.objects.exists())
        self.pagar(f, '90', cuenta='cheque', saldar='1', vence_cheque=str(HOY + timedelta(days=20)))
        self.assertEqual((self.lista(), self.caja()), ([('Cheques', 90, 20, False)], [(20, 1090)]))
        cheque = m.Comprobante.objects.get()
        r = self.client.get(self.ruta(cheque))
        self.assertNotContains(r, 'Quitar comprobante')  # Se va deshaciendo el cobro, no por su cuenta.
        self.assertNotContains(r, 'Con un cheque')
        self.pagar(cheque, '90', queda='90', cuenta='cheque', vence_cheque=str(HOY), bien=False)
        self.pagar(cheque, '90', queda='90')
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 1090)]))
        de_la_factura = m.Marca.objects.get(origen=COBRAR)
        self.deshacer(bien=False, marca=de_la_factura)
        self.deshacer(marca=m.Marca.objects.get(origen=COBRO))
        self.deshacer(marca=de_la_factura)
        self.assertEqual(self.lista(), [('Facturas', 100, 5, False)])

    def test_el_cheque_que_despues_llega_de_tango_es_uno_solo(self):
        f = self.factura()
        self.pagar(f, cuenta='cheque', vence_cheque=str(HOY + timedelta(days=20)))
        cheque = self.cheque(dias=20, llega=1)
        self.assertEqual((self.lista(), self.caja()), ([('Cheques', 100, 20, False)], [(20, 1100)]))
        # Se deposita: en Tango cambia de estado y acá no reaparece el cargado a mano.
        cheque.datos.update(estado='Depositado', codigo_estado='D')
        cheque.save()
        self.assertEqual((self.lista(), self.caja()), ([], []))

    def test_si_el_cheque_ya_estaba_no_se_carga_otro(self):
        self.cheque(dias=20)
        self.pagar(self.factura(), cuenta='cheque', vence_cheque=str(HOY + timedelta(days=20)))
        self.assertFalse(m.Comprobante.objects.exists())
        self.assertEqual(self.lista(), [('Cheques', 100, 20, False)])

    # --- Lo que marcó la revisión

    def con_cheque(self, f, dias=20, **otros):
        self.pagar(f, cuenta='cheque', vence_cheque=str(HOY + timedelta(days=dias)), **otros)
        return m.Marca.objects.filter(clave=str(f.clave if isinstance(f, m.Carga) else f.pk)).latest('pk')

    def test_el_saldo_de_hoy_ya_tiene_lo_que_entro_hoy(self):
        self.saldo(self.galicia, HOY, 1100)
        self.pagar(self.factura())
        self.assertEqual(self.caja(), [(0, 1100)])  # Los 1.100 del saldo, sin sumarle otros 100.

    def test_lo_cobrado_por_mercado_pago_no_se_suma_dos_veces(self):
        mp = self.cuenta(entidad='Mercado Pago', identificador='mp')
        m.SaldoDiario.objects.create(cliente=self.a, base_identidad='x', cuenta=mp, moneda='ARS', fecha=HOY - timedelta(days=1), fuente='mp_saldo.csv', disponible=0, saldo=0)
        m.Movimiento.objects.create(cliente=self.a, base_identidad='x', cuenta=mp, moneda='ARS', corrida=self.corrida(0), fecha=HOY, fecha_acreditacion=HOY, fuente='mp_movimientos.csv', clave='1', monto=100,
                                    liberado_en=timezone.make_aware(datetime.combine(HOY + timedelta(days=2), time(12))))
        self.pagar(self.factura(), cuenta='ARS Mercado Pago mp')
        self.assertEqual(self.caja(), [(2, 1100)])

    def test_el_cheque_cargado_a_mano_antes_es_el_mismo(self):
        self.cargar(quien='Cliente inventado', cheque='1', vence=str(HOY + timedelta(days=20)))
        cheque, f = m.Comprobante.objects.get(), self.factura()
        marca = self.con_cheque(f)
        self.assertEqual((self.lista(), self.caja()), ([('Cheques', 100, 20, False)], [(20, 1100)]))
        self.hacer(cheque, 'quitar', bien=False)
        # Otra factura igual ya no puede usar ese cheque: es otro.
        self.con_cheque(self.factura(2))
        self.assertEqual(self.caja(), [(20, 1200)])
        self.pagar(cheque)
        self.deshacer(bien=False, marca=marca)

    def test_un_cheque_de_tango_paga_una_sola_factura(self):
        self.cheque(dias=20)
        self.con_cheque(self.factura(1))
        self.con_cheque(self.factura(2))
        self.assertEqual((self.caja(), m.Comprobante.objects.count()), ([(20, 1200)], 1))
        self.cheque(2, dias=20, llega=1)  # Llega el segundo: es el que faltaba.
        self.assertEqual(self.caja(), [(20, 1200)])

    def test_el_cheque_que_ya_se_acredito(self):
        cheque, f = self.cheque(dias=0), self.factura()
        self.pagar(cheque)
        marca = self.con_cheque(f, 0)
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 1100)]))
        self.assertNotContains(self.client.get('/c/a/cobros/'), 'Ahora falta cobrar el cheque')
        self.deshacer(marca=marca)  # El cheque se había cobrado antes: no molesta.
        self.assertEqual(self.lista(), [('Facturas', 100, 5, False)])
        # Uno rechazado, o uno ya depositado de otro día, no es este.
        cheque.datos.update(estado='Rechazado', codigo_estado='R')
        cheque.save()
        self.con_cheque(f, 0)
        self.assertEqual(m.Comprobante.objects.count(), 1)

    def test_usar_un_cheque_cargado_no_descarta_los_otros(self):
        for importe in ('100', '200'):
            self.cargar(quien='Cliente inventado', cheque='1', importe=importe, vence=str(HOY + timedelta(days=20)))
        self.con_cheque(self.factura(1))
        self.con_cheque(self.factura(2, pendiente='200'), importe='200', queda='200')
        self.assertEqual((self.caja(), m.Comprobante.objects.count()), ([(20, 1300)], 2))

    def test_no_sirve_un_cheque_rechazado_ni_uno_que_cambio_de_importe(self):
        self.cargar(quien='Cliente inventado', cheque='1', vence=str(HOY + timedelta(days=20)))
        cheque = self.cheque(dias=20, llega=1, estado='Rechazado', codigo_estado='R')
        self.con_cheque(self.factura(1))
        self.assertEqual((self.lista(), m.Comprobante.objects.count()), ([('Cheques', 100, 20, False)], 2))
        self.deshacer()
        antes = dict(datos=dict(cheque.datos))
        cheque.datos.update(importe='150', estado='En cartera', codigo_estado='C')
        cheque.save()
        m.Cambio.objects.create(cliente=self.a, corrida=self.corrida(2), tipo='carga', registro=cheque.pk, accion='modificado', antes=antes, despues=dict(datos=cheque.datos))
        self.con_cheque(m.Carga.objects.get(solapa=COBRAR))
        self.assertEqual(m.Marca.objects.filter(deshecha_en=None).exclude(cheque='').count(), 0)

    def test_no_se_deshace_la_factura_si_el_cheque_que_ya_estaba_se_cobro(self):
        cheque = self.cheque(dias=20)
        marca = self.con_cheque(self.factura())
        self.pagar(cheque)
        self.deshacer(bien=False, marca=marca)
        self.deshacer(marca=m.Marca.objects.get(origen=TERCEROS))
        self.deshacer(marca=marca)
        self.assertCountEqual(self.lista(), [('Facturas', 100, 5, False), ('Cheques', 100, 20, False)])

    def test_se_sigue_reconociendo_cuando_tango_baja_lo_pendiente(self):
        self.cargar(quien='Cliente inventado', importe='60')
        f = self.factura(llega=1, total='100', pendiente='60')
        self.assertEqual(self.caja(), [(5, 1060)])
        antes = dict(datos=dict(f.datos))
        f.datos['pendiente'] = '40'
        f.save()
        m.Cambio.objects.create(cliente=self.a, corrida=self.corrida(2), tipo='carga', registro=f.pk, accion='modificado', antes=antes, despues=dict(datos=f.datos))
        self.assertEqual((self.lista(), self.caja()), ([('Facturas', 40, 5, False)], [(5, 1040)]))

    def test_una_factura_cargada_no_es_el_cheque_del_mismo_importe(self):
        self.cargar(quien='Cliente inventado')
        self.cheque(llega=1)
        self.assertCountEqual(self.lista(), [('Cargado a mano', 100, 5, False), ('Cheques', 100, 5, False)])
        f = self.factura(llega=1)
        self.assertCountEqual(self.lista(), [('Facturas', 100, 5, False), ('Cheques', 100, 5, False)])
        f.baja_en = timezone.now()  # Se cobró en Tango.
        f.save()
        self.assertEqual(self.lista(), [('Cheques', 100, 5, False)])

    def test_marcado_antes_de_que_llegue_por_tango(self):
        self.cargar(quien='Cliente inventado')
        self.pagar(m.Comprobante.objects.get())
        self.factura(llega=1)
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 1100)]))

    def test_un_cheque_con_fecha_pasada(self):
        f = self.cheque(dias=-4)
        self.assertEqual((self.lista(), self.caja()), ([('Cheques', 100, -4, True)], []))
        self.assertContains(self.client.get('/c/a/'), '1 cheque con fecha pasada en cartera')
        self.hacer(f, 'pasar', dia=str(HOY + timedelta(days=1)))
        self.assertEqual((self.lista(), self.caja()), ([('Cheques', 100, 1, False)], [(1, 1100)]))
        self.pagar(f, cuenta=OTRA)
        self.assertEqual((self.lista(), self.caja()), ([], []))
        # Tango lo pasa a otro estado: ya no falta cargarlo.
        self.assertContains(self.client.get('/c/a/cobros/?ver=cobrado'), 'Falta cargarlo en Tango')
        f.datos.update(estado='Entregado', codigo_estado='E')
        f.save()
        self.assertNotContains(self.client.get('/c/a/cobros/?ver=cobrado'), 'Falta cargarlo en Tango')

    def test_cargar_avisa_si_ya_esta_y_se_corrige(self):
        self.factura()
        r = self.cargar(200, quien='Cliente inventado', archivo=self.archivo())
        self.assertContains(r, 'Parece que ya está en la lista')
        self.cargar(quien='Cliente inventado', igual='si', cheque='1', importe='100')
        c = m.Comprobante.objects.get()
        self.assertEqual(c.tipo, 'cheque')
        self.assertCountEqual(self.lista(), [('Facturas', 100, 5, False), ('Cheques', 100, 5, False)])
        r = self.client.post(f'/c/a/cobros/corregir/{c.pk}/', dict(quien='Otro', importe='70', moneda='ARS', fecha='2026-12-20', vence='2026-12-27', igual='si'))
        self.assertEqual(r.status_code, 302)
        c.refresh_from_db()
        self.assertEqual((c.quien, c.importe, c.tipo), ('Otro', 70, 'cobrar'))
        self.assertEqual(self.client.get(f'/c/a/pagos/corregir/{c.pk}/').status_code, 404)  # No es un pago.
        self.hacer(c, 'quitar')
        self.assertEqual(len(self.lista()), 1)

    def test_ya_cobrado_y_archivo(self):
        self.cargar(pagado='1', dia=str(HOY), cuenta=GALICIA, archivo=self.archivo())
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 1100)]))
        self.assertEqual(m.Adjunto.objects.get().origen, COBRO)
        self.client.get('/c/a/cobros/')  # Ahí se ve y se va el cartel de lo que se hizo.
        self.assertNotContains(self.client.get('/c/a/pagos/?ver=pagado'), 'Comercio inventado')
        self.assertContains(self.client.get('/c/a/cobros/?ver=cobrado'), 'Comercio inventado')

    def test_en_dolares(self):
        m.Cotizacion.objects.create(cliente=self.a, base_identidad='x', origen='bna', fecha=HOY, tipo='oficial', compra=950, venta=1000, fuente='bna')
        self.cargar(moneda='USD', importe='10')
        self.assertEqual(self.caja(), [(5, 11000)])
        c = m.Comprobante.objects.get()
        self.pagar(c, '10', queda='10', bien=False)
        self.pagar(c, '10', queda='10', pesos='9500', cuenta='cheque', vence_cheque=str(HOY + timedelta(days=3)))
        self.assertEqual((self.lista(), self.caja()), ([('Cheques', 9500, 3, False)], [(3, 10500)]))
        self.deshacer()
        # Vencido y en dólares: la prueba «se cobra todo lo vencido» lo pasa a pesos.
        m.Comprobante.objects.filter(tipo='cobrar').update(vence=HOY - timedelta(days=1), fecha=HOY - timedelta(days=9))
        self.cargar(moneda='USD', importe='5', vence='2027-03-01')
        r = self.client.get('/c/a/caja/?si=vencido')
        self.assertContains(r, '10.000,00')
        self.assertEqual(self.caja(), [])

    def test_mercado_pago_se_ve_y_no_se_marca(self):
        mp = self.cuenta(entidad='Mercado Pago', identificador='mp')
        m.SaldoDiario.objects.create(cliente=self.a, base_identidad='x', cuenta=mp, moneda='ARS', fecha=HOY - timedelta(days=1), fuente='mp_saldo.csv', disponible=0, saldo=0)
        cuando = timezone.make_aware(datetime.combine(HOY + timedelta(days=2), time(12)))
        m.Movimiento.objects.create(cliente=self.a, base_identidad='x', cuenta=mp, moneda='ARS', corrida=self.corrida(0), fecha=HOY, fecha_acreditacion=HOY, fuente='mp_movimientos.csv', clave='1', monto=30, liberado_en=cuando)
        self.assertEqual(self.lista(), [('Mercado Pago', 30, 2, False)])
        for n, dias in ((2, -1), (3, 0)):  # Liberado después del último saldo: un renglón solo, hoy.
            m.Movimiento.objects.create(cliente=self.a, base_identidad='x', cuenta=mp, moneda='ARS', corrida=self.corrida(0), fecha=HOY, fecha_acreditacion=HOY, fuente='mp_movimientos.csv', clave=str(n), monto=5, liberado_en=cuando + timedelta(days=dias - 2))
        m.SaldoDiario.objects.filter(cuenta=mp).update(fecha=HOY - timedelta(days=3))
        self.assertEqual(self.lista(), [('Mercado Pago', 10, 0, False), ('Mercado Pago', 30, 2, False)])
        r = self.client.get('/c/a/cobros/')
        self.assertContains(r, 'Mercado Pago libera')
        self.assertNotContains(r, 'Marcar cobrado')

    def test_pagos_y_cobros_descuenta_y_lo_dice(self):
        self.factura(1)
        self.pagar(self.factura(2), '100')
        m.Corrida.objects.create(cliente=self.a, fuente=f'{COBRAR} A', inicio=timezone.now(), fin=timezone.now(), estado='ok', parametros=dict(foto=str(HOY)))
        r = self.client.get('/c/a/cuentas/')
        self.assertContains(r, '?ver=cobrado')
        self.assertEqual(r.context['cobrar']['cantidad'], 1)

    def test_avisos_de_inicio(self):
        self.factura(1, -3)
        self.cargar(vence='2026-12-21')
        self.assertContains(self.client.get('/c/a/'), '2 comprobantes vencidos de clientes')

    def test_permisos(self):
        operativo = get_user_model().objects.create_user('operativo', password='una clave larga 123')
        m.Membresia.objects.create(usuario=operativo, cliente=self.a, rol='operativo')
        f = self.factura()
        self.client.force_login(operativo)
        for ruta in ('/c/a/cobros/', '/c/a/cobros/cargar/', self.ruta(f)):
            self.assertEqual(self.client.get(ruta).status_code, 404)
        self.assertEqual(self.client.post(self.ruta(f), dict(accion='pagar', queda='100', importe='100', dia=str(HOY), cuenta=GALICIA)).status_code, 404)
        self.assertFalse(m.Marca.objects.exists())
