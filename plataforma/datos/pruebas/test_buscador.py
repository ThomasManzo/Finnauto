"""El buscador de arriba. Datos inventados."""
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from datos import models as m
from datos.buscador import leer_importe
from .test_pantalla_interna import PantallaInternaPrueba


class BuscadorPrueba(PantallaInternaPrueba):
    def setUp(self):
        super().setUp()
        self.caja(1, 'Pago a Peña Hnos', '-1234.56')
        self.caja(2, 'Cobro de Ramírez', '1234.99')
        self.caja(3, 'Flete', '50')

    def caja(self, n, concepto, importe, cliente=None):
        return self.carga(cliente, solapa='Caja_movimientos', clave=f'mov-{n}', fecha='2026-11-12',
            datos=dict(fecha='2026-11-12', cuenta='Caja A', concepto=concepto, importe=importe, moneda='ARS'))

    def hay(self, texto, cliente='a'):
        r = self.client.get(f'/c/{cliente}/buscar/', {'texto': texto})
        self.assertEqual(r.status_code, 200)
        for g in r.context['grupos']:   # El enlace lleva a la tabla con la misma cantidad.
            tabla = self.client.get(f"/c/{cliente}/tablas/{g['tabla'].codigo}/", {'texto': texto})
            self.assertEqual(tabla.context['pagina'].paginator.count, g['cantidad'])
        return sorted(f['numero'] for g in r.context['grupos'] for f in g['filas'])

    def test_leer_importe(self):
        for texto, esperado in {'1.234,56': ('1234.56', False), '1234,5': ('1234.5', False), '$ 1.234': ('1234', True), '-$ 1.234,56': ('1234.56', False),
                                'US$ 70': ('70', True), '1234.56': ('1234.56', False), '1234': ('1234', True)}.items():
            self.assertEqual(leer_importe(texto), (Decimal(esperado[0]), esperado[1]), texto)
        for texto in ('1.23.4', 'A-123', '12,345', '1,2,3', '9' * 40, '', '$'):
            self.assertIsNone(leer_importe(texto), texto)

    def test_texto_sin_acentos_ni_orden(self):
        for texto in ('peña', 'PENA', 'hnos pena', '  Peña   hnos '):
            self.assertEqual(len(self.hay(texto)), 1, texto)
        self.assertEqual(len(self.hay('ramirez')), 1)
        self.assertEqual(self.hay('pena ramirez'), [])
        for raro in ('%_', '.*', '[a', '(((', '\\\\', "' OR 1=1"):
            self.assertEqual(self.hay(raro), [], raro)

    def test_importes(self):
        self.assertEqual(len(self.hay('1.234,56')), 1)   # Es una salida: está guardada en negativo.
        for texto in ('1234', '$ 1.234'):
            self.assertEqual(len(self.hay(texto)), 2, texto)
        self.assertEqual(self.hay('1.234,57'), [])
        self.assertEqual(len(self.hay('50')), 1)
        self.venta()
        self.assertEqual(len(self.hay('1.234,56')), 2)

    def test_numeros_enormes_y_que_no_son_plata(self):
        self.assertEqual(leer_importe('1.234.567.890.123.456,78'), (Decimal('1234567890123456.78'), False))
        self.caja(4, 'Enorme', '1' + '0' * 29)
        self.assertEqual(len(self.hay('50')), 1)
        self.carga(None, solapa='Mermas', clave='x', fecha='2026-11-12', datos=dict(fecha='2026-11-12', sku='P', unidades='77'))
        g, = self.client.get('/c/a/buscar/', {'texto': '77'}).context['grupos']
        self.assertEqual((g['que'], g['filas'][0]['numero'], g['filas'][0]['cual']), ('Número', '77', 'Unidades'))

    def test_lo_buscado_no_viaja_en_la_direccion(self):
        r = self.client.post('/c/a/busqueda/', {'texto': 'peña'})
        self.assertRegex(r['Location'], r'^/c/a/buscar/\?b=[0-9a-f]{8}$')
        pantalla = self.client.get(r['Location'])
        self.assertEqual(pantalla.context['grupos'][0]['cantidad'], 1)
        self.assertNotRegex(pantalla.content.decode(), r'href="[^"]*texto=')
        r = self.client.post('/c/a/busqueda/', {'texto': '1234,56', 'tabla': 'caja-movimientos', 'desde': '2026-11-01', 'hasta': ''})
        self.assertRegex(r['Location'], r'^/c/a/tablas/caja-movimientos/\?desde=2026-11-01&b=')
        t = self.client.get(r['Location'])
        self.assertEqual((t.context['pagina'].paginator.count, t.context['texto']), (1, '1234,56'))
        excel = self.client.get(r['Location'].replace('/?', '/excel/?'))
        self.assertEqual(sum(1 for f in load_workbook(BytesIO(excel.content)).active.iter_rows(values_only=True) if 'Pago a Peña Hnos' in f), 1)
        self.assertNotIn('Cobro de Ramírez', [c for f in load_workbook(BytesIO(excel.content)).active.iter_rows(values_only=True) for c in f])
        self.assertEqual(m.RegistroAcceso.objects.latest('pk').detalle['filtros'], ['texto', 'desde'])
        # Un cliente ajeno, una tabla inventada o sin entrar: nada.
        self.assertEqual(self.client.post('/c/a/busqueda/', {'texto': 'x', 'tabla': 'no-existe'}).status_code, 404)
        self.assertEqual(self.client.get('/c/a/busqueda/').status_code, 405)
        for n in range(12):
            self.client.post('/c/a/busqueda/', {'texto': f'busco {n}'})
        self.assertEqual(len(self.client.session['busquedas']), 10)
        self.client.logout()
        self.assertEqual(self.client.post('/c/a/busqueda/', {'texto': 'x'}).status_code, 302)

    def test_una_busqueda_vencida_no_muestra_todo(self):
        self.caja(91, 'uno', '5')
        for ruta in ('tablas/caja-movimientos/', 'buscar/'):
            r = self.client.get(f'/c/a/{ruta}?b=nada')
            self.assertContains(r, 'ya venció')
            self.assertNotContains(r, 'uno')
        r = self.client.get('/c/a/tablas/caja-movimientos/excel/?b=nada')
        self.assertNotIn('spreadsheet', r['Content-Type'])

    def test_largo_y_saldos(self):
        self.assertContains(self.client.get('/c/a/tablas/caja-movimientos/', {'texto': 'a' * 101}), 'Es demasiado largo')
        self.assertContains(self.client.get('/c/a/tablas/saldos/'), 'Buscar un importe')

    def test_errores_y_vacio(self):
        self.assertContains(self.client.get('/c/a/buscar/', {'texto': 'a'}), 'Escribí al menos 2')
        self.assertContains(self.client.get('/c/a/buscar/', {'texto': 'a' * 101}), 'Es demasiado largo')
        self.assertContains(self.client.get('/c/a/buscar/', {'texto': 'a\x00b'}), 'no se puede buscar')
        self.assertContains(self.client.get('/c/a/buscar/', {'texto': 'nada-de-esto'}), 'No hay nada con')
        self.assertEqual(self.client.get('/c/a/buscar/').context['grupos'], [])
        self.assertContains(self.client.get('/c/a/buscar/', {'texto': '<b>hola'}), '&lt;b&gt;hola')

    def test_cinco_a_la_vista(self):
        for n in range(10, 17):
            self.caja(n, 'Repetido', '10')
        r = self.client.get('/c/a/buscar/', {'texto': 'repetido'})
        self.assertEqual((r.context['grupos'][0]['cantidad'], len(r.context['grupos'][0]['filas'])), (7, 5))
        self.assertContains(r, 'Ver los 7')
        self.assertEqual(r.context['grupos'][0]['filas'][0]['dia'], '12/11/2026')
        self.assertNotContains(r, 'class="buscar"')
        self.venta()
        self.assertEqual(self.client.get('/c/a/buscar/', {'texto': '1234'}).context['grupos'][0]['filas'][0]['dia'][:10], '12/11/2026')

    def test_otro_cliente_permisos_y_registro(self):
        self.caja(1, 'Solo del otro', '99', self.b)
        self.assertEqual(self.hay('solo del otro'), [])
        self.assertEqual(len(self.hay('solo del otro', 'b')), 1)
        self.client.get('/c/a/buscar/', {'texto': 'secreto buscado'})
        registro = m.RegistroAcceso.objects.latest('pk')
        self.assertEqual(registro.detalle['filtros'], ['texto'])
        self.assertNotIn('secreto', str(list(m.RegistroAcceso.objects.values())))
        self.usuario.user_permissions.clear()
        self.assertEqual(self.client.get('/c/a/buscar/', {'texto': 'flete'}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get('/c/a/buscar/', {'texto': 'flete'}).status_code, 302)


# Las pruebas de la clase de base ya corren en su archivo.
for nombre in [n for n in dir(PantallaInternaPrueba) if n.startswith('test_')]:
    setattr(BuscadorPrueba, nombre, None)
del PantallaInternaPrueba
