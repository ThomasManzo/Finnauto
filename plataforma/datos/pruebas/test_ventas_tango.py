"""«Ventas» para quien factura por Tango, con comprobantes inventados. «Hoy» es el martes 22 de diciembre de 2026."""
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import TestCase

from datos import models as m
from datos.adaptadores.tango_excel import COLUMNAS
from datos.pruebas import test_inicio, test_tango
from datos.ventas import LISTA, TANGO, cruzar, renglones_tango, sumar, total_de_la_base

# Sin importar la clase por su nombre: si no, sus pruebas se repetirían acá.
HOY, Inicio = test_inicio.HOY, test_inicio.InicioPrueba


class VentasTangoPrueba(TestCase):
    # Los ayudantes de Tango y de Inicio, sin repetir sus pruebas.
    foto, importar, fila = (getattr(test_tango.TangoPrueba, n) for n in ('foto', 'importar', 'fila'))
    carga, venta = Inicio.carga, Inicio.venta

    def setUp(self):
        Inicio.setUp(self)
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)

    def comprobante(self, dia, numero, total, tipo='FAC', bonificado=0, vendedor='01', articulo='ART1', cliente='C1', cantidad=1, provincia='Chaco'):
        return self.fila(LISTA, numero, fecha=datetime.fromisoformat(dia), tipo=tipo, comprobante=f'A{numero:08d}', codigo_cliente=cliente, cliente=f'Cliente  {cliente}',
            codigo_vendedor=vendedor, vendedor=vendedor and f'Vendedor {vendedor} ', codigo_articulo=articulo, articulo=f'Artículo {articulo}', provincia=provincia,
            cantidad=cantidad, total=total, bonificado=bonificado)

    def ejemplo(self, **datos):
        c = self.comprobante
        return self.foto(LISTA, [c('2026-11-05', 1, 1000, bonificado=100, cantidad=10), c('2026-11-05', 1, 500, articulo='ART2', cantidad=2),
            c('2026-12-10', 2, 300, vendedor='02', cliente='C2', provincia='Salta'), c('2026-12-11', 3, -200, 'NC7', bonificado=-20, vendedor='02', cliente='C2', provincia='Salta', cantidad=-1),
            c('2026-12-12', 4, 7000, 'ND5'), c('2026-12-13', 5, 40, vendedor=None)], **datos)

    def filas(self, desde=date(2026, 11, 1), hasta=HOY):
        return renglones_tango(self.a, desde, hasta)

    def pantalla(self, consulta=''):
        r = self.client.get(f'/c/a/ventas/{consulta}')
        self.assertEqual(r.status_code, 200)
        return r

    def test_que_suma_y_que_no(self):
        self.assertEqual(self.ejemplo().estado, 'ok')
        filas, nombres, aparte = self.filas()
        g = cruzar(filas, 'vendedor', 'mes')
        # Bonificación afuera, la nota de crédito resta a su vendedor y no cuenta como factura; la de débito no es una venta.
        self.assertEqual({k: (v['total']['plata'], v['total']['ventas']) for k, v in g.items()}, {'01': (1400, 1), '02': (120, 1), 'sin-dato': (40, 1)})
        self.assertEqual((nombres['vendedor']['01'], nombres['cliente']['C1'], dict(aparte)), ('Vendedor 01', 'Cliente C1', {'debito': 7000}))
        self.assertEqual(total_de_la_base(self.a, date(2026, 11, 1), HOY), 1560)
        for por in TANGO:
            for y in set(TANGO) - {por}:
                self.assertEqual(sum(s['plata'] for v in cruzar(filas, por, y).values() for s in v['cruce'].values()), 1560)

    def test_el_mismo_codigo_en_dos_empresas(self):
        c = self.comprobante
        self.foto(LISTA, [c('2026-12-10', 1, 100), c('2026-12-10', 2, 30, vendedor='02')])
        ajeno = c('2026-12-10', 1, 7)
        ajeno[list(COLUMNAS[LISTA]).index('vendedor')] = 'Otra Persona'
        self.foto(LISTA, [ajeno, c('2026-12-10', 2, 5, vendedor='02')], empresa='AA')
        r = self.pantalla()
        # El 01 es una persona en cada empresa; el 02 se llama igual en las dos: es el mismo.
        self.assertEqual([(f['nombre'], f['plata']) for f in r.context['tabla']], [('Vendedor 01', '$ 100,00'), ('Vendedor 02', '$ 35,00'), ('Otra Persona', '$ 7,00')])
        r = self.pantalla('?empresa=AA&por=vendedor')
        self.assertEqual([f['nombre'] for f in r.context['tabla']], ['Otra Persona', 'Vendedor 02'])
        clave = dict((n, c) for c, n in r.context['filtros'][0][3])['Otra Persona']
        self.assertEqual(self.pantalla(f'?vendedor={clave}').context['total']['exacto'], '$ 7,00')

    def test_un_codigo_igual_a_la_marca_de_otro(self):
        c = self.comprobante
        self.foto(LISTA, [c('2026-12-10', 1, 100, articulo='X'), c('2026-12-10', 2, 30, articulo='X~A')])
        ajeno = c('2026-12-10', 1, 7, articulo='X')
        ajeno[list(COLUMNAS[LISTA]).index('articulo')] = 'Otra cosa'
        self.foto(LISTA, [ajeno], empresa='AA')
        r = self.pantalla('?por=producto')
        self.assertEqual({(f['nombre'], f['codigo'], f['plata']) for f in r.context['tabla']}, {('Artículo X', 'X, A', '$ 100,00'), ('Artículo X~A', 'X~A', '$ 30,00'), ('Otra cosa', 'X, AA', '$ 7,00')})

    def test_una_factura_que_vuelve_con_otra_fecha(self):
        c = self.comprobante
        self.foto(LISTA, [c('2026-11-30', 1, 100), c('2026-11-30', 1, 9, articulo='ART2'), c('2026-11-30', 7, 5), c('2026-12-03', 8, 1)], dias=-1)
        r = self.foto(LISTA, [c('2026-12-01', 1, 100), c('2026-12-02', 2, 50), c('2026-12-03', 8, 1)])
        self.assertEqual((r.estado, r.nuevas, r.actualizadas, r.bajas), ('ok', 1, 1, 1), r.mensaje)
        self.assertEqual(sumar(self.filas()[0])['plata'], 156)     # La otra de noviembre, que no vino, sigue.

    def test_ventas_online_de_otro_siglo_no_tapan_a_tango(self):
        self.ejemplo()
        self.venta(date(1999, 12, 1), 555)
        self.assertContains(self.pantalla(), 'Vendedor 02')

    def test_un_descuento_como_renglon(self):
        self.foto(LISTA, [self.comprobante('2026-12-01', 1, 100), self.comprobante('2026-12-01', 1, -10, articulo='DESC'), self.comprobante('2026-12-01', 2, -50, 'NC1'), self.comprobante('2026-12-01', 2, 5, 'NC1', articulo='DESC')])
        filas, _, aparte = self.filas()
        self.assertEqual((sumar(filas)['plata'], total_de_la_base(self.a, date(2026, 11, 1), HOY), dict(aparte)), (45, 45, {}))

    def test_cambiar_de_mes_no_saca_la_empresa(self):
        self.foto(LISTA, [self.comprobante('2026-11-10', 1, 11), self.comprobante('2026-12-10', 2, 222)])
        self.foto(LISTA, [self.comprobante('2026-11-10', 1, 33)], empresa='AA')
        r = self.pantalla('?empresa=AA&desde=2026-12')
        self.assertContains(r, 'No hubo ventas con esos filtros')
        self.assertNotContains(r, '$ 222,00')
        self.assertNotIn('Empresa', [t for t, _, _ in r.context['ver_por']])

    def test_una_factura_corregida_con_muchos_renglones_iguales(self):
        otra = self.comprobante('2026-12-20', 9, 1)
        self.foto(LISTA, [self.comprobante('2026-12-10', 1, 10) for _ in range(20)] + [otra], dias=-1)
        c = self.foto(LISTA, [self.comprobante('2026-12-10', 1, 10, vendedor='02') for _ in range(20)] + [otra])
        self.assertEqual((c.estado, c.nuevas, c.actualizadas, c.bajas), ('ok', 0, 20, 0), c.mensaje)
        # Uno menos y tres corregidos: una baja y tres cambios, no más.
        c = self.foto(LISTA, [self.comprobante('2026-12-10', 1, 10, vendedor='02') for _ in range(16)] + [self.comprobante('2026-12-10', 1, 12, vendedor='02') for _ in range(3)] + [otra], confirmar=[f'{LISTA} A'])
        self.assertEqual((c.estado, c.nuevas, c.actualizadas, c.bajas), ('ok', 0, 3, 1), c.mensaje)

    def test_antes_de_confirmar_dice_cuantas_se_van(self):
        self.foto(LISTA, [self.comprobante('2026-12-10', n, 10) for n in range(40)] + [self.comprobante('2026-12-20', 90 + n, 1) for n in range(3)], dias=-1)
        c = self.foto(LISTA, [self.comprobante('2026-12-10', 1, 10)])
        self.assertEqual((c.estado, m.Carga.objects.filter(solapa=LISTA).count()), ('fallo', 43))
        self.assertIn('39 filas, más 3 posteriores a lo último del archivo', c.mensaje)

    def test_una_empresa_llega_mas_lejos_que_otra(self):
        self.foto(LISTA, [self.comprobante('2026-12-20', 1, 20)])
        self.foto(LISTA, [self.comprobante('2026-12-10', 1, 10)], empresa='AA', dias=-5)
        r = self.pantalla()
        self.assertContains(r, 'A al 22 dic, AA al 17 dic')
        self.assertContains(r, '$ 30,00')
        self.assertContains(self.pantalla('?empresa=AA'), 'hasta el 17 dic')

    def test_un_mes_de_solo_notas_de_debito_lo_dice(self):
        self.foto(LISTA, [self.comprobante('2026-12-12', 4, 7000, 'ND5')])
        r = self.pantalla()
        self.assertContains(r, 'No hubo ventas en este período')
        self.assertContains(r, '$ 7.000,00')

    def test_quien_vende_online_y_factura_conserva_las_dos(self):
        self.ejemplo()
        self.venta(HOY, 555)
        r = self.pantalla('?cliente=C1')
        self.assertContains(r, '$ 555,00')
        self.assertContains(r, 'Facturado en Tango')
        r = self.pantalla(r.context['origenes'][1][1])
        self.assertContains(r, 'Vendedor 02')
        self.assertNotContains(r, '$ 555,00')
        self.assertIn('de=tango', r.context['tabla'][0]['enlace'])
        self.assertContains(r, '<input type="hidden" name="de" value="tango">')

    def test_avisa_si_faltan_cantidades(self):
        self.foto(LISTA, [self.comprobante('2026-12-10', 1, 10), self.comprobante('2026-12-10', 2, 90, cantidad=None)])
        r = self.pantalla()
        self.assertContains(r, '$ 90,00</span> no dicen qué cantidad fue')
        self.assertEqual(r.context['promedio'], '$ 10,00')

    def test_un_signo_al_reves_va_aparte(self):
        self.foto(LISTA, [self.comprobante('2026-12-01', 1, 10), self.comprobante('2026-12-01', 2, 50, 'NC1'), self.comprobante('2026-12-01', 3, -5), self.comprobante('2026-12-01', 4, 8, 'REC')])
        self.assertEqual(self.filas()[2], {'raro': 53})
        self.assertContains(self.pantalla(), 'no se reconocen')

    def test_una_reversion_anula_la_factura(self):
        self.foto(LISTA, [self.comprobante('2026-12-01', 1, 100), self.comprobante('2026-12-01', 2, 40), self.comprobante('2026-12-01', 3, -40, 'REV'), self.comprobante('2026-12-02', 4, 7, 'REV')])
        filas, _, aparte = self.filas()
        self.assertEqual((sumar(filas)['plata'], total_de_la_base(self.a, date(2026, 11, 1), HOY), dict(aparte)), (100, 100, {'raro': 7}))

    def rebotado(self, numero, total, tipo='FAC', articulo='Cheque Rechazado', codigo='0902'):
        fila = self.comprobante('2026-12-02', numero, total, tipo, articulo=codigo)
        fila[list(COLUMNAS[LISTA]).index('articulo')] = articulo
        return fila

    def test_un_cheque_rechazado_con_factura_no_es_una_venta(self):
        # Solo, junto con el gasto que se le cobra, y el que se dio vuelta con una nota de crédito.
        self.foto(LISTA, [self.comprobante('2026-12-01', 1, 100), self.rebotado(2, 700), self.rebotado(3, 900, articulo=' CHEQUES  rechazados'),
            self.rebotado(3, 25, articulo='Gastos por valores rechazados', codigo='0901'), self.rebotado(4, -50, 'NC1'), self.rebotado(5, 30, 'ND5'),
            self.comprobante('2026-12-03', 6, -10, 'NC7')])
        filas, _, aparte = self.filas()
        self.assertEqual((sumar(filas)['plata'], sumar(filas)['ventas'], total_de_la_base(self.a, date(2026, 11, 1), HOY)), (115, 2, 115))
        self.assertEqual(dict(aparte), {'rechazo': 1550, 'debito': 30})
        r = self.pantalla()
        self.assertContains(r, 'cheques rechazados cargados con factura por <span class="plata">$ 1.550,00</span>')
        self.assertEqual(r.context['total']['exacto'], '$ 115,00')

    def test_un_cheque_rechazado_con_el_signo_al_reves_no_suma_a_los_rechazados(self):
        self.foto(LISTA, [self.rebotado(1, 700), self.rebotado(2, 700, 'NC1'), self.rebotado(3, -20)])
        self.assertEqual((self.filas()[0], dict(self.filas()[2])), ([], {'rechazo': 700, 'raro': 680}))

    def test_sin_nombre_de_articulo_no_se_adivina(self):
        fila = self.rebotado(1, 700, articulo=None)
        self.foto(LISTA, [fila, self.comprobante('2026-12-01', 2, 100)])
        self.assertEqual((sumar(self.filas()[0])['plata'], total_de_la_base(self.a, date(2026, 11, 1), HOY)), (800, 800))

    def test_las_columnas_se_llaman_como_en_tango(self):
        self.assertEqual((COLUMNAS[LISTA]['articulo'], COLUMNAS[LISTA]['provincia']), ('Descripción', 'Nombre provincia (cliente)'))

    def test_la_pantalla_por_vendedor(self):
        self.ejemplo()
        r = self.pantalla('?desde=2026-11')
        for texto in ('$ 1.560,00', 'Vendedor 01', 'Sin vendedor', 'sin IVA ni percepciones', '$ 7.000,00', 'suelen ser cheques rechazados', 'href="/c/a/ventas/"'):
            self.assertContains(r, texto)
        self.assertNotContains(r, 'Coincide con «El mes»')
        self.assertNotContains(r, '>Empresa<')                       # Con una sola empresa no hay nada para comparar.
        self.assertEqual(r.context['tabla'][0]['enlace'], '?desde=2026-11&hasta=2026-12&por=cliente&medida=plata&vendedor=01')
        r = self.pantalla('?desde=2026-11&por=producto&y=mes&vendedor=01&medida=unidades')
        self.assertEqual([(f['nombre'], f['celdas'], f['total']) for f in r.context['tabla']], [('Artículo ART1', ['10'], '10'), ('Artículo ART2', ['2'], '2')])

    def test_dos_empresas_y_una_que_falta(self):
        self.foto(test_tango.COBRAR, [self.fila(test_tango.COBRAR, 1)], empresa='AA')
        self.ejemplo()
        self.assertContains(self.pantalla(), 'Faltan las ventas de AA')
        # El mismo número en otra empresa es otra factura.
        self.foto(LISTA, [self.comprobante('2026-12-10', 2, 1)], empresa='AA')
        r = self.pantalla('?por=empresa')
        self.assertNotContains(r, 'esto no es todo lo facturado')
        self.assertEqual({f['nombre']: f['ventas'] for f in r.context['tabla']}, {'A': '2', 'AA': '1'})

    def test_repetir_no_cambia_y_un_tramo_nuevo_no_borra_lo_viejo(self):
        self.ejemplo(dias=-2)
        c = self.ejemplo()
        self.assertEqual((c.estado, c.nuevas, c.bajas), ('ok', 0, 0))
        c = self.foto(LISTA, [self.comprobante('2026-12-10', 2, 300, vendedor='03', cliente='C2', provincia='Salta'), self.comprobante('2026-12-11', 3, -200, 'NC7', -20, '02', cliente='C2', cantidad=-1),
                              self.comprobante('2026-12-12', 4, 7000, 'ND5'), self.comprobante('2026-12-13', 5, 40, vendedor=None)])
        self.assertEqual((c.estado, c.bajas), ('ok', 0), c.mensaje)
        self.assertEqual(sumar(self.filas()[0])['plata'], 1560)

    def test_sin_articulo_ni_provincia_no_se_ofrecen(self):
        fuera = ('codigo_articulo', 'articulo', 'provincia')
        campos = list(COLUMNAS[LISTA])
        recortar = lambda fila: [v for c, v in zip(campos, fila) if c not in fuera]
        c = self.foto(LISTA, [recortar(self.comprobante('2026-12-10', 1, 10))], encabezados=recortar(COLUMNAS[LISTA].values()))
        self.assertEqual(c.estado, 'ok', c.mensaje)
        r = self.pantalla('?por=producto')
        self.assertEqual([t for t, _, _ in r.context['ver_por']], ['Vendedor', 'Cliente', 'Mes'])
        self.assertEqual(r.context['por'], 'Vendedor')

    def test_el_renglon_de_totales_no_es_una_venta(self):
        total = [{'total': 10, 'bonificado': 0, 'cantidad': 1}.get(c) for c in COLUMNAS[LISTA]]
        c = self.foto(LISTA, [self.comprobante('2026-12-10', 1, 10), total])
        self.assertEqual((c.estado, c.leidas), ('ok', 1), c.mensaje)

    def test_lista_vieja_y_total_que_no_da(self):
        self.ejemplo(dias=-5)
        r = self.pantalla()
        self.assertContains(r, 'Las ventas de A llegan hasta el 17/12/2026')
        self.assertContains(r, 'hasta el 17 dic')
        with patch('datos.ventas.total_de_la_base', return_value=D(1)):
            r = self.pantalla()
        self.assertContains(r, 'No mostramos estos números')
        self.assertNotContains(r, 'Vendedor 01')

    def test_seis_decimales_y_sin_cantidades(self):
        self.foto(LISTA, [self.comprobante('2026-12-10', n, 10.333333, cantidad=None) for n in (1, 2, 3)])
        r = self.pantalla('?y=mes&medida=unidades')
        self.assertContains(r, '$ 31,00')                             # Suma con todos los decimales y redondea al final: no 30,99.
        self.assertNotContains(r, 'Precio promedio')
        self.assertNotContains(r, 'Unidades')
        self.assertEqual((r.context['medida'], r.context['medidas']), ('plata', []))

    def test_un_grupo_apenas_negativo_no_dice_menos_cero(self):
        self.foto(LISTA, [self.comprobante('2026-12-10', 1, 100000), self.comprobante('2026-12-11', 2, -10, 'NC1', vendedor='02')])
        self.assertEqual([f['parte'] for f in self.pantalla().context['tabla']], ['100 %', '0 %'])
