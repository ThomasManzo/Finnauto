"""«El mes» por categorías, con datos inventados. Hoy es martes 22 de diciembre de 2026."""
from datetime import date
from uuid import uuid4

from datos import models as m
from datos.bancos import datos
from datos.mes_categorias import meses_con_movimientos, movimientos, ultimo_habil
from datos.pruebas import test_bancos
from datos.pruebas.test_inicio import HOY


class MesCategoriasPrueba(test_bancos.Base):
    def mov(self, fecha, importe, categoria, cuenta='GALICIA 1', concepto='x', solapa='Banco_movimientos'):
        c = self.carga(solapa, fecha=fecha, cuenta=cuenta, importe=str(importe), categoria=categoria, concepto=concepto)
        m.Carga.objects.filter(pk=c.pk).update(fecha=fecha)

    def al_cierre(self, fecha, valor):
        c = self.carga('Banco_saldos', fecha=fecha, banco='GALICIA', cuenta='1', empresa='A', saldo=str(valor))
        m.Carga.objects.filter(pk=c.pk).update(fecha=fecha)

    def historia(self):
        self.al_cierre('2026-10-31', 1000)
        for fecha, importe, categoria in (
                ('2026-11-01', 500, 'Cobranza'), ('2026-11-03', -20, 'Cobranza'), ('2026-11-05', -300, 'Sueldos'), ('2026-11-06', 30, 'Sueldos'),
                ('2026-11-07', -70, 'Sueldos'), ('2026-11-07', 70, 'Sueldos'), ('2026-11-10', 900, 'Prestamo'), ('2026-11-11', -400, 'Prestamo'),
                ('2026-11-12', -50, 'Transferencia Interna'), ('2026-11-13', 50, 'Transferencia Interna')):
            self.mov(fecha, importe, categoria)
        self.al_cierre('2026-11-30', 1710)

    def ver_mes(self, mes='2026-11'):
        return self.ver(f'mes/?mes={mes}')

    def filas(self, r, bloque):
        return [(f['nombre'], [v['texto'] for v in f['valores']]) for f in bloque]

    def test_contra_una_cuenta_a_mano(self):
        self.historia()
        r = self.ver_mes()
        c = r.context['categorias']
        self.assertEqual([t['importe']['exacto'] for t in c['tarjetas']], ['$ 1.380,00', '-$ 670,00', '$ 710,00', '$ 210,00'])
        self.assertEqual(self.filas(r, c['bloques'][0]['filas']), [('Prestamo', ['$ 900,00']), ('Cobranza', ['$ 480,00'])])
        self.assertEqual(self.filas(r, c['bloques'][1]['filas']), [('Prestamo', ['-$ 400,00']), ('Sueldos', ['-$ 270,00'])])
        self.assertEqual(self.filas(r, c['saldo']), [('Saldo al empezar', ['$ 1.000,00']), ('Ingresos menos egresos', ['$ 710,00']), ('Saldo al terminar', ['$ 1.710,00'])])
        self.assertContains(r, 'Este mes cierra')
        self.assertEqual([(d['nombre'], d['cantidad'], d['total']) for d in c['detalle']][:2], [('Prestamo', 2, '$ 500,00'), ('Cobranza', 2, '$ 480,00')])
        # Nunca vendió online: esas secciones no aparecen.
        for texto in ('Ventas por canal', 'Publicidad', 'Más números del mes'):
            self.assertNotContains(r, texto)

    def test_lo_que_no_cierra(self):
        self.historia()
        self.mov('2026-11-20', 7, 'Transferencia Interna')         # Llegó un pase y no está de dónde salió.
        self.al_cierre('2026-11-29', 1)
        r = self.ver_mes()
        self.assertEqual(self.filas(r, r.context['categorias']['saldo'])[2:4], [('Pases entre cuentas propias que no se compensan', ['$ 7,00']), ('Diferencia sin explicar', ['-$ 7,00'])])
        self.assertContains(r, 'Galicia: <strong class="plata">-$ 7,00</strong>. Puede faltar un movimiento o un día del extracto, o haber uno repetido.')
        self.assertNotContains(r, 'Este mes cierra')

    def test_un_banco_que_se_queda_en_el_medio_no_cierra_el_mes(self):
        self.historia()
        c = self.carga('Banco_saldos', fecha='2026-10-30', banco='OTRO', cuenta='9', empresa='A', saldo='5')
        otra = self.carga('Banco_saldos', fecha='2026-11-02', banco='OTRO', cuenta='9', empresa='A', saldo='5')
        for fila, fecha in ((c, '2026-10-30'), (otra, '2026-11-02')):
            m.Carga.objects.filter(pk=fila.pk).update(fecha=fecha)
        r = self.ver_mes()
        self.assertContains(r, 'Este mes puede estar incompleto. Lo último que hay es: OTRO, 02/11.')
        self.assertNotContains(r, 'Este mes cierra')
        # Octubre terminó un sábado: con el viernes alcanza.
        self.assertEqual([str(ultimo_habil(date(2026, 10, d))) for d in (30, 31)], ['2026-10-30', '2026-10-30'])

    def test_que_meses_se_ofrecen(self):
        meses = lambda: meses_con_movimientos(movimientos(self.a, HOY))
        self.assertEqual(meses(), [])
        self.mov('2026-09-15', 1, 'Cobranza')
        self.mov('2026-12-10', 1, 'Cobranza')
        self.mov('2027-01-10', 1, 'Cobranza')                      # Con fecha futura no se movió nada.
        self.carga('Cuotas_prestamos', banco='X', linea='Y', vencimiento='2029-06-01', capital='1', estado='Pendiente')
        self.assertEqual(meses(), ['2026-12', '2026-11', '2026-10', '2026-09'])
        self.assertContains(self.ver_mes('2026-09'), 'Este mes está incompleto: los datos empiezan el 15/09/2026.')
        self.mov('2026-11-01', 1, 'Cobranza', cuenta='Caja A', solapa='Caja_movimientos')
        self.assertEqual(meses(), ['2026-12', '2026-11'])          # Antes no estaban las cajas.
        self.al_cierre('2026-12-10', 3)
        r = self.ver('mes/')
        self.assertEqual((r.context['mes'], r.context['en_curso'], [x for x, _ in r.context['meses']]), ('2026-12', True, ['2026-12', '2026-11']))
        self.assertContains(r, 'El mes todavía no está completo')
        self.assertContains(self.ver_mes('2026-10'), 'No hay datos para ese mes.')

    def test_mes_vacio_sin_saldo_y_sin_categoria(self):
        self.mov('2026-10-01', -5, None, concepto=None)
        self.mov('2026-12-02', -5, 'Otros')
        r = self.ver_mes()
        self.assertEqual(r.context['categorias']['tarjetas'][0]['importe']['exacto'], '$ 0,00')
        c = self.ver_mes('2026-10').context['categorias']
        self.assertEqual((c['detalle'][0]['nombre'], c['detalle'][0]['enlaces']), ('Sin categoría', []))
        self.assertEqual(c['saldo'][0]['valores'][0]['texto'], '—')

    def test_una_devolucion_suelta_no_es_un_ingreso(self):
        self.mov('2026-11-01', 30, 'Sueldos')
        self.mov('2026-11-02', -5, 'Cobranza Facturas')
        self.mov('2026-10-01', -9, 'Rubro propio')
        self.mov('2026-11-03', 2, 'Rubro propio')                  # Sin una regla, va del lado de toda su historia.
        self.mov('2026-11-04', -40, 'Préstamos')
        self.mov('2026-11-05', 100, 'Prestamo')
        c = self.ver_mes().context['categorias']
        nombres = [[f['nombre'] for f in b['filas']] for b in c['bloques']]
        self.assertEqual((nombres[0][1:], sorted(nombres[1])), (['Cobranza Facturas'], sorted([c['detalle'][0]['nombre'], 'Rubro propio', 'Sueldos'])))
        self.assertEqual([t['importe']['exacto'] for t in c['tarjetas']][2:], ['$ 87,00', '$ 27,00'])

    def test_banco_y_caja_con_el_mismo_nombre(self):
        self.al_cierre('2026-10-31', 0)
        self.al_cierre('2026-11-30', 100)
        self.mov('2026-11-01', 100, 'Otros', cuenta='GALICIA 1')
        self.mov('2026-11-01', -100, 'Otros', cuenta='GALICIA 1', solapa='Caja_movimientos')
        for fecha, saldo in (('2026-10-31', '300'), ('2026-11-15', '200')):
            self.carga('Cierres_caja', cuenta='GALICIA 1', fecha=fecha, saldo=saldo)
        r = self.ver_mes()
        c = r.context['categorias']
        self.assertEqual((len(c['detalle'][0]['filas']), c['no_cierran'], c['cierra'], c['calculados']), (2, [], True, []))
        # Sin contar la caja en el mes, su saldo sale de los mismos movimientos: no prueba nada.
        m.Carga.objects.filter(solapa='Cierres_caja', datos__fecha='2026-11-15').delete()
        self.assertContains(self.ver_mes(), 'Sin cierre contado este mes: GALICIA 1')
        r = self.ver_mes()
        self.assertContains(r, 'explican los saldos de los bancos. Las cajas de este mes no se pueden controlar')
        self.assertNotContains(r, 'Este mes cierra')
        self.assertFalse(r.context['categorias']['cierra'])

    def test_un_banco_que_quedo_antes_del_mes_no_cierra(self):
        self.historia()
        self.assertTrue(self.ver_mes().context['categorias']['cierra'])
        self.carga('Banco_saldos', banco='MACRO', cuenta='9', fecha='2026-10-20', saldo='70')   # Ni un dato en noviembre: 70 al empezar y al terminar.
        r = self.ver_mes()
        self.assertEqual((r.context['categorias']['cierra'], [d for _, d in r.context['categorias']['cortos']]), (False, [date(2026, 10, 20)]))
        self.assertNotContains(r, 'Este mes cierra')

    def test_no_dice_que_cierra_con_algo_sin_controlar(self):
        self.historia()
        self.assertTrue(self.ver_mes().context['categorias']['cierra'])
        self.mov('2026-11-05', 100, 'Otros', cuenta='Un banco nuevo')
        r = self.ver_mes()
        self.assertNotContains(r, 'Este mes cierra')
        self.assertContains(r, 'no se pueden controlar: Un banco nuevo')
        self.assertContains(r, 'Cada cuenta cierra por su lado, pero el total no')

    def test_quien_tiene_categorias_y_tambien_vende_online(self):
        self.historia()
        self.venta(date(2026, 11, 4), 150)
        r = self.ver_mes()
        self.assertEqual(r.context['categorias']['tarjetas'][0]['importe']['exacto'], '$ 1.380,00')
        self.assertContains(r, 'Ventas por canal')

    def test_los_enlaces_llevan_a_los_mismos_movimientos(self):
        for n in range(10):
            self.mov('2026-11-05', -10 - n, 'Gastos & varios')
        self.mov('2026-10-01', -1, 'Gastos & varios')
        self.mov('2026-12-01', -1, 'Gastos & varios')
        d = self.ver_mes().context['categorias']['detalle'][0]
        self.assertEqual((d['cantidad'], len(d['filas']), d['hay_mas']), (10, 8, True))
        e = d['enlaces'][0]
        r = self.client.post('/c/a/busqueda/', {k: e[k] for k in ('tabla', 'texto', 'desde', 'hasta')}, follow=True)
        self.assertEqual(r.context['pagina'].paginator.count, 10)
        self.assertNotIn('Gastos', r.redirect_chain[0][0])
        self.assertNotContains(self.ver_mes(), 'texto=')

    def test_quien_vende_online_ve_lo_de_siempre(self):
        r = self.ver('mes/', 'b')
        self.assertNotIn('categorias', r.context)

    # --- Pases entre cuentas propias que el banco no nombra

    def egresos_e_ingresos(self):
        c = self.ver_mes().context['categorias']
        return [t['importe']['exacto'] for t in c['tarjetas'][:2]]

    def test_el_numero_de_otra_cuenta_propia_es_un_pase(self):
        self.mov('2026-11-05', -900, 'Proveedores MP y Logist.', 'BANCO 489-000111/2', 'TRANSFERENCI 204890002223')
        self.mov('2026-11-05', 900, 'Cobranza Facturas', 'BANCO 489-000222/3', 'TRANSFERENCI 204890001112')
        self.mov('2026-11-06', 40, 'Cobranza Facturas', 'BANCO 489-000222/3', 'TRANSFERENCI 204890009999')  # De otro.
        self.mov('2026-11-07', -15, 'Impuestos', 'BANCO 489-000111/2', 'IMP. TRANSFERENCI 204890002223')  # Tiene su propio nombre.
        self.mov('2026-11-08', -60, 'Proveedores MP y Logist.', 'BANCO 489-000111/2', 'FACTURA 204890002223')  # Del otro lado no llegó nada.
        self.assertEqual(self.egresos_e_ingresos(), ['$ 40,00', '-$ 75,00'])

    def test_el_pase_ya_encontrado_no_se_lleva_otra_cobranza(self):
        self.mov('2026-11-05', -900, 'Proveedores MP y Logist.', 'BANCO 489-000111/2', 'TRANSFERENCI 204890002223')
        self.mov('2026-11-06', 900, 'Cobranza Facturas', 'BANCO 489-000222/3', 'credito')      # La otra punta, al día siguiente y sin nombre.
        self.mov('2026-11-05', 900, 'Cobranza Facturas', 'MACRO 2', 'un cliente')
        self.assertEqual(self.egresos_e_ingresos(), ['$ 900,00', '$ 0,00'])

    def test_con_dos_iguales_del_otro_lado_es_el_que_nombra_la_cuenta(self):
        self.mov('2026-11-05', -900, 'Proveedores MP y Logist.', 'BANCO 489-000111/2', 'TRANSFERENCI 204890002223')
        self.mov('2026-11-05', 900, 'Cobranza Facturas', 'BANCO 489-000222/3', 'un cliente')
        self.mov('2026-11-06', 900, 'Cobranza Facturas', 'BANCO 489-000222/3', 'TRANSFERENCI 204890001112')
        self.assertEqual([d['concepto'] for d in datos(self.a, 'Banco_movimientos') if d['categoria'] == 'Cobranza Facturas'], ['un cliente'])

    def test_un_pase_del_banco_con_dos_candidatos_no_se_adivina(self):
        self.mov('2026-11-05', -900, 'Transferencia Interna', 'GALICIA 1', 'a cuenta propia')
        self.mov('2026-11-06', 900, 'Cobranza Facturas', 'BANCO 3', 'credito')
        self.mov('2026-11-05', 900, 'Cobranza Facturas', 'MACRO 2', 'un cliente')
        self.assertEqual(self.egresos_e_ingresos()[0], '$ 1.800,00')

    def test_un_solo_lado_que_dice_que_es_un_pase(self):
        self.mov('2026-11-05', -900, 'Transferencia Interna', 'GALICIA 1', 'a cuenta propia')
        self.mov('2026-11-05', 900, 'Cobranza Facturas', 'MACRO 2', 'credito')
        self.assertEqual(self.egresos_e_ingresos(), ['$ 0,00', '$ 0,00'])
        self.mov('2026-11-05', 900, 'Cobranza Facturas', 'MACRO 2', 'otro credito')  # Dos iguales: no se adivina.
        self.assertEqual(self.egresos_e_ingresos(), ['$ 1.800,00', '$ 0,00'])

    def test_iguales_sin_que_nadie_diga_que_es_un_pase(self):
        self.mov('2026-11-05', -900, 'Proveedores MP y Logist.', 'GALICIA 1')
        self.mov('2026-11-05', 900, 'Cobranza Facturas', 'MACRO 2')
        self.assertEqual(self.egresos_e_ingresos(), ['$ 900,00', '-$ 900,00'])

    def gasto(self, dia, importe, cuenta='otra', categoria='Comida', tipo='gasto', **otros):
        return m.Gasto.objects.create(cliente=m.Cliente.objects.get(codigo='a'), dia=dia, importe=importe, cuenta=cuenta, tipo=tipo, categoria=categoria, concepto='Almuerzo', moneda='ARS', envio=uuid4(), **otros)

    def test_lo_cargado_a_mano_suma_una_vez_y_el_saldo_cierra(self):
        self.historia()
        self.gasto('2026-11-10', 25)
        self.gasto('2026-11-10', 300, cuenta='ARS banco:GALICIA 1', categoria='Sueldos')  # Ya vino con el banco.
        self.gasto('2026-11-11', 60, cuenta='ARS efectivo', categoria='Sueldos')
        self.gasto('2026-11-12', 40, cuenta='ARS efectivo', tipo='pase', hacia='ARS banco:GALICIA 1', categoria='')
        r = self.ver_mes()
        c = r.context['categorias']
        self.assertEqual(self.filas(r, c['bloques'][1]['filas']), [('Prestamo', ['-$ 400,00']), ('Sueldos', ['-$ 330,00']), ('Comida', ['-$ 25,00'])])
        self.assertEqual(self.filas(r, c['saldo']), [('Saldo al empezar', ['$ 1.000,00']), ('Ingresos menos egresos', ['$ 625,00']), ('Sin lo cargado a mano', ['$ 85,00']), ('Saldo al terminar', ['$ 1.710,00'])])
        self.assertContains(r, 'Este mes cierra')

    def test_lo_clasificado_vale_en_el_mes(self):
        self.historia()
        self.mov('2026-11-20', -5, 'Otros', concepto='REMIS 12345')
        m.Clasificacion.objects.create(cliente=m.Cliente.objects.get(codigo='a'), clave='REMIS', entra=False, texto='Remis', cuenta='Viajes')
        self.assertIn(('Viajes', ['-$ 5,00']), self.filas(None, self.ver_mes().context['categorias']['bloques'][1]['filas']))
        self.gasto('2026-11-21', 6, categoria='Otros')
        m.Clasificacion.objects.create(cliente=m.Cliente.objects.get(codigo='a'), clave='ALMUERZO', entra=False, texto='Almuerzo', cuenta='Viajes')
        self.assertIn(('Viajes', ['-$ 11,00']), self.filas(None, self.ver_mes().context['categorias']['bloques'][1]['filas']))

    def test_un_gasto_no_tapa_un_movimiento_del_banco(self):
        self.historia()
        self.mov('2026-11-20', -90, 'Comida')
        self.gasto('2026-11-20', 90, tipo='ingreso', categoria='Comida')
        c = self.ver_mes().context['categorias']
        self.assertEqual(next(d['cantidad'] for d in c['detalle'] if d['nombre'] == 'Comida'), 2)

    def test_un_mes_con_solo_gastos_se_puede_ver(self):
        self.historia()
        self.gasto('2026-12-05', 500)
        r = self.ver_mes('2026-12')
        self.assertEqual(self.filas(r, r.context['categorias']['bloques'][1]['filas'])[0], ('Comida', ['—', '-$ 500,00']))
        self.assertEqual(self.client.get('/c/a/mes/').context['mes'], '2026-11')  # Abre en el último con bancos.
