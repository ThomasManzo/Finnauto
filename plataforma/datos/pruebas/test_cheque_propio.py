"""Pagar con un cheque propio. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date, timedelta

from django.test import TestCase
from django.utils import timezone

from datos import models as m
from datos.caja_futura import reunir
from datos.compromisos import IMPUESTOS
from datos.cuentas import PAGAR, PROPIOS
from datos.gestion import COMPROBANTE, deudas_cargadas, por_pagar
from datos.pruebas import test_gestion
from datos.pruebas.test_gestion import GALICIA
from datos.pruebas.test_inicio import HOY

DE_ALLA = ('cuenta', 'saldo', 'venta', 'carga', 'deuda', 'setUp', 'tango', 'corrida', 'cuota', 'ruta', 'hacer', 'pagar', 'deshacer', 'lista', 'caja', 'archivo', 'cargar')


class ChequePropioPrueba(TestCase):
    cuenta, saldo, venta, carga, deuda, setUp, tango, corrida, cuota, ruta, hacer, pagar, deshacer, lista, caja, archivo, cargar = (getattr(test_gestion.GestionPrueba, n) for n in DE_ALLA)

    def con_cheque(self, f, dias=20, **otros):
        self.pagar(f, cuenta='cheque', vence_cheque=str(HOY + timedelta(days=dias)), **otros)
        return m.Marca.objects.filter(cuenta='cheque', repetida=False).latest('pk')

    def cheque(self, n=1, dias=20, **otros):
        return self.tango(n, dias, solapa=PROPIOS, **otros)

    def clases(self):
        return [(f['clase'], f['importe'], (f['cuando'] - HOY).days) for f in por_pagar(self.a, HOY)]

    def fotos(self, pagar, propios):
        """De qué día son las dos listas de Tango."""
        for solapa, dia in ((PAGAR, pagar), (PROPIOS, propios)):
            cuando = timezone.now()
            c = m.Corrida.objects.create(cliente=self.a, fuente=f'{solapa} A', inicio=cuando, fin=cuando, estado='ok', parametros=dict(foto=str(HOY + timedelta(days=dia))))
            m.Carga.objects.filter(cliente=self.a, solapa=solapa, corrida_alta__parametros={}).update(corrida_alta=c)

    def test_la_factura_queda_pagada_y_falta_el_cheque(self):
        f = self.tango(llega=-1)
        self.assertContains(self.client.get(self.ruta(f)), 'Con un cheque')
        self.pagar(f, cuenta='cheque', bien=False)  # Falta la fecha del cheque.
        self.assertFalse(m.Marca.objects.exists() or m.Comprobante.objects.exists())
        marca = self.con_cheque(f)
        self.assertContains(self.client.get('/c/a/pagos/'), 'Ahora falta que se debite el cheque')
        self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 100, 20)], [(20, 900)]))
        cheque = m.Comprobante.objects.get()
        r = self.client.get(self.ruta(cheque))
        for no in ('Con un cheque', 'Corregir datos', 'Quitar comprobante'):
            self.assertNotContains(r, no)
        self.pagar(cheque, cuenta='cheque', vence_cheque=str(HOY), bien=False)
        self.pagar(cheque)
        self.assertEqual((self.clases(), self.caja()), ([], [(0, 900)]))
        self.deshacer(bien=False, marca=marca)
        self.deshacer(marca=m.Marca.objects.get(origen=COMPROBANTE))
        self.deshacer(marca=marca)
        self.assertEqual((self.clases(), self.caja()), ([('Proveedores', 100, 5)], [(5, 900)]))

    def test_una_parte_y_una_retencion(self):
        self.con_cheque(self.tango(llega=-1), importe='40')
        self.assertEqual((self.clases(), self.caja()), ([('Proveedores', 60, 5), ('Cheques propios', 40, 20)], [(5, 940), (20, 900)]))
        self.con_cheque(self.tango(2, 6, llega=-1), 30, importe='90', saldar='1')
        self.assertEqual(self.clases(), [('Proveedores', 60, 5), ('Cheques propios', 40, 20), ('Cheques propios', 90, 30)])

    def test_el_cheque_que_despues_llega_de_tango_es_uno_solo(self):
        f = self.tango(llega=-1)
        self.con_cheque(f)
        cheque = self.cheque()
        self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 100, 20)], [(20, 900)]))
        m.Carga.objects.filter(pk=f.pk).update(baja_en=timezone.now())  # Tango ya la dio por paga.
        self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 100, 20)], [(20, 900)]))
        for estado, quedan in (('Debitado', 0), ('Anulado', 1)):
            m.Carga.objects.filter(pk=cheque.pk).update(datos=dict(cheque.datos, estado=estado))
            self.assertEqual(len(self.clases()), quedan, estado)

    def test_lo_pagado_no_se_lleva_el_cheque_de_tango(self):
        """La factura cargada a mano o en la planilla, el cheque y la fecha son iguales: el débito se sigue restando."""
        for quien, crear in (('Comercio inventado', lambda: (self.cargar(), m.Comprobante.objects.get())[1]),
                             ('Acreedor inventado', lambda: self.deuda(HOY + timedelta(days=5), acreedor='Acreedor inventado', concepto='otra cosa'))):
            with self.subTest(quien):
                f = crear()
                self.con_cheque(f, 5)
                self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 100, 5)], [(5, 900)]))
                cheque = self.cheque(dias=5, proveedor=quien)
                self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 100, 5)], [(5, 900)]))
                self.pagar(cheque)
                self.assertEqual((self.clases(), self.caja()), ([], [(0, 900)]))
                m.Marca.objects.all().delete()
                m.Comprobante.objects.all().delete()
                m.Carga.objects.all().delete()

    def test_el_cheque_que_ya_estaba_en_tango(self):
        # A mano: el mismo día y el mismo importe es ese cheque.
        self.cheque(proveedor='Comercio inventado', llega=-1)
        self.cargar(igual='si')
        marca = self.con_cheque(m.Comprobante.objects.get())
        self.assertEqual((marca.cheque.split()[0], m.Comprobante.objects.count()), (PROPIOS, 1))
        self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 100, 20)], [(20, 900)]))
        # Otra igual, con un cheque de otro día, es otro cheque.
        self.cargar(igual='si')
        self.con_cheque(m.Comprobante.objects.latest('pk'), 21)
        self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 100, 20), ('Cheques propios', 100, 21)], [(20, 900), (21, 800)]))

    def test_si_tango_ya_lo_tenia_y_debe_la_factura_es_otro(self):
        f, _ = self.tango(llega=-1), self.cheque(llega=-1)
        self.fotos(-1, -1)
        marca = self.con_cheque(f)
        self.assertEqual((marca.cheque, self.clases()), ('', [('Cheques propios', 100, 20)] * 2))

    def test_con_la_lista_de_cheques_mas_nueva_no_se_descuenta_dos_veces(self):
        f, _, _ = self.tango(llega=-1), self.tango(2, 8, llega=-1), self.cheque(llega=-1, emision=str(HOY))
        self.fotos(-3, 0)
        self.assertEqual(self.caja()[-1][1], 800)  # El cheque nuevo paga una de las dos.
        marca = self.con_cheque(f)
        self.assertEqual(marca.cheque.split()[0], PROPIOS)
        self.assertEqual((self.clases(), self.caja()[-1][1]), ([('Proveedores', 100, 8), ('Cheques propios', 100, 20)], 800))

    def test_uno_suelto(self):
        self.cargar(cheque='1')
        self.assertEqual((m.Comprobante.objects.get().tipo, self.clases()), ('propio', [('Cheques propios', 100, 5)]))
        c = m.Comprobante.objects.get()
        self.assertContains(self.client.get(f'/c/a/pagos/corregir/{c.pk}/'), 'value="1" checked')
        self.tango(1, 5, proveedor='Comercio inventado')  # Una factura igual no es el cheque.
        self.assertEqual(self.caja(), [(5, 800)])
        self.cheque(dias=5, proveedor='Comercio inventado')
        self.assertEqual(self.caja(), [(5, 800)])

    def test_en_dolares_el_cheque_es_en_pesos(self):
        self.cargar(moneda='USD', importe='10')
        c = m.Comprobante.objects.get()
        self.pagar(c, '10', queda='10', cuenta='cheque', vence_cheque=str(HOY), bien=False)
        self.pagar(c, '10', queda='10', pesos='500', cuenta='cheque', vence_cheque=str(HOY + timedelta(days=3)))
        self.assertEqual((self.clases(), self.caja()), ([('Cheques propios', 500, 3)], [(3, 500)]))

    def test_lo_estimado_descuenta_la_factura_y_no_el_cheque(self):
        for mes, importe in ((8, 0), (8, 300), (9, 300), (10, 300), (11, 300), (12, 0)):
            self.carga('Banco_movimientos', fecha=f'2026-{mes:02d}-{28 if importe else 1:02d}', cuenta='G', importe=str(-importe), categoria='Impuestos' if importe else 'Otros', concepto='x')
        f = self.carga(IMPUESTOS, impuesto='Tasa inventada', periodo='11/2026', vencimiento='2026-12-28', importe='100', estado='Pendiente')
        total = lambda: -sum(e['importe'] for e in reunir(self.a, HOY)['eventos'] if e['fecha'] and e['fecha'] <= date(2026, 12, 31))
        self.assertEqual(total(), 300)
        marca = self.con_cheque(f, 7)
        self.assertEqual(total(), 300)
        # Debitado y ya en el saldo: sale del banco, no de lo que falta.
        self.pagar(m.Comprobante.objects.get())
        self.assertEqual(total(), 300)
        m.Marca.objects.filter(origen=COMPROBANTE).update(dia=HOY - timedelta(days=1))
        self.carga('Banco_movimientos', fecha=str(HOY - timedelta(days=1)), cuenta='G', importe='-100', categoria='Impuestos', concepto='x')
        self.assertEqual(total(), 200)
        self.assertEqual(marca.cuenta, 'cheque')

    def test_el_cheque_no_reemplaza_el_gasto_fijo_del_mes(self):
        self.carga('Gastos_fijos', concepto='Alquiler', proveedor='Proveedor inventado', moneda='ARS', importe_mensual='70', desde='2026-01-01')
        fijos = lambda: [str(e['fecha']) for e in reunir(self.a, HOY)['eventos'] if e['tipo'] == 'gastos']
        antes = fijos()
        self.con_cheque(self.tango(llega=-1))
        self.assertTrue(antes)
        self.assertEqual(fijos(), antes)

    # --- Lo que marcó Astra

    def test_lo_que_falta_de_una_deuda_no_es_el_cheque(self):
        d = self.deuda(HOY + timedelta(days=5), acreedor='Acreedor inventado', concepto='otra cosa', importe='200')
        self.con_cheque(d, 5, importe='100', queda='200')
        self.assertEqual(self.caja(), [(5, 800)])
        cheque = self.cheque(dias=5, proveedor='Acreedor inventado')
        self.assertEqual((sorted(self.clases()), self.caja()), ([('Cargado a mano', 100, 5), ('Cheques propios', 100, 5)], [(5, 800)]))
        self.pagar(cheque)
        self.assertEqual((self.clases(), self.caja()), ([('Cargado a mano', 100, 5)], [(0, 900), (5, 800)]))

    def test_un_cheque_hecho_antes_que_la_lista_pago_otra_cosa(self):
        f, _ = self.tango(llega=-1), self.cheque(llega=-1, emision=str(HOY - timedelta(days=5)))
        self.fotos(-3, 0)
        self.assertEqual((self.con_cheque(f).cheque, self.clases()), ('', [('Cheques propios', 100, 20)] * 2))

    def test_dos_cheques_de_dias_seguidos_son_dos(self):
        self.con_cheque(self.tango(llega=-1))
        self.cheque(dias=21)
        self.assertEqual(self.caja(), [(20, 900), (21, 800)])

    def test_un_cheque_suelto_que_se_uso_no_se_estima_aparte(self):
        self.cargar(cheque='1', concepto='uno')
        self.cargar(igual='si', concepto='dos')
        self.con_cheque(m.Comprobante.objects.get(tipo='pagar'), 5)
        self.assertEqual([m.Comprobante.objects.count(), [d['concepto'] for d in deudas_cargadas(self.a, HOY, estimar=True)]], [2, ['dos']])
