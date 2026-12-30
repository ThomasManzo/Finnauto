"""El motor que contesta preguntas, con datos inventados. «Hoy» es el martes 22 de diciembre de 2026."""
from datetime import date
from decimal import Decimal as D
from io import StringIO
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from datos import models as m
from datos.acceso import para_usuario
from datos.cuentas import COBRAR, TERCEROS
from datos.pruebas import test_inicio, test_ventas_tango
from datos.respuestas import MEDIDAS, herramienta, responder
from datos.ventas import LISTA

HOY, Inicio, Tango = test_inicio.HOY, test_inicio.InicioPrueba, test_ventas_tango.VentasTangoPrueba
NOV = dict(desde='2026-11', hasta='2026-11')


class RespuestasPrueba(TestCase):
    setUp = Tango.setUp
    foto, importar, fila, comprobante, ejemplo = Tango.foto, Tango.importar, Tango.fila, Tango.comprobante, Tango.ejemplo
    carga, venta, cuenta, saldo = Inicio.carga, Inicio.venta, Inicio.cuenta, Inicio.saldo

    def preguntar(self, _estado='ok', _usuario=None, _codigo='a', **pedido):
        r = responder(para_usuario(_usuario or self.usuario), _codigo, pedido)
        self.assertEqual(r['estado'], _estado, r['frase'])
        # Un espacio común y uno que no corta se leen igual.
        r['frase'], r['avisos'] = r['frase'].replace('\xa0', ' '), [a.replace('\xa0', ' ') for a in r['avisos']]
        return r

    def persona(self, rol, nombre='persona', cliente=None):
        p = get_user_model().objects.create_user(username=nombre)
        m.Membresia.objects.create(cliente=cliente or self.a, usuario=p, rol=rol)
        return p

    def online(self):
        """Octubre: 300. Noviembre: 1.000 en dos ventas con producto y 50 de mostrador sin detalle."""
        for dia, bruto, unidades, canal in ((date(2026, 10, 5), 300, 1, 'mercadolibre'), (date(2026, 11, 5), 800, 2, 'mercadolibre'), (date(2026, 11, 6), 200, 1, 'mercadolibre'), (date(2026, 11, 7), 50, None, 'mostrador')):
            v = self.venta(dia, bruto, canal=canal)
            if unidades:
                m.VentaItem.objects.create(cliente=self.a, venta=v, posicion=0, sku='AB-1' if bruto != 200 else 'CD-2', titulo='Mesa ratona' if bruto != 200 else 'Mesa alta', unidades=unidades, precio_unitario=D(bruto) / unidades, moneda='ARS')

    def test_vendido_con_lo_que_acompana(self):
        self.online()
        self.assertEqual(self.preguntar(medida='vendido', **NOV)['frase'], 'Noviembre de 2026: $ 1.050,00 vendidos, en 3 ventas.')
        r = self.preguntar(medida='vendido', por='producto', cuantos=1, **NOV)
        self.assertEqual([(x['nombre'], x['valor'].replace('\xa0', ' '), x['parte']) for x in r['renglones']], [('Mesa ratona', '$ 800,00', '76,2 %')])
        self.assertIn('y 1 más (son 2) por $ 200,00', r['frase'])
        self.assertIn('$ 50,00 están cargados sin decir el producto: no compiten en la lista.', r['avisos'])
        r = self.preguntar(medida='unidades', por='producto', **NOV)
        self.assertIn('Mesa ratona: 2, por $ 800,00', r['frase'])
        self.assertIn('$ 50,00 no dicen cuántas unidades fueron: no entran en esta cuenta.', r['avisos'])
        self.assertIn('$ 400,00 por unidad, en promedio, 2 unidades por $ 800,00', self.preguntar(medida='precio_promedio', filtros={'producto': 'ab1'}, **NOV)['frase'])

    def test_sin_datos_nunca_es_cero(self):
        self.assertIn('Todavía no hay ventas', self.preguntar('sin_dato', medida='vendido')['frase'])
        self.online()
        self.assertIn('empiezan el 05/10/2026', self.preguntar('sin_dato', medida='vendido', desde='2024-06', hasta='2024-06')['frase'])
        self.assertIn('no registran el vendedor', self.preguntar('sin_dato', medida='vendido', por='vendedor', **NOV)['frase'])
        self.assertIn('ninguna venta trae la provincia', self.preguntar('sin_dato', medida='vendido', por='provincia', **NOV)['frase'])
        self.assertIn('todavía no llegó', self.preguntar('sin_dato', medida='vendido', desde='2027-02', hasta='2027-02')['frase'])
        for medida in ('saldo', 'dolar', 'publicidad', 'por_cobrar', 'notas_debito'):
            self.preguntar('sin_dato', medida=medida)

    def test_lo_que_no_se_entiende_no_se_cambia(self):
        self.online()
        for malo in (dict(medida='borrar'), dict(medida='vendido', por='color'), dict(medida='vendido', desde='noviembre'), dict(medida='vendido', cuantos=0), dict(medida='vendido', cuantos=True),
                     dict(medida='vendido', orden=['mayor']), dict(medida='vendido', y='canal'), dict(medida='vendido', filtros={'mes': '2026-11'}), dict(medida='vendido', filtros='canal'), dict(medida='vendido', dia='2026-11-01'),
                     dict(medida='vendido', desde='2026-11', hasta='2026-10'), dict(medida='canceladas', por='canal'), dict(medida='saldo', dia='2026-02-31'), dict(medida='vendido', otro=1), dict(medida=['vendido'])):
            with self.subTest(malo):
                self.preguntar('no_se_puede', **malo)
        for pedido in (None, [], 'vendido'):
            self.assertEqual(responder(para_usuario(self.usuario), 'a', pedido)['estado'], 'no_se_puede')

    def test_si_hay_dos_pregunta(self):
        self.online()
        r = self.preguntar('aclarar', medida='vendido', filtros={'producto': 'mesa'}, **NOV)
        self.assertEqual(len(r['opciones']), 2)
        # Cada opción, tal como se mostró, tiene que servir para volver a preguntar.
        for opcion in r['opciones']:
            self.assertEqual(self.preguntar(medida='vendido', filtros={'producto': opcion}, **NOV)['estado'], 'ok')
        self.preguntar('sin_dato', medida='vendido', filtros={'producto': 'silla'}, **NOV)
        self.ejemplo()
        self.assertEqual(self.preguntar('aclarar', medida='vendido')['opciones'], ['online', 'tango'])

    def test_un_nombre_justo_no_se_cambia_por_uno_parecido(self):
        for dia, titulo, sku in ((date(2026, 10, 5), 'Mesa', 'M-1'), (date(2026, 11, 5), 'Mesa alta', 'M-2')):
            m.VentaItem.objects.create(cliente=self.a, venta=self.venta(dia, 100), posicion=0, sku=sku, titulo=titulo, unidades=1, precio_unitario=D(100), moneda='ARS')
        self.assertEqual(self.preguntar(medida='vendido', filtros={'producto': 'mesa'}, **NOV)['frase'], 'Noviembre de 2026, Mesa (M1): no aparece ninguna venta.')
        self.assertIn('Mesa alta (M2): $ 100,00', self.preguntar(medida='vendido', filtros={'producto': 'mesa al'}, **NOV)['frase'])
        # En «Cuentas»: a quien no debe nada no se le contesta con lo de otro.
        self.foto(COBRAR, [self.fila(COBRAR, 1, cliente='Sur Norte')])
        self.foto(TERCEROS, [self.fila(TERCEROS, 1, cliente='Sur')])
        self.assertIn('No aparece «sur» en', self.preguntar('sin_dato', medida='por_cobrar', filtros={'nombre': 'sur'})['frase'])
        self.assertIn('Sur Norte', self.preguntar(medida='por_cobrar', filtros={'nombre': 'sur nor'})['frase'])

    def test_no_compara_contra_un_mes_sin_cargar(self):
        for dia in (date(2026, 9, 1), date(2026, 11, 5)):
            self.venta(dia, 100)
        r = self.preguntar(medida='vendido', comparar='anterior', **NOV)
        self.assertEqual((r['frase'], r.get('antes')), ('Noviembre de 2026: $ 100,00 vendidos, en 1 venta.', None))
        self.assertIn('No se puede comparar: del 01/10/2026 al 31/10/2026 no hay ninguna venta cargada en octubre de 2026.', r['avisos'])
        self.venta(date(2026, 10, 9), 50, canal='mostrador')
        r = self.preguntar(medida='vendido', comparar='anterior', filtros={'canal': 'mercadolibre'}, **NOV)
        self.assertNotIn('habían sido', r['frase'])

    def test_comparar_con_un_mes_en_negativo(self):
        c = self.comprobante
        self.foto(LISTA, [c('2026-09-30', 1, 5), c('2026-10-05', 2, 900, articulo='ART2'), c('2026-10-06', 3, -100, 'NC', cantidad=-1), c('2026-11-05', 4, 200), c('2026-11-30', 5, 1, articulo='ART3')])
        r = self.preguntar(medida='vendido', por='producto', comparar='anterior', **NOV)
        self.assertIn('Artículo ART1 antes -$ 100,00; Artículo ART3 antes nada', r['frase'])

    def test_nota_de_credito_con_el_signo_al_reves(self):
        c = self.comprobante
        self.foto(LISTA, [c('2026-11-05', 1, 1000), c('2026-11-06', 2, 100, 'NC')])
        self.assertIn('1 nota de crédito está cargada con el signo al revés, por $ 100,00', self.preguntar('sin_dato', medida='notas_credito', **NOV)['frase'])
        self.foto(LISTA, [c('2026-11-05', 1, 1000), c('2026-11-06', 2, 100, 'NC'), c('2026-11-07', 3, -30, 'NC', cantidad=-1)])
        r = self.preguntar(medida='notas_credito', **NOV)
        self.assertEqual(r['frase'], 'Noviembre de 2026: $ 30,00 en 1 nota de crédito.')
        self.assertTrue(any('signo al revés' in a for a in r['avisos']))

    def test_dos_cuentas_del_mismo_banco_cada_una_con_su_fecha(self):
        self.saldo(self.cuenta(identificador='g1'), date(2026, 12, 1), 100)
        self.saldo(self.cuenta(identificador='g2'), HOY, 40)
        r = self.preguntar(medida='saldo')
        self.assertIn('$ 100,00, último dato del 01/12/2026', r['frase'])
        self.assertTrue(any('Galicia g1 (del 01/12/2026)' in a for a in r['avisos']), r['avisos'])

    def test_comparar_los_mismos_dias(self):
        self.online()
        # Octubre está empezado: contra un mes al que le faltan días no se compara.
        self.assertIn('No se puede comparar: los datos empiezan el 05/10/2026.', self.preguntar(medida='vendido', comparar='anterior', **NOV)['avisos'])
        self.venta(date(2026, 9, 30), 1)
        r = self.preguntar(medida='vendido', comparar='anterior', **NOV)
        self.assertIn('Del 01/10/2026 al 31/10/2026 habían sido $ 300,00: $ 750,00 más ahora, 250,0 % más', r['frase'])
        self.assertIn('Mostrador tiene ventas en un solo tramo: puede faltar cargar el otro.', r['avisos'])
        self.assertTrue(any('los datos empiezan' in a for a in self.preguntar(medida='vendido', comparar='anio_anterior', **NOV)['avisos']))
        self.venta(date(2026, 12, 3), 90)
        r = self.preguntar(medida='vendido', comparar='anterior', desde='2026-12', hasta='2026-12')
        self.assertIn('Del 01/11/2026 al 21/11/2026', r['frase'])     # El día de hoy no entra.
        self.assertIn('Diciembre de 2026 no terminó: va hasta el 22/12/2026.', r['avisos'])

    def test_un_cheque_rechazado_no_cuenta_como_venta_ni_como_nota_de_credito(self):
        from datos.adaptadores.tango_excel import COLUMNAS
        def rebotado(numero, total, tipo):
            fila = self.comprobante('2026-12-02', numero, total, tipo)
            fila[list(COLUMNAS[LISTA]).index('articulo')] = 'Cheque Rechazado'
            return fila
        self.foto(LISTA, [self.comprobante('2026-12-01', 1, 100), rebotado(2, 700, 'FAC'), rebotado(3, -50, 'NC1'), self.comprobante('2026-12-03', 4, -10, 'NC7')])
        mes = dict(desde='2026-12', hasta='2026-12')
        self.assertIn('Aparte hay cheques rechazados facturados por $ 650,00: no se cuentan como venta.', self.preguntar(medida='vendido', **mes)['avisos'])
        self.assertIn('$ 10,00 en 1 nota de crédito', self.preguntar(medida='notas_credito', **mes)['frase'])

    def test_facturado_dice_que_empresa_falta(self):
        self.ejemplo()
        self.foto(COBRAR, [self.fila(COBRAR, 1)], empresa='AA')
        r = self.preguntar(medida='vendido', por='vendedor', desde='2026-12', hasta='2026-12')
        self.assertIn('facturados sin IVA', r['frase'])
        self.assertIn('Aparte hay notas de débito por $ 7.000,00: no se cuentan como venta.', r['avisos'])
        self.assertIn('en 1 nota de crédito', self.preguntar(medida='notas_credito', desde='2026-12', hasta='2026-12')['frase'])
        self.assertIn('$ 7.000,00 en notas de débito', self.preguntar(medida='notas_debito', desde='2026-12', hasta='2026-12')['frase'])
        with patch('datos.ventas.fotos_de_ventas', return_value=({'A': HOY}, ['AA'])):
            self.assertIn('(solo A: faltan las ventas de AA)', self.preguntar(medida='vendido', desde='2026-12', hasta='2026-12')['frase'])
            self.preguntar('sin_dato', medida='vendido', filtros={'empresa': 'AA'})

    def test_si_no_cierra_no_contesta(self):
        self.online()
        with patch('datos.ventas.ventas_del_mes', return_value={'ARS': D('1')}):
            r = self.preguntar('no_se_puede', medida='vendido', **NOV)
        self.assertNotIn('1.050', r['frase'])

    def test_cheques_para_revisar_van_por_empresa(self):
        self.foto(TERCEROS, [self.fila(TERCEROS, 1), self.fila(TERCEROS, 2, dias=-3, importe=70)])
        self.foto(TERCEROS, [self.fila(TERCEROS, 1, dias=-5, importe=500)], empresa='AA')
        r = self.preguntar(medida='cheques_cartera', por='empresa')
        self.assertIn('$ 1.000,00 en cheques de terceros en cartera, en 1 cheque.', r['frase'])
        self.assertIn('A, 1 por $ 70,00; AA, 1 por $ 500,00', r['frase'])
        self.assertIn('Los cheques no son plata en el banco: no se suman a la caja.', r['avisos'])

    def test_saldo_a_una_fecha(self):
        galicia, mp = self.cuenta(), self.cuenta('Mercado Pago')
        self.saldo(galicia, date(2026, 11, 30), 100)
        self.saldo(mp, date(2026, 11, 28), 40)
        self.saldo(galicia, date(2026, 12, 20), 999)
        r = self.preguntar(medida='saldo', dia='2026-11-30')
        self.assertEqual(r['frase'], 'Al 30/11/2026: Galicia $ 100,00; Mercado Pago $ 40,00, último dato del 28/11/2026. Total: $ 140,00.')
        self.preguntar('sin_dato', medida='saldo', dia='2026-12-23')

    def test_las_cajas_en_efectivo_van_juntas(self):
        for cuenta, saldo in (('Caja 1', '100'), ('Caja 2', '-30')):
            self.carga('Cierres_caja', cuenta=cuenta, fecha='2026-12-22', saldo=saldo)
        self.assertEqual(self.preguntar(medida='saldo')['frase'], 'Al 22/12/2026: Cajas en efectivo $ 70,00.')

    def test_comparar_cantidades(self):
        self.online()
        self.venta(date(2026, 9, 30), 1)
        r = self.preguntar(medida='cantidad_ventas', por='canal', comparar='anterior', **NOV)
        self.assertIn('habían sido 1: 2 más ahora, 200,0 % más', r['frase'])
        self.assertIn('Mercado Libre 100,0 % más; Mostrador antes nada', r['frase'])

    def test_cada_uno_ve_lo_suyo(self):
        self.online()
        operativo, dueno = self.persona('operativo'), self.persona('dueno', 'duena')
        self.assertEqual(self.preguntar('sin_permiso', operativo, medida='vendido')['frase'], 'Tu usuario no puede ver las ventas.')
        for nombre, medida in MEDIDAS.items():
            estado = responder(para_usuario(operativo), 'a', dict(medida=nombre))['estado']
            self.assertEqual(estado == 'sin_permiso', medida.pantalla not in ('cuentas', 'cruce', 'stock'), nombre)
        self.preguntar(_usuario=dueno, medida='vendido')
        # Otro cliente y uno que no existe contestan igual: no se sabe cuál hay.
        self.assertEqual(self.preguntar('sin_permiso', dueno, 'b', medida='vendido')['frase'], self.preguntar('sin_permiso', dueno, 'nadie', medida='vendido')['frase'])
        self.assertEqual(herramienta(para_usuario(operativo), 'a')['input_schema']['properties']['medida']['enum'], [])

    def test_queda_anotado(self):
        self.online()
        self.preguntar(medida='vendido')
        self.preguntar('no_se_puede', medida='ganancia')
        self.assertEqual([(x.detalle['estado'], x.detalle['pedido']['medida']) for x in m.RegistroAcceso.objects.filter(accion='respuesta').order_by('pk')], [('ok', 'vendido'), ('no_se_puede', 'ganancia')])

    def test_la_guia_ofrece_solo_lo_que_hay(self):
        self.online()
        guia = herramienta(para_usuario(self.usuario), 'a')['input_schema']['properties']
        self.assertEqual(guia['medida']['enum'], ['vendido', 'unidades', 'cantidad_ventas', 'precio_promedio', 'canceladas'])
        self.assertNotIn('vendedor', guia['por']['enum'])
        json.dumps(guia)

    def test_el_comando(self):
        self.online()
        salida = StringIO()
        call_command('preguntar', json.dumps(dict(medida='vendido', **NOV)), cliente='a', usuario='lectura', stdout=salida)
        self.assertIn('[ok] Noviembre de 2026:', salida.getvalue())


del Inicio, Tango  # Si quedan a la vista, sus pruebas se repiten acá.
