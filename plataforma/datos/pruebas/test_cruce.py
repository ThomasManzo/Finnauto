"""«Cruce»: banco contra Tango, con datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache

from datos import cruce as c
from datos import models as m
from datos.adaptadores.tango_excel import COLUMNAS
from datos.pruebas.test_inicio import HOY
from datos.pruebas.test_tango import TangoPrueba as Base
from datos.tablas import CATALOGO

TESORERIA = c.TESORERIA


class CrucePrueba(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        # Las reglas de verdad con un perfil inventado: dos cuentas de Galicia comparten la cuenta 11 de Tango.
        r = c.reglas()
        self.perfil = {'empresa': 'A', 'cuentas': {'GALICIA 1': 11, 'GALICIA 2': 11, 'MACRO 3': 13}, 'cuit_propio': '30-11111111-8'}
        with patch.object(r.json, 'load', return_value={'cruce': self.perfil}), patch.object(r.io, 'open'):
            self.cfg = r.cargar_config('inventado')
        cambio = patch('datos.cruce.configuracion', side_effect=lambda cliente: self.cfg if cliente == self.a else None)
        cambio.start()
        self.addCleanup(cambio.stop)
        self.numero = 0

    def renglon(self, dia, importe, codigo=11, numero=None, **datos):
        """Un renglón de Tango. Positivo entra a la cuenta (debe); negativo sale (haber)."""
        self.numero += 1
        return self.fila(TESORERIA, numero or self.numero, **dict(dict(fecha=datetime.fromisoformat(dia), tipo='REC' if importe > 0 else 'O/P', comprobante=f'X{self.numero:08d}', renglon=1,
            codigo_cuenta=codigo, cuenta='Galicia', cuenta_banco='GALICIA', banco='GALICIA', debe=max(importe, 0), haber=max(-importe, 0), cliente='Cliente inventado' if importe > 0 else None,
            proveedor=None if importe > 0 else 'Proveedor inventado', cuit_cliente=None, cuit_proveedor=None, leyenda='una leyenda'), **datos))

    def mov(self, dia, importe, cuenta='GALICIA 1', categoria='Cobranza', concepto='un movimiento'):
        x = self.carga('Banco_movimientos', fecha=dia, cuenta=cuenta, empresa='A', importe=str(importe), categoria=categoria, concepto=concepto)
        m.Carga.objects.filter(pk=x.pk).update(fecha=dia)

    def cruzado(self, *renglones):
        """Tango desde el 1 de octubre, con esos renglones."""
        corrida = self.foto(TESORERIA, [self.renglon('2026-10-01', 77, codigo=99, cuenta='Caja', cuenta_banco='CAJA'), *renglones])
        self.assertEqual(corrida.estado, 'ok', self.salida.getvalue())

    def pantalla(self, mes='2026-11'):
        return self.ver(f'cruce/?mes={mes}')

    # --- Traer la tesorería

    def test_el_tramo_avanza_y_lo_anterior_se_conserva(self):
        primera = self.foto(TESORERIA, [self.renglon('2026-10-05', 10), self.renglon('2026-11-05', 20), self.renglon('2026-11-06', 30)], -2)
        self.assertEqual((primera.estado, primera.nuevas), ('ok', 3))
        # Ya no trae octubre, cambió uno, desapareció otro y sumó uno.
        segunda = self.foto(TESORERIA, [self.renglon('2026-11-05', 25, numero=2, comprobante='X00000002'), self.renglon('2026-12-01', 40, numero=9)])
        self.assertEqual((segunda.estado, segunda.nuevas, segunda.actualizadas, segunda.bajas), ('ok', 1, 1, 1))
        self.assertEqual(sorted(self.vigentes(TESORERIA).values_list('datos__debe', flat=True)), ['10', '25', '40'])
        self.comprobar()

    def test_un_renglon_repetido_frena_todo(self):
        igual = self.renglon('2026-11-05', 10)
        corrida = self.foto(TESORERIA, [igual, igual])
        self.assertEqual((corrida.estado, self.vigentes(TESORERIA).count()), ('fallo', 0))
        corrida = self.foto(TESORERIA, [self.renglon('2026-11-05', 10, numero=1, renglon=r, codigo_cuenta=k) for r, k in ((1, 11), (2, 11), (1, 12))])
        self.assertEqual((corrida.estado, corrida.nuevas), ('ok', 3))

    def test_sin_columna_de_proveedor_y_sin_otra(self):
        columnas = list(COLUMNAS[TESORERIA].values())
        fila = self.renglon('2026-11-05', 10)
        sin = lambda nombre: ([v for v, k in zip(fila, columnas) if k != nombre], [k for k in columnas if k != nombre])
        filas, encabezados = sin('Proveedor (encab.)')
        self.assertEqual(self.foto(TESORERIA, [filas], empresa='AA', encabezados=encabezados).estado, 'ok')
        filas, encabezados = sin('Leyenda')
        mala = self.foto(TESORERIA, [filas], encabezados=encabezados)
        self.assertEqual((mala.estado, 'Leyenda' in self.salida.getvalue()), ('fallo', True))

    def test_no_se_mezcla_con_cuentas(self):
        self.cruzado(self.renglon('2026-11-05', 10))
        self.assertNotContains(self.ver(), 'A cobrar en Tango')
        tabla = next(t for t in CATALOGO if t.codigo == 'tango-tesoreria')
        self.assertEqual((tabla.grupo, self.ver('tablas/tango-tesoreria/').context['pagina'].paginator.count), ('Tango', 2))
        self.assertContains(self.client.get('/estado/?cliente=a'), 'Tesorería, empresa A')

    # --- La pantalla

    def test_contra_una_cuenta_a_mano(self):
        self.mov('2026-11-03', 1000)                                                     # Igual en los dos.
        self.mov('2026-11-10', -400, categoria='Proveedores')                            # Falta en Tango.
        self.mov('2026-11-11', 100, cuenta='GALICIA 2')                                  # Falta en Tango, en la otra cuenta.
        self.mov('2026-11-12', -500, categoria='Impuestos', concepto='IMP LEY 25413')    # Gasto sin cargar.
        self.mov('2026-11-30', 1, cuenta='GALICIA 2', categoria='Impuestos')
        self.carga('Banco_saldos', banco='GALICIA', cuenta='1', empresa='A', fecha='2026-11-30', saldo='5')      # Las dos llegan a fin de mes.
        self.cruzado(self.renglon('2026-11-03', 1000), self.renglon('2026-11-20', -250))
        r = self.pantalla()
        x = r.context
        self.assertEqual((x['parte'], x['movido']['exacto']), (49, '$ 2.001,00'))        # 1000 de 2001: para abajo.
        self.assertEqual([(f['fecha'].day, f['texto']) for f in x['falta']['primeros']], [(10, '-$ 400,00'), (11, '$ 100,00')])
        self.assertEqual((x['falta']['cantidad'], x['falta']['total']['exacto']), (2, '$ 500,00'))   # No se compensan.
        self.assertEqual([(f['fecha'].day, f['texto'], f['nota']) for f in x['de_mas']['primeros']], [(20, '-$ 250,00', '')])
        self.assertEqual((x['gastos']['cantidad'], x['gastos']['exacto']), (2, '$ 501,00'))
        # Lo que sobra de la cuenta 11 se cuenta una sola vez aunque la compartan dos cuentas. Macro no trajo nada: no figura.
        self.assertEqual([(k['nombre'], k['movido'], k['falta'], k['de_mas'], k['gastos']) for k in x['cuentas']],
            [('Galicia 1', '$ 1.900,00', '$ 400,00', '$ 250,00', '$ 500,00'), ('Galicia 2', '$ 101,00', '$ 100,00', '', '$ 1,00')])
        self.assertContains(r, 'Proveedor inventado')

    def test_lo_de_la_ultima_semana_va_aparte(self):
        self.mov('2026-12-15', 10)                                                       # Justo una semana.
        self.mov('2026-12-16', 20)
        self.cruzado()
        x = self.pantalla('2026-12').context
        self.assertEqual(([f['texto'] for f in x['falta']['primeros']], [f['texto'] for f in x['nuevos']['primeros']]), (['$ 10,00'], ['$ 20,00']))
        self.assertEqual(c.sin_cargar(self.a, HOY)['cantidad'], 1)

    def test_lo_de_la_ultima_semana_en_tango_tambien_espera(self):
        self.mov('2026-12-21', 1)
        gasto = lambda dia, importe: self.renglon(dia, importe, tipo='OPF', leyenda='Comisiones', proveedor='BANCO INVENTADO', cliente=None, cuit_cliente=None)
        self.cruzado(self.renglon('2026-12-15', -30), self.renglon('2026-12-16', -7), gasto('2026-12-10', -4), gasto('2026-12-17', -2))
        x = self.pantalla('2026-12').context
        self.assertEqual(([f['texto'] for f in x['de_mas']['primeros']], x['espera']), (['-$ 30,00', '-$ 4,00'], dict(cantidad=2, texto='$ 9,00')))
        self.assertEqual((x['cuentas'][0]['de_mas'], x['gastos_tango']['exacto']), ('$ 34,00', '$ 4,00'))

    def test_una_cuenta_quieta_con_el_saldo_leido_despues(self):
        self.mov('2026-12-09', 1)
        gasto = self.renglon('2026-12-10', -4, tipo='OPF', leyenda='Comisiones', proveedor='BANCO INVENTADO', cliente=None, cuit_cliente=None)
        self.cruzado(gasto)
        self.assertEqual(self.pantalla('2026-12').context['espera']['cantidad'], 1)
        self.carga('Banco_saldos', banco='GALICIA', cuenta='1', empresa='A', fecha='2026-12-21', saldo='5')
        cache.clear()
        x = self.pantalla('2026-12').context
        self.assertEqual((x['de_mas']['cantidad'], x['espera']['cantidad'], x['gastos_tango']['exacto']), (1, 0, '$ 4,00'))

    def test_dos_cuentas_en_un_codigo_manda_la_que_llega_menos_lejos(self):
        self.mov('2026-12-20', 1)
        self.mov('2026-12-09', 2, cuenta='GALICIA 2')
        self.cruzado(self.renglon('2026-12-10', -4, tipo='OPF', leyenda='Comisiones', proveedor='BANCO INVENTADO'))
        x = self.pantalla('2026-12').context
        self.assertEqual((x['de_mas']['cantidad'], x['espera']['cantidad']), (0, 1))     # Puede estar en el extracto que falta.
        self.carga('Banco_saldos', banco='GALICIA', cuenta='2', empresa='A', fecha='2026-12-20', saldo='5')
        cache.clear()
        self.assertEqual(self.pantalla('2026-12').context['de_mas']['cantidad'], 1)

    def test_un_banco_sin_extracto_no_es_una_diferencia(self):
        self.mov('2026-11-03', 1000)
        self.mov('2026-10-20', 5, cuenta='MACRO 3')
        self.cruzado(self.renglon('2026-11-03', 1000), self.renglon('2026-11-28', 300))
        x = self.pantalla().context
        self.assertEqual((x['de_mas']['cantidad'], x['espera']), (0, dict(cantidad=1, texto='$ 300,00')))
        self.assertEqual([(k['nombre'], k['hasta'].isoformat(), k['corto'], k['parte']) for k in x['cuentas']], [('Galicia 1', '2026-11-03', True, 100), ('Macro 3', '2026-10-20', True, None)])
        # Una cuenta quieta: no se movió, pero el banco se leyó igual.
        s = self.carga('Banco_saldos', fecha='2026-12-21', banco='MACRO', cuenta='3', empresa='A', saldo='5')
        m.Carga.objects.filter(pk=s.pk).update(fecha='2026-12-21')
        cache.clear()
        macro = self.pantalla().context['cuentas'][1]
        self.assertEqual((macro['hasta'].isoformat(), macro['corto']), ('2026-12-21', False))

    def test_no_pide_cargar_lo_que_tango_no_llego_a_traer(self):
        for dia, importe in (('2026-12-01', 10), ('2026-12-02', 20), ('2026-12-10', 40)):
            self.mov(dia, importe)
        self.mov('2026-12-03', -5, categoria='Impuestos', concepto='IMP LEY 25413')
        self.foto(TESORERIA, [self.renglon('2026-10-01', 77, codigo=99)], -13)           # Tango al 9 de diciembre: vale hasta el 2.
        x = self.pantalla('2026-12')
        self.assertEqual((x.context['falta']['cantidad'], x.context['nuevos']['cantidad'], x.context['gastos']['cantidad'], x.context['gastos']['nuevos']), (2, 1, 0, 1))
        self.assertContains(x, 'Lo último de Tango es del 09/12/2026')
        self.assertContains(x, 'sin contar 1 posterior al 02/12')
        self.assertEqual([f['texto'] for f in c.presentar([dict(c=100, nota='queda $1.234 y -$ 5,50 <b>')])], ['$ 1,00'])
        self.assertEqual(str(c.tapar('queda $1.234 y -$ 5,50 <b>')), 'queda <span class="plata">$1.234</span> y <span class="plata">-$ 5,50</span> &lt;b&gt;')

    def test_fecha_corregida_fuera_del_tramo_y_archivo_vacio(self):
        self.foto(TESORERIA, [self.renglon('2026-10-01', 5, numero=1), self.renglon('2026-11-05', 10, numero=2)], -3)
        corrida = self.foto(TESORERIA, [self.renglon('2026-11-05', 10, numero=2, comprobante='X00000002'), self.renglon('2026-11-20', 5, numero=1, comprobante='X00000001')], -2)
        self.assertEqual((corrida.estado, corrida.nuevas, corrida.actualizadas, self.vigentes(TESORERIA).count()), ('ok', 0, 1, 2), corrida.mensaje)
        for confirmar in ((), [f'{TESORERIA} A']):
            corrida = self.foto(TESORERIA, [], -1, confirmar=confirmar)
            self.assertEqual((corrida.estado, self.vigentes(TESORERIA).count()), ('fallo', 2))
        self.comprobar()

    def test_porcentaje_redondeo_y_cuenta_que_no_vino(self):
        self.assertEqual((c.porcentaje(10 ** 12 - 1, 10 ** 12), c.centavos('1.005'), c.centavos('-0.29'), c.centavos(None)), (99, 100, -29, 0))
        # GALICIA 1 es la primera del perfil, pero no trajo nada: lo que sobra de Tango va en la 2.
        self.mov('2026-11-03', 1000, cuenta='GALICIA 2')
        self.mov('2026-11-25', 1, cuenta='GALICIA 2')
        self.cruzado(self.renglon('2026-11-03', 1000), self.renglon('2026-11-10', -250))
        s = self.carga('Banco_saldos', fecha='2026-12-21', banco='GALICIA', cuenta='1', empresa='AA', saldo='5')  # Es de otra empresa.
        m.Carga.objects.filter(pk=s.pk).update(fecha='2026-12-21')
        self.assertEqual([(k['nombre'], k['parte'], k['de_mas']) for k in self.pantalla().context['cuentas']], [('Galicia 2', 99, '$ 250,00')])

    def test_si_el_control_no_da_no_hay_numeros(self):
        self.mov('2026-11-03', 987654)
        self.cruzado()
        cache.clear()
        with patch.object(c.reglas(), 'armar_informe', return_value={'control_ok': False}):
            r = self.pantalla()
            self.assertContains(r, 'La cuenta de control de este mes no da')
            self.assertNotContains(r, '987.654')
            self.assertIsNone(c.sin_cargar(self.a, HOY))

    def test_cuenta_que_el_perfil_no_nombra(self):
        self.mov('2026-11-03', 1000)
        self.mov('2026-11-04', 1, cuenta='BANCO NUEVO 9')
        self.mov('2026-10-04', 1)
        self.cruzado()
        self.assertContains(self.pantalla(), 'No se sabe qué cuenta de Tango es BANCO NUEVO 9')
        self.assertNotContains(self.pantalla('2026-10'), 'BANCO NUEVO')

    def test_fecha_imposible_y_cheque_sin_debitar(self):
        self.mov('2026-11-03', 1000)
        self.mov('2026-12-20', 5)
        self.foto('Tango_cheques_propios', [self.fila('Tango_cheques_propios', 8, -30, 60, cuenta_emision='GALICIA')])
        self.cruzado(self.renglon('2026-11-05', 1), self.renglon('2027-09-29', 33))
        notas = [f['nota'] for f in self.pantalla().context['revisar']]
        self.assertTrue(any('imposible' in n for n in notas), notas)
        self.assertTrue(any('cheque propio' in n for n in notas), notas)

    def test_que_meses_se_ofrecen(self):
        for dia in ('2026-09-10', '2026-10-10', '2026-11-10', '2026-12-10'):
            self.mov(dia, 5)
        self.cruzado()
        r = self.ver('cruce/')
        self.assertEqual((r.context['mes'], [x for x, _ in r.context['meses']], r.context['anterior'], r.context['siguiente']), ('2026-12', ['2026-12', '2026-11', '2026-10'], '2026-11', ''))
        self.assertContains(self.pantalla('2026-09'), 'No hay datos para ese mes.')      # Tango no lo trae entero.
        self.assertContains(self.pantalla('cualquiera'), 'No hay datos para ese mes.')
        # Una fecha mal escrita en Tango no hace pasar por completo un mes que no trae.
        cache.clear()
        self.foto(TESORERIA, [self.renglon('2026-10-01', 77, codigo=99, numero=1, comprobante='X00000001'), self.renglon('2019-10-01', 5, codigo=99, numero=50), self.renglon('2027-08-01', 5, codigo=99, numero=51)])
        self.assertEqual([x for x, _ in self.ver('cruce/').context['meses']], ['2026-12', '2026-11', '2026-10'])

    def test_el_resultado_guardado_se_renueva_con_otra_lista(self):
        self.mov('2026-11-03', 1000)
        self.cruzado()
        self.assertEqual(self.pantalla().context['falta']['cantidad'], 1)
        with patch('datos.cruce.leer', side_effect=AssertionError('ya estaba calculado')):
            self.assertEqual(self.pantalla().context['falta']['cantidad'], 1)
        self.cruzado(self.renglon('2026-11-03', 1000))
        self.assertEqual(self.pantalla().context['falta']['cantidad'], 0)

    # --- Quién la ve

    def test_solo_con_perfil_bancos_y_tesoreria(self):
        faltan = 'Para cruzar hacen falta'
        self.assertNotContains(self.ver(), '/cruce/')
        self.cruzado()
        self.assertNotContains(self.ver(), '/cruce/')
        self.assertContains(self.pantalla(), faltan)
        self.mov('2026-11-03', 1000)
        self.assertContains(self.ver('caja/'), '/c/a/cruce/')  # En el menú, aunque no haya ninguna lista de pendientes.
        self.cfg = None
        self.assertNotContains(self.ver(), '/cruce/')
        self.assertContains(self.ver('cruce/', 'b'), faltan)

    def test_perfil_que_no_existe_o_sin_cruce(self):
        patch.stopall()
        real = c.configuracion
        r = c.reglas()
        self.assertIsNone(real(m.Cliente(codigo='no-existe-este-cliente')))
        with patch.object(r.json, 'load', return_value={}), patch.object(r.io, 'open'):
            self.assertIsNone(real(m.Cliente(codigo='a')))

    def test_permisos(self):
        self.client.force_login(get_user_model().objects.create_user(username='de-afuera'))
        self.assertEqual(self.client.get('/c/a/cruce/').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get('/c/a/cruce/').status_code, 302)

    def test_aviso_en_inicio(self):
        self.mov('2026-11-03', 1000)
        self.cruzado()
        r = self.ver()
        self.assertContains(r, 'Falta cargar en Tango')
        self.assertContains(r, '1 movimiento de los bancos, de hace una semana o más.')
        self.assertContains(r, '/c/a/cruce/?mes=2026-11')
        # Inicio no hace la cuenta: usa la que dejó la importación, y si entró otra lista lo dice.
        with patch('datos.cruce.leer', side_effect=AssertionError('demora la primera pantalla')):
            self.assertContains(self.ver(), 'Falta cargar en Tango')
            m.Corrida.objects.create(cliente=self.a, fuente='Banco_movimientos', inicio='2026-12-22T10:00Z', fin='2026-12-22T10:00Z', estado='ok')
            self.assertContains(self.ver(), 'Falta comparar los bancos con Tango')
        c.preparar(self.a)
        self.assertContains(self.ver(), 'Falta cargar en Tango')
        self.cruzado(self.renglon('2026-11-03', 1000))
        self.assertNotContains(self.ver(), 'Falta cargar en Tango')
