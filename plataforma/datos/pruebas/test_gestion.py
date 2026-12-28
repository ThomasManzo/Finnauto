"""«Por pagar»: marcar, pasar de fecha, deshacer y cargar comprobantes. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from datos import models as m
from datos.caja_futura import previsto, reunir
from datos.compromisos import CUOTAS, IMPUESTOS
from datos.cuentas import PAGAR, PROPIOS
from datos.gestion import COMPROBANTE, OTRA, Gestion, Marcas, leer_importe, por_pagar
from datos.pruebas import test_inicio
from datos.pruebas.test_inicio import HOY

PDF, PNG = b'%PDF-1.4 inventado', b'\x89PNG\r\n\x1a\ninventado'
GALICIA = 'ARS Galicia galicia'


class GestionPrueba(TestCase):
    cuenta, saldo, venta, carga, deuda = (getattr(test_inicio.InicioPrueba, n) for n in ('cuenta', 'saldo', 'venta', 'carga', 'deuda'))

    def setUp(self):
        test_inicio.InicioPrueba.setUp(self)
        self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))
        self.galicia = self.cuenta()
        self.saldo(self.galicia, HOY - timedelta(days=1), 1000)

    # --- Ayudas

    def tango(self, n=1, dias=5, pendiente='100', solapa=PAGAR, llega=1, **otros):
        """`llega`: cuántas horas después (o antes) de ahora entró."""
        vence = str(HOY + timedelta(days=dias))
        d = dict(empresa='A', proveedor='Proveedor inventado', codigo='X1', tipo='FAC', comprobante=f'A{n}', emision='2026-12-01', vencimiento=vence, total=pendiente, pendiente=pendiente, numero_interno=str(n))
        if solapa == PROPIOS:
            d.update(fecha=vence, importe=pendiente, estado='Al Cobro', numero=str(n))
        f = self.carga(solapa, **dict(d, **otros))
        f.corrida_alta = self.corrida(llega)
        f.fecha = date.fromisoformat(vence)
        f.save()
        return f

    def corrida(self, horas):
        cuando = timezone.now() + timedelta(hours=horas)
        return m.Corrida.objects.create(cliente=self.a, fuente='ejemplo', inicio=cuando, fin=cuando, estado='ok')

    def cuota(self, dias=5, importe='100', **otros):
        return self.carga(CUOTAS, **dict(dict(banco='BANCO INVENTADO', empresa='A', linea='Préstamo 1', cuota='3', vencimiento=str(HOY + timedelta(days=dias)), capital=importe, interes='0', estado='Pendiente'), **otros))

    def ruta(self, f, codigo='a'):
        origen, clave = (f.solapa, f.clave) if isinstance(f, m.Carga) else (COMPROBANTE, f.pk)
        return f'/c/{codigo}/pagos/{origen}/{clave}/'

    def hacer(self, f, accion, queda='100', bien=True, **datos):
        r = self.client.post(self.ruta(f), dict(dict(accion=accion, queda=queda), **datos))
        self.assertEqual(r.status_code, 302 if bien else 400)
        return r

    def pagar(self, f, importe='100', dia=HOY, cuenta=GALICIA, **otros):
        return self.hacer(f, 'pagar', importe=importe, dia=str(dia), cuenta=cuenta, **otros)

    def deshacer(self, bien=True, marca=None):
        marca = marca or m.Marca.objects.filter(deshecha_en=None, repetida=False).latest('pk')
        r = self.client.post(f'/c/a/pagos/{marca.origen}/{marca.clave}/', dict(accion='deshacer', marca=marca.pk))
        self.assertEqual(r.status_code, 302 if bien else 400)
        return r

    def lista(self):
        return [(f['quien'], f['importe'], str(f['cuando'])) for f in por_pagar(self.a, HOY)]

    def caja(self):
        """El saldo de cada día que cambia algo."""
        antes, dias = Decimal(1000), []
        for d in previsto(self.a, HOY):
            if d['termina'] != antes:
                dias.append(((d['fecha'] - HOY).days, d['termina']))
            antes = d['termina']
        return dias

    def archivo(self, contenido=PDF, nombre='factura.pdf'):
        return SimpleUploadedFile(nombre, contenido)

    def cargar(self, estado=302, **datos):
        base = dict(quien='Comercio inventado', concepto='bolsas', importe='100', moneda='ARS', fecha='2026-12-20', vence='2026-12-27')
        r = self.client.post('/c/a/pagos/cargar/', dict(base, **datos))
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    # --- Marcar

    def test_todo_junto_y_ordenado(self):
        self.deuda(HOY + timedelta(days=9), acreedor='A mano')
        self.deuda(None, acreedor='Sin fecha')
        self.tango(1, -3)
        self.tango(2, 3, solapa=PROPIOS)
        self.cuota(5)
        self.carga(IMPUESTOS, impuesto='Tasa inventada', periodo='11/2026', vencimiento='2026-12-23', importe='100', estado='Pendiente')
        self.carga('Contenedor_pagos', id='1', fecha='2026-12-24', contenedor='C1', concepto='saldo', moneda='USD', importe='50', estado='previsto')
        self.assertEqual([(f['clase'], str(f['cuando'])) for f in por_pagar(self.a, HOY)],
                         [('Proveedores', '2026-12-19'), ('Impuestos', '2026-12-23'), ('Contenedores', '2026-12-24'), ('Cheques propios', '2026-12-25'), ('Préstamos', '2026-12-27'), ('Cargado a mano', '2026-12-31'), ('Cargado a mano', 'None')])
        r = self.client.get('/c/a/pagos/')
        self.assertContains(r, 'Vencido')
        self.assertEqual([s['nombre'] for s in r.context['secciones']], ['Vencido', 'Próximos 7 días', 'De 8 a 30 días', 'Sin fecha'])
        self.assertEqual([s['cantidad'] for s in self.client.get('/c/a/pagos/?clase=prestamos').context['secciones']], [1])
        self.assertEqual(self.client.get('/c/a/pagos/?clase=nada').context['clase'], '')

    def test_un_pago_de_hoy_se_resta_hasta_que_el_banco_lo_muestre(self):
        f = self.deuda(HOY + timedelta(days=5))
        self.assertEqual(self.caja(), [(5, 900)])
        self.pagar(f)
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 900)]))  # Ya no falta pagarlo, y el saldo de ayer todavía no lo tiene.
        self.saldo(self.galicia, HOY, 950)
        self.assertEqual(self.caja()[0], (0, 850))                        # El de hoy puede ser de antes de pagar.
        m.Marca.objects.update(dia=HOY - timedelta(days=1))
        self.assertEqual([x for x in reunir(self.a, HOY)['eventos'] if x['tipo'] == 'pagados'], [])

    def test_cada_origen_se_marca_y_se_deshace(self):
        casos = (self.deuda(HOY + timedelta(days=5), acreedor='A mano'), self.tango(1), self.tango(2, 6, solapa=PROPIOS), self.cuota(7),
                 self.carga(IMPUESTOS, impuesto='Tasa inventada', periodo='11/2026', vencimiento='2026-12-30', importe='100', estado='Pendiente'),
                 self.carga('Contenedor_pagos', id='1', fecha='2026-12-31', contenedor='C1', concepto='saldo', moneda='ARS', importe='100', estado='previsto'))
        antes, caja = self.lista(), self.caja()
        self.assertEqual((len(antes), caja[-1][1]), (6, 400))
        for f in casos:
            with self.subTest(f.solapa):
                self.pagar(f, dia=HOY - timedelta(days=1))
                self.assertEqual(len(self.lista()), 5)
                self.assertEqual(self.caja()[-1][1], 500)  # El saldo de ese día ya lo tiene: deja de restarse.
                self.deshacer()
                self.assertEqual((self.lista(), self.caja()), (antes, caja))
        self.assertFalse(m.Carga.todos.filter(datos__estado='Pagado').exists())

    def test_otra_cuenta_no_toca_la_caja(self):
        self.pagar(self.deuda(HOY + timedelta(days=5)), cuenta=OTRA)
        self.assertEqual((self.lista(), self.caja()), ([], []))

    def test_pagos_parciales_y_lo_que_despues_carga_tango(self):
        f = self.tango()
        self.pagar(f, '40', dia=HOY - timedelta(days=1))
        def tango(pendiente):
            m.Carga.objects.filter(pk=f.pk).update(datos=dict(f.datos, pendiente=pendiente))
            return [q for _, q, _ in self.lista()]
        self.assertEqual([tango(p) for p in ('100', '60', '50', '110')], [[60], [60], [50], [70]])
        tango('60')
        self.pagar(f, '20', dia=HOY - timedelta(days=1), queda='60')
        self.assertEqual([tango(p) for p in ('60', '40', '100')], [[40], [40], [80]])
        primera = m.Marca.objects.earliest('pk')
        self.assertIn('Deshacé primero', self.deshacer(False, primera).context['error'])
        tango('60')
        self.deshacer()
        self.assertEqual([q for _, q, _ in self.lista()], [60])
        self.deshacer()
        self.assertEqual([tango(p) for p in ('100',)], [[100]])

    def test_dos_toques_seguidos_son_un_solo_pago(self):
        f = self.deuda(HOY)
        self.pagar(f)
        r = self.hacer(f, 'pagar', bien=False, importe='100', dia=str(HOY), cuenta=GALICIA)
        self.assertEqual((r.context['error'], m.Marca.objects.count()), ('Este pago ya no está pendiente.', 1))
        g = self.deuda(HOY, acreedor='Otro')
        self.pagar(g, '40')
        r = self.hacer(g, 'pagar', bien=False, importe='40', dia=str(HOY), cuenta=GALICIA)
        self.assertIn('cambió mientras lo mirabas', r.context['error'])
        self.assertEqual(m.Marca.objects.count(), 2)

    def test_datos_que_no_van(self):
        f = self.deuda(HOY)
        for datos, dice in ((dict(importe=''), 'Falta poner el importe'), (dict(importe='mil'), 'No se entiende'), (dict(importe='1000'), 'bastante más'), (dict(importe='-5'), 'No se entiende'), (dict(importe='0'), 'Revisá el importe'),
                            (dict(dia=''), 'Falta el día'), (dict(dia='2026-12-23'), 'Otra fecha'), (dict(dia='2020-01-01'), 'Revisá el día'), (dict(cuenta=''), 'De qué cuenta'.lower()), (dict(cuenta='ARS Inventada'), 'de qué cuenta')):
            with self.subTest(datos):
                r = self.hacer(f, 'pagar', bien=False, **dict(dict(importe='100', dia=str(HOY), cuenta=GALICIA), **datos))
                self.assertIn(dice, r.context['error'])
        self.assertIn('de hoy en adelante', self.hacer(f, 'pasar', bien=False, dia='2026-12-21').context['error'])
        self.assertIn('No se entendió', self.hacer(f, 'otra', bien=False).context['error'])
        self.assertEqual(m.Marca.objects.count(), 0)

    def test_importes_escritos_de_muchas_formas(self):
        for texto, valor in (('1.250.000,50', '1250000.50'), ('1250000,5', '1250000.5'), ('1250000.50', '1250000.50'), ('1.250', '1250'), ('$ 1.250.000', '1250000'), ('US$ 43.001,50', '43001.50'), ('12.5', '12.5')):
            self.assertEqual(leer_importe(texto), Decimal(valor), texto)
        for malo in ('1,250.00', '12.50.00', '1.25.000', '1e5', '٣', '100,123'):
            with self.assertRaises(Exception, msg=malo):
                leer_importe(malo)

    def test_en_dolares_pide_los_pesos(self):
        m.Cotizacion.objects.create(cliente=self.a, origen='x', fecha=HOY, tipo='oficial', moneda='ARS', moneda_base='USD', compra=10, venta=10, fuente='x')
        f = self.carga('Contenedor_pagos', id='1', fecha='2026-12-31', contenedor='C1', concepto='saldo', moneda='USD', importe='50', estado='previsto')
        self.assertEqual(self.caja(), [(9, 500)])
        self.assertIn('cuántos pesos', self.hacer(f, 'pagar', '50', False, importe='50', dia=str(HOY), cuenta=GALICIA).context['error'])
        self.pagar(f, '50', queda='50', pesos='600')
        self.assertEqual(self.caja(), [(0, 400)])

    def test_un_pago_en_pesos_no_sale_de_una_cuenta_en_dolares(self):
        self.saldo(self.cuenta('Galicia', moneda='USD', identificador='dolares'), HOY, 10)
        r = self.hacer(self.deuda(HOY), 'pagar', bien=False, importe='100', dia=str(HOY), cuenta='USD Galicia dolares')
        self.assertIn('en pesos', r.context['error'])

    # --- Otra fecha

    def test_pasar_de_fecha_mueve_la_caja_y_los_avisos(self):
        f = self.deuda(HOY - timedelta(days=2))
        self.assertEqual(self.caja(), [(0, 900)])
        self.hacer(f, 'pasar', dia=str(HOY + timedelta(days=12)))
        self.assertEqual((self.lista(), self.caja()), ([('Proveedor inventado', 100, '2027-01-03')], [(12, 900)]))
        self.assertNotIn('Vencido', [a['chip'] for a in self.client.get('/c/a/').context['avisos']])
        self.assertContains(self.client.get(self.ruta(f)), 'Pasado al 3 ene')
        self.deshacer()
        self.assertEqual(self.caja(), [(0, 900)])

    def test_pasar_lo_de_tango_y_una_cuota_vencida(self):
        f, c = self.tango(1, -3), self.cuota(-4)
        self.assertEqual(self.caja(), [(0, 900)])  # Lo vencido con proveedores se resta hoy; lo vencido con bancos, no.
        self.hacer(f, 'pasar', dia=str(HOY + timedelta(days=3)))
        self.hacer(c, 'pasar', dia=str(HOY + timedelta(days=4)))
        self.assertEqual(self.caja(), [(3, 900), (4, 800)])

    # --- Lo estimado de todos los meses

    def test_marcar_un_impuesto_no_lo_estima_de_nuevo(self):
        for mes, importe in ((8, 0), (8, 300), (9, 300), (10, 300), (11, 300), (12, 0)):
            self.carga('Banco_movimientos', fecha=f'2026-{mes:02d}-{28 if importe else 1:02d}', cuenta='G', importe=str(-importe), categoria='Impuestos' if importe else 'Otros', concepto='x')
        f = self.carga(IMPUESTOS, impuesto='Tasa inventada', periodo='11/2026', vencimiento='2026-12-28', importe='100', estado='Pendiente')
        total = lambda: -sum(e['importe'] for e in reunir(self.a, HOY)['eventos'] if e['fecha'] and e['fecha'] <= date(2026, 12, 31))
        self.assertEqual(total(), 300)
        self.pagar(f)
        self.assertEqual(total(), 300)
        self.deshacer()
        self.hacer(f, 'pasar', dia='2027-01-08')
        self.assertEqual(total(), 200)  # Lo que se pasó a enero no se estima en diciembre.

    # --- Comprobantes

    def test_cargar_con_archivo_y_verlo(self):
        self.cargar(archivo=self.archivo(nombre='../mi "factura".pdf'))
        c = m.Comprobante.objects.get()
        self.assertEqual((self.lista(), self.caja()), ([('Comercio inventado', 100, '2026-12-27')], [(5, 900)]))
        a = m.Adjunto.objects.get()
        self.assertEqual((a.origen, a.clave, a.nombre), (COMPROBANTE, str(c.pk), 'mi factura.pdf'))
        r = self.client.get(f'/c/a/pagos/archivo/{a.pk}/')
        self.assertEqual((r.content, r['Content-Type'], r['X-Content-Type-Options']), (PDF, 'application/pdf', 'nosniff'))
        self.assertContains(self.client.get(self.ruta(c)), 'mi factura.pdf')
        self.assertContains(self.client.get('/c/a/'), 'Comercio inventado')

    def test_ya_pagado_se_carga_y_se_marca_junto_o_nada(self):
        self.cargar(400, pagado='1', dia=str(HOY), cuenta='')
        self.assertEqual((m.Comprobante.objects.count(), m.Marca.objects.count()), (0, 0))
        self.cargar(pagado='1', dia=str(HOY), cuenta=GALICIA)
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 900)]))
        self.assertContains(self.client.get('/c/a/pagos/?ver=pagado'), 'Falta verlo en el banco')

    def test_un_error_no_pierde_el_archivo(self):
        r = self.cargar(400, importe='', archivo=self.archivo())
        borrador = r.context['borrador']
        self.assertContains(r, 'factura.pdf', status_code=400)
        self.cargar(borrador=borrador.pk)
        self.assertEqual(m.Adjunto.objects.get().origen, COMPROBANTE)

    def test_un_borrador_se_usa_una_sola_vez(self):
        from datos.acceso import para_usuario
        borrador = self.cargar(400, importe='', archivo=self.archivo()).context['borrador']
        self.cargar(borrador=borrador.pk)
        with self.assertRaisesMessage(Exception, 'ya se usó'):
            Gestion(para_usuario(self.usuario), self.a).asignar(borrador, 'Deudas', 'otra')
        self.assertEqual(m.Adjunto.objects.get().origen, COMPROBANTE)

    def test_archivos_que_no_van(self):
        for contenido, nombre in ((b'<html>', 'factura.pdf'), (b'', 'vacio.pdf'), (b'MZ', 'programa.exe')):
            self.assertIn('PDF, JPG o PNG', self.cargar(400, archivo=self.archivo(contenido, nombre)).context['error'] or 'PDF, JPG o PNG')
        with patch('datos.gestion.MEGAS', 0):
            self.assertIn('pesa más', self.cargar(400, archivo=self.archivo()).context['error'])
        self.assertFalse(m.Comprobante.objects.exists() or m.Adjunto.objects.exists())

    def test_si_ya_esta_se_adjunta_a_ese(self):
        f = self.tango(1, 5, proveedor='COMERCIO INVENTADO SRL')
        r = self.cargar(200, archivo=self.archivo())
        self.assertContains(r, 'Parece que ya está en la lista')
        self.assertFalse(m.Comprobante.objects.exists())
        self.client.post('/c/a/pagos/cargar/', dict(es=f'{PAGAR}/{f.clave}', borrador=r.context['borrador'].pk))
        self.assertEqual((m.Adjunto.objects.get().clave, len(self.lista())), (f.clave, 1))
        r = self.cargar(200, quien='Alguien distinto', archivo=self.archivo())
        self.assertContains(r, 'Este comprobante ya está cargado')
        # El mismo archivo en el mismo pago no se duplica ni da error.
        r = self.cargar(200, archivo=self.archivo())
        self.assertEqual(self.client.post('/c/a/pagos/cargar/', dict(es=f'{PAGAR}/{f.clave}', borrador=r.context['borrador'].pk)).status_code, 302)
        self.assertEqual(m.Adjunto.objects.exclude(clave='').count(), 1)
        self.cargar(igual='si')
        self.assertEqual(len(self.lista()), 2)

    def test_el_mismo_por_dos_caminos_es_uno_solo(self):
        self.cargar(archivo=self.archivo())
        c, f = m.Comprobante.objects.get(), self.tango(1, 6, proveedor='COMERCIO INVENTADO')
        fila, = por_pagar(self.a, HOY)
        self.assertEqual((fila['origen'], fila['archivos'], self.caja()), (PAGAR, 1, [(6, 900)]))
        self.assertContains(self.client.get(self.ruta(f)), 'factura.pdf')
        self.pagar(f)
        self.assertEqual((self.lista(), self.caja(), m.Marca.objects.count()), ([], [(0, 900)], 2))
        self.deshacer()
        self.assertEqual((len(self.lista()), m.Marca.objects.filter(deshecha_en=None).count()), (1, 0))
        # En Tango se pagó y salió de la lista: el comprobante no vuelve como pendiente.
        m.Carga.objects.filter(pk=f.pk).update(baja_en='2026-12-22T12:00Z')
        self.assertEqual((self.lista(), self.caja()), ([], []))
        self.assertContains(self.client.get(self.ruta(c)), 'Ya no está pendiente en Tango')

    def test_corregir_y_quitar(self):
        self.cargar()
        c = m.Comprobante.objects.get()
        datos = dict(quien='Otro nombre', concepto='', importe='120,50', moneda='ARS', fecha='2026-12-20', vence='2026-12-30')
        self.assertContains(self.client.get(f'/c/a/pagos/corregir/{c.pk}/'), 'value="100,00"')
        self.assertEqual(self.client.post(f'/c/a/pagos/corregir/{c.pk}/', datos).status_code, 302)
        self.assertEqual(self.lista(), [('Otro nombre', Decimal('120.50'), '2026-12-30')])
        self.pagar(c, '120,50', queda='120.50')
        self.assertEqual(self.client.get(f'/c/a/pagos/corregir/{c.pk}/').status_code, 404)
        self.hacer(c, 'quitar', bien=False)
        self.deshacer()
        self.hacer(c, 'quitar')
        self.assertEqual((self.lista(), self.client.get(self.ruta(c)).status_code, m.Comprobante.objects.count()), ([], 404, 1))

    def test_quitar_y_volver_a_cargar_el_mismo_archivo(self):
        for _ in range(2):
            self.cargar(archivo=self.archivo())  # La segunda vez no avisa que ya está.
            self.hacer(m.Comprobante.objects.get(borrado_en=None), 'quitar')
        self.assertFalse(m.Adjunto.objects.filter(borrado_en=None).exists())

    def test_adjuntar_y_quitar_el_archivo(self):
        f = self.deuda(HOY)
        self.hacer(f, 'adjuntar', archivo=self.archivo(PNG, 'foto.png'))
        self.assertIn('ya está adjunto', self.hacer(f, 'adjuntar', bien=False, archivo=self.archivo(PNG, 'otra.png')).context['error'])
        a = m.Adjunto.objects.get()
        self.hacer(f, 'soltar', archivo=a.pk)
        self.assertEqual(self.client.get(f'/c/a/pagos/archivo/{a.pk}/').status_code, 404)

    def test_un_gasto_fijo_ya_cargado_no_se_resta_dos_veces(self):
        self.carga('Gastos_fijos', concepto='Alquiler', proveedor='Inmobiliaria inventada', categoria='', moneda='ARS', importe_mensual='100', desde='2026-01-01', hasta=None)
        self.assertEqual(self.caja(), [(19, 900)])
        self.cargar(quien='Inmobiliaria inventada', fecha='2026-12-15', vence='2027-01-10')
        self.assertEqual(self.caja(), [(19, 900)])
        self.pagar(m.Comprobante.objects.get())
        self.assertEqual(self.caja(), [(0, 900)])

    def test_marcado_antes_de_que_llegue_por_tango(self):
        self.cargar()
        c = m.Comprobante.objects.get()
        self.pagar(c, '40')
        f = self.tango(1, 6, proveedor='COMERCIO INVENTADO')
        fila, = por_pagar(self.a, HOY)
        self.assertEqual((fila['origen'], fila['importe'], self.caja()), (PAGAR, 60, [(0, 960), (6, 900)]))
        self.pagar(f, '60', queda='60')
        self.assertEqual((self.lista(), self.caja()), ([], [(0, 900)]))
        self.assertEqual(self.client.get(self.ruta(f)).status_code, 200)
        self.assertIn('Deshacé primero', self.deshacer(False, m.Marca.objects.earliest('pk')).context['error'])

    def test_la_deuda_de_la_planilla_marcada_antes_de_tango(self):
        self.pagar(self.deuda(HOY + timedelta(days=5)), '40')
        self.tango(1, 6)
        self.assertEqual(([q for _, q, _ in self.lista()], self.caja()[-1][1]), ([60], 900))

    def test_una_factura_vieja_no_cierra_un_comprobante_nuevo(self):
        self.tango(1, 5, proveedor='COMERCIO INVENTADO', llega=-48)
        m.Carga.objects.update(baja_en='2026-12-21T12:00Z')
        self.cargar()
        self.assertEqual(len(self.lista()), 1)
        # Una sola baja con total y pendiente distintos tampoco cierra dos.
        self.cargar(importe='60', concepto='cajas')
        self.tango(2, 5, '60', total='100', proveedor='COMERCIO INVENTADO')
        m.Carga.objects.filter(baja_en=None).update(baja_en='2026-12-22T14:00Z')
        self.assertEqual(len(self.lista()), 1)

    def test_es_otro_se_respeta(self):
        f = self.tango(1, 5, proveedor='COMERCIO INVENTADO', llega=-1)
        self.assertContains(self.cargar(200), 'Parece que ya está')
        self.cargar(igual='si')
        self.assertEqual((len(self.lista()), self.caja()), (2, [(5, 800)]))
        self.pagar(f)
        self.assertEqual(([q for _, q, _ in self.lista()], self.caja()), ([100], [(0, 900), (5, 800)]))
        # Cuando la segunda llega a Tango, esa sí es el comprobante.
        self.tango(2, 5, proveedor='COMERCIO INVENTADO')
        self.assertEqual((len(self.lista()), self.caja()[-1][1]), (1, 800))

    def test_varios_iguales_en_la_misma_semana(self):
        # Cada uno con el suyo, aunque el primero en llegar sirva para los dos.
        self.cargar(vence='2026-12-24')
        self.cargar(vence='2026-12-27', concepto='cajas', igual='si')
        self.tango(1, 4, proveedor='COMERCIO INVENTADO', llega=1)
        self.tango(2, -1, proveedor='COMERCIO INVENTADO', llega=2)
        self.assertEqual((len(self.lista()), self.caja()[-1][1]), (2, 800))
        # Marcar uno no paga el otro, y al llegar uno más no se cambian de pareja.
        self.pagar(m.Comprobante.objects.latest('pk'))
        self.assertEqual((len(self.lista()), self.caja()[-1][1]), (1, 800))
        self.tango(3, 5, proveedor='COMERCIO INVENTADO', llega=3)
        self.assertEqual((len(self.lista()), self.caja()[-1][1]), (2, 700))

    def test_un_cheque_anulado_devuelve_el_comprobante(self):
        self.cargar()
        f = self.tango(1, 5, solapa=PROPIOS, proveedor='COMERCIO INVENTADO')
        self.assertEqual((len(self.lista()), self.caja()), (1, [(5, 900)]))
        for estado, quedan in (('Debitado', 0), ('Anulado', 1), ('Rechazado', 1)):
            m.Carga.objects.filter(pk=f.pk).update(datos=dict(f.datos, estado=estado))
            self.assertEqual(len(self.lista()), quedan, estado)

    def test_un_renglon_de_tango_no_es_de_dos(self):
        self.deuda(HOY + timedelta(days=5), acreedor='Comercio inventado', concepto='otra cosa')
        self.cargar(igual='si')
        self.tango(1, 5, proveedor='COMERCIO INVENTADO')
        antes = len(self.lista())
        self.pagar(m.Comprobante.objects.get())
        self.assertEqual((antes, len(self.lista())), (2, 1))

    def test_una_factura_para_revisar_no_se_lleva_al_comprobante(self):
        self.cargar(vence='2026-08-20', fecha='2026-08-10')
        self.tango(1, (date(2026, 8, 20) - HOY).days, proveedor='COMERCIO INVENTADO')
        with patch('datos.cuentas.VIEJA', 30):
            self.assertEqual(self.caja()[-1][1], 900)

    def test_ya_marcado_como_pagado_avisa_al_cargar_el_comprobante(self):
        f = self.tango(1, 5, proveedor='COMERCIO INVENTADO', llega=-1)
        self.pagar(f)
        r = self.cargar(200, archivo=self.archivo())
        self.assertContains(r, 'Ya está marcado como pagado')
        self.client.post('/c/a/pagos/cargar/', dict(es=f'{PAGAR}/{f.clave}', borrador=r.context['borrador'].pk))
        self.assertEqual((m.Adjunto.objects.get().clave, m.Comprobante.objects.count()), (f.clave, 0))

    def test_estimar_mira_solo_lo_que_el_banco_muestra(self):
        f = self.tango()
        self.pagar(f, '40')
        self.pagar(f, '20', dia=HOY - timedelta(days=1), queda='60')
        self.assertEqual([Marcas(self.a, HOY, e).queda(PAGAR, f.clave, Decimal(100)) for e in (False, True)], [40, 80])
        self.assertEqual(Marcas(self.a, HOY, True).queda(PAGAR, f.clave, Decimal(60)), 60)

    def test_otra_cuenta_al_dia_no_da_por_debitado_el_pago(self):
        self.saldo(self.cuenta('Mercado Pago'), HOY, 500)
        self.pagar(self.deuda(HOY), dia=HOY - timedelta(days=1))
        en_eventos = lambda: [e['importe'] for e in reunir(self.a, HOY)['eventos'] if e['tipo'] == 'pagados']
        self.assertEqual(en_eventos(), [])
        m.SaldoDiario.objects.filter(cuenta=self.galicia).update(fecha=HOY - timedelta(days=5))
        self.assertEqual(en_eventos(), [-100])
        # Con otra cuenta del mismo banco cambia el nombre, no de qué cuenta salió.
        self.saldo(self.cuenta('Galicia', identificador='galicia-2'), HOY, 1)
        self.assertEqual(en_eventos(), [-100])
        m.SaldoDiario.objects.filter(cuenta=self.galicia).delete()
        self.assertEqual(en_eventos(), [-100])

    def test_el_mismo_formulario_dos_veces_carga_uno(self):
        envio = self.client.get('/c/a/pagos/cargar/').context['puesto']['envio']
        for _ in range(2):
            self.cargar(envio=envio, igual='si', pagado='1', dia=str(HOY), cuenta=GALICIA)
        self.assertEqual((m.Comprobante.objects.count(), m.Marca.objects.count()), (1, 1))

    # --- Quién puede

    def test_permisos(self):
        f, ajena = self.deuda(HOY), self.deuda(HOY, cliente=self.b)
        self.cargar(archivo=self.archivo())
        archivo, comprobante = m.Adjunto.objects.get(), m.Comprobante.objects.get()
        crear = get_user_model().objects.create_user
        dueno, dueno_b, operativo, lector = (crear(username=n) for n in ('dueno', 'dueno_b', 'operativo', 'lector'))
        m.Membresia.objects.create(cliente=self.a, usuario=dueno, rol='dueno')
        m.Membresia.objects.create(cliente=self.b, usuario=dueno_b, rol='dueno')
        m.Membresia.objects.create(cliente=self.a, usuario=operativo, rol='operativo')
        lector.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        datos = dict(accion='pagar', queda='100', importe='100', dia=str(HOY), cuenta=GALICIA)
        for quien in (dueno_b, operativo):
            self.client.force_login(quien)
            for ruta in ('/c/a/pagos/', self.ruta(f), '/c/a/pagos/cargar/', f'/c/a/pagos/archivo/{archivo.pk}/', f'/c/b/pagos/archivo/{archivo.pk}/', f'/c/b/pagos/{f.solapa}/{f.clave}/', f'/c/b/pagos/{COMPROBANTE}/{comprobante.pk}/', f'/c/b/pagos/corregir/{comprobante.pk}/'):
                self.assertEqual(self.client.get(ruta).status_code, 404, (quien.username, ruta))
            self.assertEqual(self.client.post(self.ruta(f), datos).status_code, 404)
        self.client.force_login(lector)
        self.assertNotContains(self.client.get('/c/a/pagos/'), 'Marcar pagado')
        self.assertNotContains(self.client.get(self.ruta(f)), 'Guardar pago')
        self.assertEqual([self.client.get('/c/a/pagos/cargar/').status_code, self.client.post(self.ruta(f), datos).status_code], [403, 403])
        self.assertEqual(m.Marca.objects.count(), 0)
        self.client.force_login(dueno)
        self.assertEqual(self.client.post(self.ruta(f), datos).status_code, 302)
        self.assertEqual(self.client.post(self.ruta(ajena), datos).status_code, 404)
        marca = m.Marca.objects.get()
        self.assertEqual((marca.creado_por, marca.cliente), (dueno, self.a))
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='guardado', modelo='marca', usuario=dueno).exists())
        # La marca de un cliente no se deshace desde otro.
        self.client.force_login(self.usuario)
        self.assertEqual(self.client.post(self.ruta(ajena, 'b'), dict(accion='deshacer', marca=marca.pk)).status_code, 400)

    def test_el_borrador_es_de_quien_lo_subio(self):
        r = self.cargar(400, importe='', archivo=self.archivo())
        otro = get_user_model().objects.create_user(username='otro')
        m.Membresia.objects.create(cliente=self.a, usuario=otro, rol='dueno')
        self.assertEqual(self.client.get(f"/c/a/pagos/archivo/{r.context['borrador'].pk}/").status_code, 200)
        self.client.force_login(otro)
        self.assertEqual(self.client.get(f"/c/a/pagos/archivo/{r.context['borrador'].pk}/").status_code, 404)
        self.cargar(borrador=r.context['borrador'].pk)
        self.assertEqual(m.Adjunto.objects.get().clave, '')

    def test_pagos_y_cobros_descuenta_y_lo_dice(self):
        f = self.tango(1, 5, '300')
        m.Corrida.objects.create(cliente=self.a, fuente=f'{PAGAR} A', inicio='2026-12-22T10:00Z', fin='2026-12-22T10:00Z', estado='ok', parametros=dict(foto='2026-12-22'))
        self.pagar(f, '300', queda='300')
        r = self.client.get('/c/a/cuentas/')
        self.assertEqual(r.context['pagar']['exacto'], '$ 0,00')
        self.assertContains(r, 'que ya marcaste como <a class="lk" href="/c/a/pagos/?ver=pagado">pagado</a>')
        self.assertContains(self.client.get('/c/a/pagos/?ver=pagado'), 'Falta cargarlo en Tango')
