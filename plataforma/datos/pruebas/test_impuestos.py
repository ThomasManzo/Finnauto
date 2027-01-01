"""«Impuestos»: lo que vence y la cuenta de Ingresos Brutos. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date, datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase

from datos import iibb
from datos import models as m
from datos.pruebas import test_inicio, test_iva
from datos.pruebas.test_iva import emitidos, recibidos, texto_dj

RESUMEN, URL = '/c/a/impuestos/', '/c/a/impuestos/ingresos-brutos/'


class ImpuestosPrueba(TestCase):
    subir, declarar = test_iva.IvaPrueba.subir, test_iva.IvaPrueba.declarar
    cuenta, movimiento, importado, bajada_bien = (getattr(test_inicio.InicioPrueba, x) for x in ('cuenta', 'movimiento', 'importado', 'bajada_bien'))

    def setUp(self):
        test_inicio.InicioPrueba.setUp(self)
        self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))

    def guardar(self, *filas, mes='2026-11', ventas='', estado=302):
        """Cada fila: provincia, parte, alícuota, retenido y a favor."""
        filas = [(*f, *('', '')[len(f) - 3:]) for f in filas]
        datos = {k: [f[n] for f in filas] for n, k in enumerate(('provincia', 'reparto', 'alicuota', 'retenido', 'antes'))}
        r = self.client.post(f'{URL}?mes={mes}', dict(datos, ventas=ventas))
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    def del_mes(self, mes='2026-11'):
        r = self.client.get(f'{URL}?mes={mes}')
        self.assertEqual(r.status_code, 200)
        return r.context['c']

    def impuesto_cargado(self, clave, vence, importe, estado='pendiente', nombre='IVA'):
        m.Carga.objects.create(cliente=self.a, solapa='Impuestos_a_pagar', clave=clave, fecha=vence,
                               datos=dict(impuesto=nombre, periodo='2026-11', vencimiento=vence, importe=importe, estado=estado))

    # --- La cuenta

    def test_una_provincia_con_lo_facturado_en_arca(self):
        self.subir(emitidos(('2026-11-03', 10, 1000), ('2026-11-09', 1, 100, 8)))
        self.guardar(('Corrientes', '100', '3,5', '5', '1,5'))
        c = self.del_mes()
        self.assertEqual((c['ventas'], c['impuesto'], c['pagar'], c['a_favor'], c['completo']), (900, Decimal('31.50'), Decimal('25.00'), 0, True))

    def test_lo_que_sobra_en_una_provincia_no_paga_otra(self):
        self.guardar(('Corrientes', '60', '3', '0', '0'), ('Chaco', '40', '2,5', '50', '0'), ventas='1.000')
        c = self.del_mes()
        self.assertEqual([(x['impuesto'], x['pagar'], x['a_favor']) for x in c['filas']], [(18, 18, 0), (10, 0, 40)])
        self.assertEqual((c['pagar'], c['a_favor']), (18, 40))
        # Al mes siguiente valen los mismos porcentajes y lo que sobró sigue en su provincia.
        self.guardar(('Corrientes', '60', '3'), ('Chaco', '40', '2,5'), mes='2026-12', ventas='2.000')
        c = self.del_mes('2026-12')
        self.assertEqual([(x['antes'], x['pagar'], x['a_favor']) for x in c['filas']], [(0, 36, 0), (40, 0, 20)])
        self.assertEqual(m.IngresosBrutosMes.objects.get(mes='2026-12-01').provincias, [])

    def test_porcentajes_nuevos_valen_desde_ese_mes(self):
        self.guardar(('Corrientes', '100', '3'), ventas='1000')
        self.guardar(('Corrientes', '100', '4'), mes='2026-12', ventas='1000')
        self.assertEqual((self.del_mes()['impuesto'], self.del_mes('2026-12')['impuesto']), (30, 40))
        self.assertEqual(self.del_mes('2026-10')['filas'], [])

    def test_sin_las_ventas_de_un_mes_no_se_arrastra(self):
        self.guardar(('Corrientes', '100', '3', '90', '0'), mes='2026-10', ventas='1000')
        self.guardar(('Corrientes', '100', '3'), mes='2026-12', ventas='1000')
        c = self.del_mes('2026-12')
        self.assertEqual((c['filas'][0]['antes'], c['pagar'], c['completo']), (None, 30, False))
        self.guardar(('Corrientes', '100', '3'), ventas='1000')
        self.assertEqual(self.del_mes('2026-12')['filas'][0]['antes'], 30)

    def test_un_mes_sin_datos_deja_provisorios_los_que_siguen(self):
        self.guardar(('Corrientes', '100', '3', '130', '0'), mes='2026-09', ventas='1000')  # Octubre queda sin ventas.
        self.guardar(('Corrientes', '100', '3'), ventas='1000')
        self.guardar(('Corrientes', '100', '3', '50'), mes='2026-12', ventas='1000')
        self.assertEqual([self.del_mes(x)['completo'] for x in ('2026-09', '2026-10', '2026-11', '2026-12')], [True, False, False, False])
        r = self.client.get(f'{URL}?mes=2026-10')
        self.assertContains(r, 'Falta</p>', 3)
        self.assertNotContains(r, '<small>A favor</small>')
        self.guardar(('Corrientes', '100', '3'), mes='2026-10', ventas='1000')
        self.assertEqual([(x['completo'], x['a_favor']) for x in map(self.del_mes, ('2026-10', '2026-11', '2026-12'))], [(True, 70), (True, 40), (True, 60)])

    def test_una_provincia_que_sale_y_vuelve_conserva_lo_suyo(self):
        self.guardar(('Corrientes', '50', '3', '', '0'), ('Chaco', '50', '2', '50', '0'), mes='2026-10', ventas='1000')
        self.guardar(('Corrientes', '100', '3'), ventas='1000')
        self.guardar(('Corrientes', '50', '3'), ('Chaco', '50', '2'), mes='2026-12', ventas='1000')
        self.assertEqual(self.del_mes('2026-12')['filas'][1]['antes'], 40)

    def test_los_coeficientes_redondeados_no_pierden_ventas(self):
        self.guardar(*((p, '33,33', '3') for p in ('Corrientes', 'Chaco', 'Salta')), ventas='100.000.000,01')
        self.assertEqual(sum(x['base'] for x in self.del_mes()['filas']), Decimal('100000000.01'))

    def test_un_archivo_de_antes_sin_los_otros_tributos(self):
        for total, seguro in (('1240.00', False), ('1210.00', True)):
            m.LibroArca.objects.all().delete()
            self.subir(emitidos(('2026-11-03', 10, 1000)))
            libro = m.LibroArca.objects.get()
            del libro.datos[0]['otros']
            libro.datos[0]['total'] = total
            libro.save()
            self.assertEqual(iibb.vendido(self.a, iibb_libros(self.a), date(2026, 11, 1))[1], seguro)

    def test_lo_escrito_a_mano_manda_y_se_puede_borrar(self):
        self.subir(emitidos(('2026-11-03', 10, 1000)))
        self.guardar(('Corrientes', '100', '3', '', '0'), ventas='500')
        self.assertEqual(self.del_mes()['ventas'], 500)
        self.guardar(('Corrientes', '100', '3'), ventas='')
        c = self.del_mes()
        self.assertEqual((c['ventas'], c['filas'][0]['antes'], m.IngresosBrutosMes.objects.count()), (1000, None, 1))
        self.guardar(('Corrientes', '100', '3'), ventas='0')
        self.assertEqual(self.del_mes()['ventas'], 0)

    def test_percepciones_cobradas_no_son_ventas(self):
        self.subir(emitidos(('2026-11-03', 10, 1000)).replace(b';0,00;210,00;1210,00', b';30,00;210,00;1240,00'))
        self.assertEqual(iibb.vendido(self.a, iibb_libros(self.a), date(2026, 11, 1)), (1000, True))

    def test_tango_con_una_sola_empresa(self):
        def vender(empresa, n):
            m.Carga.objects.create(cliente=self.a, solapa='Tango_ventas', clave=f'{empresa}{n}', fecha=date(2026, 11, 5),
                                   datos=dict(empresa=empresa, tipo='FAC', comprobante=str(n), total='1000', bonificado='100', fecha='2026-11-05'))
        vender('Una', 1)
        self.assertEqual(iibb.vendido(self.a, iibb_libros(self.a), date(2026, 11, 1)), (900, True))
        vender('Otra', 2)  # No se sabe cuál declara.
        self.assertEqual(iibb.vendido(self.a, iibb_libros(self.a), date(2026, 11, 1)), (None, False))

    def test_lo_que_no_se_entiende_no_se_guarda(self):
        for filas, dice in (([('Corrientes', '90', '3')], 'suman 90 %'), ([('Corrientes', '50', '3'), ('Corrientes', '50', '3')], 'dos veces'), ([('Atlantida', '100', '3')], 'reconoce'),
                            ([('', '100', '')], 'al menos una'), ([('Corrientes', '100', '35')], 'alícuota'), ([('Corrientes', '100', '')], 'alícuota'), ([('Corrientes', '100', '3', 'mucho')], 'retenido')):
            self.assertContains(self.guardar(*filas, ventas='777', estado=400), dice, status_code=400)
        self.assertEqual(m.IngresosBrutosMes.objects.count(), 0)
        self.assertContains(self.guardar(('Corrientes', '90', '3'), ventas='777', estado=400), 'value="777"', status_code=400)
        self.guardar(('Corrientes', '100', '3'), mes='2020-01', estado=400)
        self.guardar(('Corrientes', '33,33', '3'), ('Chaco', '33,33', '3'), ('Salta', '33,33', '3'))

    def test_lo_que_debito_el_banco(self):
        self.guardar(('Corrientes', '100', '3'), ventas='1000')
        self.movimiento(self.cuenta(), date(2026, 11, 5), -45, 0, descripcion='ING. BRUTOS S/ CRED REGIM.RECAUDACION SIRCREB', fuente='galicia_movimientos.csv')
        self.assertContains(self.client.get(f'{URL}?mes=2026-11'), '$ 45,00')

    # --- El resumen

    def test_lo_que_vence(self):
        self.impuesto_cargado('1', '2026-12-01', '100')
        self.impuesto_cargado('2', '2026-12-28', '200', nombre='Ganancias')
        self.impuesto_cargado('3', '2026-12-29', '999', estado='pagado')
        for quien, importe in (('ARBA', 50), ('Proveedor Inventado', 7000)):
            m.Comprobante.objects.create(cliente=self.a, quien=quien, importe=importe, moneda='ARS', fecha='2026-12-20', vence='2026-12-30')
        r = self.client.get(RESUMEN)
        self.assertEqual([(n, s[0]['exacto'], c) for n, s, c, _ in r.context['numeros']], [('Vencido', '$ 100,00', 1), ('Próximos 30 días', '$ 250,00', 2)])
        self.assertNotContains(r, 'Proveedor Inventado')
        self.assertContains(r, 'Completar', 2)  # Ni IVA ni Ingresos Brutos.

    def test_las_tarjetas_de_noviembre(self):
        self.subir(emitidos(('2026-11-03', 10, 1000)), recibidos(('05/11/2026', 7, 400)))
        self.guardar(('Corrientes', '100', '3', '50', '0'))
        iva, brutos = (x for _, _, x in self.client.get(RESUMEN).context['tarjetas'])
        self.assertEqual((iva['importe']['exacto'], iva['pagar'], iva['provisorio'], iva['presentado']), ('$ 126,00', True, True, False))
        self.assertEqual((brutos['importe']['exacto'], brutos['pagar'], brutos['provisorio']), ('$ 20,00', False, False))
        self.declarar(texto_dj('210,00', '84,00', arca='126,00'))
        self.assertTrue(self.client.get(RESUMEN).context['tarjetas'][0][2]['presentado'])

    def test_lo_bajado_antes_de_fin_de_mes_es_provisorio(self):
        self.declarar(texto_dj('0,00', '0,00', mes='202610'))
        self.subir(emitidos(('2026-11-03', 10, 1000)), recibidos(('05/11/2026', 7, 400)))
        self.guardar(('Corrientes', '100', '3', '', '0'))
        ver = lambda: [x['provisorio'] for _, _, x in self.client.get(RESUMEN).context['tarjetas']]
        for dia, provisorio in ((29, True), (30, True)):
            m.LibroArca.objects.update(creado=datetime(2026, 11, dia, 20, tzinfo=test_inicio.ZONA))
            self.assertEqual(ver(), [provisorio] * 2)
        # Un archivo posterior que solo trae diciembre no completa noviembre.
        self.subir(emitidos(('2026-12-03', 11, 1000)), recibidos(('05/12/2026', 8, 400)))
        self.assertEqual([self.del_mes()['completo'], iibb_libros(self.a).entero('compras', date(2026, 11, 1))], [False, False])
        m.LibroArca.objects.filter(desde__gte=date(2026, 12, 1)).delete()
        m.LibroArca.objects.update(creado=datetime(2026, 12, 1, 9, tzinfo=test_inicio.ZONA))
        self.assertEqual(ver(), [False] * 2)

    def test_la_tarjeta_dice_las_dos_cosas(self):
        self.guardar(('Corrientes', '60', '3', '0', '0'), ('Chaco', '40', '2,5', '50', '0'), ventas='1.000')
        brutos = self.client.get(RESUMEN).context['tarjetas'][1][2]
        self.assertEqual((brutos['importe']['corto'], brutos['aparte']['corto']), ('$ 18', '$ 40'))

    # --- Quién puede

    def test_permisos(self):
        self.guardar(('Corrientes', '100', '3'), ventas='1000')
        solo_mira = get_user_model().objects.create_user(username='mira')
        solo_mira.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        self.client.force_login(solo_mira)
        self.assertNotContains(self.client.get(f'{URL}?mes=2026-11'), 'Guardar')
        self.guardar(('Corrientes', '100', '9'), estado=403)
        for rol, estado in (('operativo', 404), ('dueno', 200)):
            persona = get_user_model().objects.create_user(username=rol)
            m.Membresia.objects.create(usuario=persona, cliente=self.a, rol=rol)
            self.client.force_login(persona)
            for url in (RESUMEN, URL):
                self.assertEqual(self.client.get(url).status_code, estado, rol)
                self.assertEqual(self.client.get(url.replace('/a/', '/b/')).status_code, 404)


def iibb_libros(cliente):
    from datos.iva import Libros
    return Libros(cliente)
