"""Cargar una proforma de compra. Todo inventado y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from openpyxl import Workbook

from datos import models as m
from datos.conectores import proforma as lector
from datos.gestion import por_pagar
from datos.pruebas import test_stock
from datos.pruebas.test_inicio import HOY
from datos.stock import calcular

CABEZA = [['FABRICA INVENTADA LTD'], ['PROFORMA INVOICE'], [None, 'PI Date: 18th,Dec,2026'], ['Lead time: 30 working days']]
TITULOS = ['Factory Model No.', 'Color', 'QTY (pcs)', 'FOB US$', 'Amount']
PRODUCTOS = [['P-1', 'red', 100, 2.5, 250], [None, 'blue', 40, 2.5, 100], ['ZZ9', '', 10, 65, 650]]
PIE = [['In total', None, 150, None, 1000], ['30% deposit', None, None, None, 300], ['70% balance', None, None, None, 700], ['Bank information'], ['Date: 1st,Jan,2020']]


def excel(filas):
    libro, archivo = Workbook(), BytesIO()
    for f in filas:
        libro.active.append(f)
    libro.save(archivo)
    return archivo.getvalue()


class LectorPrueba(SimpleTestCase):
    def test_entera(self):
        r = lector.leer([*CABEZA, TITULOS, *PRODUCTOS, *PIE])
        self.assertEqual({k: v for k, v in r.items() if k != 'productos'}, dict(proveedor='FABRICA INVENTADA LTD', fecha='2026-12-18', demora=30, habiles=True, anticipo='300.00', saldo='700.00'))
        self.assertEqual([tuple(p.values()) for p in r['productos']], [('P-1', 'red', '100', '2.5'), ('P-1', 'blue', '40', '2.5'), ('ZZ9', '', '10', '65')])

    def test_columnas_en_otro_orden(self):
        orden = lambda f: [f[3], f[0], f[4], f[2]]
        r = lector.leer([*CABEZA, orden(TITULOS), *map(orden, PRODUCTOS)])
        self.assertEqual([p['unidades'] for p in r['productos']], ['100', '40', '10'])

    def test_lo_que_no_cierra_no_se_devuelve(self):
        self.assertEqual(lector.leer([*CABEZA, TITULOS, ['P-1', 'red', 100, 2.5, 999]]), {})
        self.assertEqual(lector.leer([*CABEZA, TITULOS, *PRODUCTOS[:2], *PIE]), {})
        self.assertEqual(lector.leer([['una lista cualquiera'], [1, 2, 3]]), {})

    def test_dos_bloques_con_subtotal(self):
        uno, dos = ['A', '', 100, 4, 400], ['B', '', 100, 6, 600]
        r = lector.leer([TITULOS, uno, ['Sub total', None, 100, None, 400], dos, ['Total', None, 200, None, 1000]])
        self.assertEqual([p['modelo'] for p in r['productos']], ['A', 'B'])
        self.assertEqual(lector.leer([TITULOS, uno, ['Total', None, 100, None, 400], dos]), {})
        self.assertEqual(lector.leer([TITULOS, uno, ['Subtotal', None, 100, None, 400], dos, ['Total', None, None, None, 600]]), {})
        self.assertEqual(len(lector.leer([TITULOS, uno, ['Subtotal', None, 100, None, 400], dos, ['Sub-total', None, None, None, 600]])['productos']), 2)

    def test_numeros_que_pueden_ser_dos(self):
        self.assertEqual(lector.leer([TITULOS, ['A', '', '1.000', '10', '10.000'], ['B', '', '2.000', '10', '20.000'], ['Total', None, None, None, '30.000']]), {})
        self.assertEqual(lector.leer([TITULOS, ['A', '', 5, 10, 50], ['B', '', '2.000', 10, '20.000']]), {})
        self.assertEqual(lector.leer([TITULOS, ['A', '', 100, '2,500', '250,000']]), {})
        self.assertEqual(lector.leer([TITULOS, ['A', '', '1,000', '2.50', '2,500.00']])['productos'][0]['unidades'], '1000')

    def test_una_fecha_que_puede_ser_dos(self):
        self.assertIsNone(lector.dia('05/06/2026'))
        self.assertEqual(str(lector.dia('Dec 18, 2026')), '2026-12-18')


class ComprasPrueba(test_stock.StockPrueba):
    # Las pruebas de stock ya corren en su archivo.
    locals().update({n: None for n in dir(test_stock.StockPrueba) if n.startswith('test_')})

    def setUp(self):
        super().setUp()
        self.permiso = Permission.objects.get(codename='administrar_todos_los_clientes')
        self.usuario.user_permissions.add(self.permiso)

    def cargar(self, estado=302, **otros):
        base = dict(envio=str(uuid4()), proveedor='Fabrica inventada', nombre='Compra uno', fecha='2026-12-18', llega='2027-02-20', sku=['P-1', ''], unidades=['100', ''], fob=['2,50', ''],
                    anticipo='75', dia_anticipo='2026-12-23', saldo='175', dia_saldo='2027-01-15')
        r = self.client.post('/c/a/compras/cargar/', dict(base, **otros))
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    def hacer(self, accion, estado=302, **datos):
        r = self.client.post(f'/c/a/compras/{m.Compra.objects.latest("pk").pk}/', dict(accion=accion, **datos))
        self.assertEqual(r.status_code, estado)
        return r

    def pagos(self):
        return [(f['quien'], f['importe'], f['moneda'], str(f['cuando'])) for f in por_pagar(self.a, HOY)]

    def test_la_proforma_completa_el_formulario(self):
        self.producto()
        contenido = excel([*CABEZA, TITULOS, *PRODUCTOS, *PIE])
        archivo = lambda: SimpleUploadedFile('proforma.xlsx', contenido)
        r = self.client.post('/c/a/compras/cargar/', dict(leer='1', archivo=archivo()))
        self.assertFalse(m.Compra.objects.exists())
        c = r.context
        self.assertEqual([f['sku'] for f in c['filas']], ['P-1', 'P-1', 'ZZ9'])
        self.assertEqual((c['puesto']['proveedor'], c['puesto']['fecha'], c['puesto']['nombre']), ('FABRICA INVENTADA LTD', '2026-12-18', '2026-12 P-1'))
        self.assertEqual([(p['importe'], p['dia']) for p in c['pagos']], [('300,00', '2026-12-21'), ('700,00', '2027-01-27')])
        filas = {k: [f[k] for f in c['filas']] for k in ('sku', 'unidades', 'fob')}
        datos = dict({k: v for k, v in c['puesto'].items() if k != 'leer'}, **filas, borrador=c['borrador'].pk)
        self.cargar(**datos)
        self.assertEqual(self.pagos(), [('FABRICA INVENTADA LTD', 300, 'USD', '2026-12-21'), ('FABRICA INVENTADA LTD', 700, 'USD', '2027-01-27')])
        self.assertContains(self.client.get(f'/c/a/compras/{m.Compra.objects.get().pk}/'), 'proforma.xlsx')
        # El mismo archivo otra vez, aunque se cambie el proveedor.
        r = self.client.post('/c/a/compras/cargar/', dict(leer='1', archivo=archivo()))
        r = self.cargar(200, borrador=r.context['borrador'].pk)
        self.assertContains(r, 'Parece que ya está cargada')

    def test_se_suma_al_stock_y_a_la_caja(self):
        self.producto()
        self.conteo(5)
        self.cargar()
        self.assertEqual((self.uno()['camino'], self.uno()['hay']), (100, 5))
        self.assertEqual([p[1:] for p in self.pagos()], [(75, 'USD', '2026-12-23'), (175, 'USD', '2027-01-15')])
        self.hacer('llego', dia=str(HOY))
        self.assertEqual((self.uno()['camino'], self.uno()['hay']), (0, 105))
        self.hacer('no_llego')
        self.hacer('pasar', dia='2027-03-01')
        self.assertEqual(str(self.uno()['viene'][0]['fecha']), '2027-03-01')
        self.hacer('llego', 400, dia=str(HOY + timedelta(days=1)))

    def test_dos_toques_y_repetidas(self):
        envio = str(uuid4())
        self.cargar(envio=envio)
        self.cargar(envio=envio)
        self.assertEqual((m.Compra.objects.count(), len(self.pagos())), (1, 2))
        self.cargar(400, igual='si')  # El nombre no se repite nunca.
        self.assertContains(self.cargar(200, nombre='Otra'), 'Es otra, cargar igual')
        self.cargar(nombre='Otra', igual='si')
        self.assertEqual(len(self.pagos()), 4)

    def test_lo_que_no_cierra(self):
        for mal in (dict(saldo='100'), dict(proveedor=''), dict(unidades=['1,5', '']), dict(sku=['', '']), dict(llega='2026-12-01'), dict(fob=['x', '']), dict(dia_saldo='')):
            with self.subTest(mal):
                self.cargar(400, **mal)
        self.assertFalse(m.Compra.objects.exists() or m.Comprobante.objects.exists())

    def test_el_anticipo_ya_pagado_no_se_vuelve_a_restar(self):
        self.cargar(anticipo_pagado='1')
        self.assertEqual([p[1] for p in self.pagos()], [175])

    def test_quitar(self):
        self.cargar()
        pago = m.Comprobante.objects.order_by('pk').first()
        self.client.post(f'/c/a/pagos/Comprobante/{pago.pk}/', dict(accion='pagar', importe='75', dia=str(HOY), cuenta='otra', queda='75', pesos='100000'))
        self.assertEqual(len(self.pagos()), 1)
        self.assertContains(self.hacer('quitar', 400), 'Deshacelo primero', status_code=400)
        m.Marca.objects.all().delete()
        self.hacer('quitar')
        self.assertEqual((self.pagos(), self.client.get('/c/a/compras/').context['vienen']), ([], []))

    def test_si_llega_en_la_planilla_manda_la_planilla(self):
        self.producto()
        self.conteo(5)
        self.cargar()
        self.contenedor(90, llega=40, nombre='COMPRA UNO')
        self.assertEqual((self.uno()['camino'], len(self.pagos())), (90, 2))  # Los pagos todavía no están allá.
        self.carga('Contenedor_pagos', contenedor='Compra Uno', fecha='2027-01-10', concepto='saldo', moneda='USD', importe='175', estado='previsto')
        self.assertEqual([p[1] for p in self.pagos()], [75, 175])  # Allá está el saldo solo: el anticipo se sigue contando.
        self.carga('Contenedor_pagos', contenedor='Compra uno', fecha='2026-12-23', concepto='anticipo', moneda='USD', importe='75', estado='previsto')
        self.assertEqual([p[1] for p in self.pagos()], [75, 175])
        # Ahí también se dice si llegó.
        self.assertContains(self.hacer('llego', 400, dia=str(HOY)), 'se cambia ahí', status_code=400)
        self.assertContains(self.client.get('/c/a/compras/'), 'En camino, según la planilla')

    def test_dos_compras_con_el_mismo_nombre_no_usan_el_mismo_pago(self):
        self.cargar()
        primera = m.Compra.objects.get()
        self.cargar(nombre='Otra inventada', igual='si')
        m.Compra.objects.exclude(pk=primera.pk).update(nombre=primera.nombre)
        self.carga('Contenedor_pagos', contenedor=primera.nombre, fecha='2027-01-10', concepto='saldo', moneda='USD', importe='175', estado='previsto')
        self.assertEqual(sorted(p[1] for p in self.pagos()), [75, 75, 175, 175])

    def test_anticipo_y_saldo_iguales(self):
        self.cargar(anticipo='125', saldo='125')
        self.carga('Contenedor_pagos', contenedor='Compra uno', fecha='2027-01-10', concepto='Saldo', moneda='USD', importe='125', estado='previsto')
        self.assertEqual([p[1:] for p in self.pagos()], [(125, 'USD', '2026-12-23'), (125, 'USD', '2027-01-10')])
        # Y si allá está solo el anticipo, el saldo no se va.
        m.Compra.objects.all().delete()
        m.Comprobante.objects.all().delete()
        m.Carga.objects.all().delete()
        self.cargar(anticipo='125', saldo='125', anticipo_pagado='1')
        self.carga('Contenedor_pagos', contenedor='Compra uno', fecha='2026-12-20', concepto='ANTICIPO 50%', moneda='USD', importe='125', estado='pagado')
        self.assertEqual([p[1] for p in self.pagos()], [125])

    def test_otro_archivo_empieza_de_cero(self):
        leer = lambda titulo, contenido, **otros: self.client.post('/c/a/compras/cargar/', dict(leer='1', archivo=SimpleUploadedFile(titulo, contenido), **otros)).context
        c = leer('una.xlsx', excel([*CABEZA, TITULOS, *PRODUCTOS, *PIE]))
        escrito = dict({k: v for k, v in c['puesto'].items() if k != 'leer'}, sku=['ZZ9'], unidades=['10'], fob=['65'], borrador=c['borrador'].pk, anticipo_pagado='1')
        c = leer('otra.xlsx', excel([*CABEZA, TITULOS, PRODUCTOS[2]]), **escrito)
        self.assertEqual(([bool(p['pagado']) for p in c['pagos']], len(c['filas'])), ([False, False], 1))
        c = leer('otra.pdf', b'%PDF-1.4 inventado', **dict(escrito, borrador=c['borrador'].pk))
        self.assertEqual((c['puesto'].get('proveedor'), [p['importe'] for p in c['pagos']]), (None, ['', '']))
        # Lo escrito a mano antes de adjuntar no se pierde.
        c = leer('foto.pdf', b'%PDF-1.4 inventado', proveedor='Escrito a mano', sku=['A'], unidades=['1'], fob=['1'])
        self.assertEqual((c['puesto']['proveedor'], len(c['filas'])), ('Escrito a mano', 1))

    def test_no_se_pierden_productos_de_mas(self):
        self.cargar(400, sku=['A'] * 201, unidades=['1'] * 201, fob=['1'] * 201)

    def test_otro_cliente_y_sin_permiso(self):
        self.cargar()
        pk = m.Compra.objects.get().pk
        self.assertEqual(self.client.get(f'/c/b/compras/{pk}/').status_code, 404)
        self.assertEqual(calcular(self.b, HOY, 100, None)[0], [])
        self.usuario.user_permissions.remove(self.permiso)
        self.cargar(403)
        self.hacer('quitar', 403)
        # Quien solo mira el stock no ve lo que se pagó.
        r = self.client.get(f'/c/a/compras/{pk}/')
        self.assertNotContains(r, '2,50')
        self.assertNotContains(r, 'Falta pagar')
        self.assertNotContains(r, 'Quitar')
