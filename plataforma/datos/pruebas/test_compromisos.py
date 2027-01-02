"""Cuotas de préstamos, impuestos y sueldos en «Lo que viene». Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date, datetime

from django.utils import timezone
from openpyxl import Workbook

from datos import models as m
from datos.adaptadores.bancos_excel import LISTAS
from datos.caja_futura import proyectar, reunir
from datos.compromisos import CUOTAS, IMPUESTOS, con_fecha, dia_habitual, estimar, hay_listas, meses_completos, para_la_caja
from datos.pruebas import test_bancos, test_tango
from datos.pruebas.test_bancos import SALDOS, dia, fila as fila_banco
from datos.pruebas.test_inicio import HOY

SUELDOS, FISCO = 'Sueldos y Jornales', 'Impuestos'


def cuota(n, importe=100, **otros):
    d = dict(banco='BANCO INVENTADO', empresa='A', linea='Préstamo 1', cuota=n + 100, vencimiento=datetime.combine(dia(n), datetime.min.time()),
             capital=importe, interes=0, estado='Pendiente', debito_automatico='No', notas='Ejemplo')
    d.update(otros)
    return [d[c] for c in LISTAS[CUOTAS][2]]


def impuesto(n, importe=100, **otros):
    d = dict(impuesto='Tasa inventada', empresa='A', periodo='11/2026', vencimiento=datetime.combine(dia(n), datetime.min.time()), importe=importe,
             estado='Pendiente', cuota=None, debito_automatico='No', notas=None)
    d.update(otros)
    return [d[c] for c in LISTAS[IMPUESTOS][2]]


class CompromisosPrueba(test_tango.TangoPrueba):
    foto_de, traer, bancos, en_caja = (getattr(test_bancos.BancosPrueba, n) for n in ('foto_de', 'traer', 'bancos', 'en_caja'))

    def cuotas(self, filas, dias=0, **otros):
        return self.foto_de('deuda', {CUOTAS: filas}, dias, **otros)[CUOTAS]

    def impuestos(self, filas, dias=0, **otros):
        return self.foto_de('impuestos', {IMPUESTOS: filas}, dias, **otros)[IMPUESTOS]

    def salio(self, fecha, importe, categoria=SUELDOS):
        return self.carga('Banco_movimientos', fecha=fecha, cuenta='G', importe=str(-importe), categoria=categoria, concepto='x')

    def historia(self, categoria=SUELDOS, **meses):
        """Desde agosto: el primer movimiento marca desde cuándo hay datos. El 1 de diciembre cierra noviembre."""
        self.salio('2026-08-01', 0, 'Otros')
        self.salio('2026-12-01', 0, 'Otros')
        for mes, importes in dict(dict(m08={5: 100}, m09={5: 120}, m10={5: 90}, m11={5: 110}), **meses).items():
            for d, importe in importes.items():
                self.salio(f'2026-{mes[1:]}-{d:02d}', importe, categoria)

    def estimado(self, hasta=30, listados=(), hoy=HOY):
        eventos, explicacion = estimar(self.a, hoy, date.fromordinal(hoy.toordinal() + hasta), listados)
        return [(e['tipo'], str(e['fecha']), -e['importe']) for e in eventos], explicacion

    # --- Las listas

    def test_alta_repeticion_pago_baja_y_freno(self):
        c = self.cuotas([cuota(-5), cuota(5), cuota(5)], -3)
        self.assertEqual((c.estado, c.nuevas), ('ok', 3))
        self.assertEqual(self.cuotas([cuota(-5), cuota(5), cuota(5)], -2).repetidas, 3)
        c = self.cuotas([cuota(-5, estado='Pagado'), cuota(5)], -1)
        self.assertEqual((c.actualizadas, c.bajas), (1, 1))
        self.comprobar()
        c = self.impuestos([impuesto(n) for n in range(40)], -2)
        self.assertEqual((c.estado, c.nuevas), ('ok', 40))
        c = self.impuestos([impuesto(n) for n in range(20)], -1)
        self.assertEqual((c.estado, m.Carga.objects.filter(solapa=IMPUESTOS).count()), ('fallo', 40))
        self.assertEqual(self.impuestos([impuesto(n) for n in range(20)], -1, confirmar=[IMPUESTOS]).bajas, 20)
        self.comprobar()
        f = m.Carga.objects.filter(solapa=IMPUESTOS).first()
        m.Carga.objects.filter(pk=f.pk).update(datos=dict(f.datos, importe='7'))
        self.comprobar(False)

    def test_archivos_malos(self):
        for filas in ([cuota(1, capital=None, interes=None)], [cuota(1, capital='#REF!')], [cuota(1, vencimiento=None)], [cuota(1, estado=None)]):
            self.assertEqual(self.cuotas(filas).estado, 'fallo')
        for filas in ([impuesto(1, None)], [impuesto(1, vencimiento='pronto')]):
            self.assertEqual(self.impuestos(filas).estado, 'fallo')
        self.assertEqual(self.cuotas([cuota(1, capital=None, interes=5)]).estado, 'ok')   # Solo interés: hay préstamos con gracia.
        self.assertEqual(self.cuotas([]).estado, 'fallo')      # Había cuotas y la lista vino vacía.
        self.assertEqual(m.Carga.objects.filter(solapa=CUOTAS).count(), 1)
        libro = Workbook()
        libro.active.title = 'Lineas'
        libro.save(self.carpeta / f'para_pegar_deuda_{HOY}.xlsx')
        self.assertEqual(self.traer()[CUOTAS].mensaje, 'Falta la solapa «Cronograma».')

    def test_un_mes_esta_completo_cuando_llegan_bancos_y_cajas(self):
        self.historia()
        self.carga('Caja_movimientos', fecha='2026-08-01', cuenta='Caja', importe='1', categoria='Otros', concepto='x')
        self.carga('Caja_movimientos', fecha='2026-11-12', cuenta='Caja', importe='1', categoria='Otros', concepto='x')
        self.assertEqual(self.estimado()[1][0]['meses'], 3)       # Las cajas cortan en noviembre: vale hasta octubre.
        m.Corrida.objects.create(cliente=self.a, fuente='Caja_movimientos', inicio=timezone.now(), fin=timezone.now(), estado='ok', parametros={'foto': '2026-12-21'})
        self.assertEqual(self.estimado()[1][0]['meses'], 4)       # Si la lista es de ayer, no hubo más movimientos: está completa.

    # --- La caja

    def test_contra_una_cuenta_a_mano(self):
        self.bancos([fila_banco(SALDOS, saldo=1000)])
        self.cuotas([cuota(-60, 7), cuota(-1, 8), cuota(-2, 1, banco='OTRO'), cuota(-3, 999, estado='Pagado'), cuota(0, 40, interes=2), cuota(30, 50), cuota(31, 5000), cuota(400, 5000)])
        self.impuestos([impuesto(-1, 30), impuesto(4, 200), impuesto(40, 9000)])
        r = self.en_caja()
        # Sale 42 hoy, 50 el último día y 200 de impuestos. Lo vencido queda aparte.
        self.assertEqual([r.context[k]['exacto'] for k in ('sale', 'queda')], ['-$ 292,00', '$ 708,00'])
        afuera = {a['titulo']: [(f['quien'], f['concepto'], f['texto']) for f in a['filas']] for a in r.context['afuera']}
        self.assertEqual(afuera, {
            'Figura vencido y sin pagar': [('Tasa inventada', '1 vencimiento', '$ 30,00'), ('Banco Inventado', '2 cuotas', '$ 15,00'), ('OTRO', '1 cuota', '$ 1,00')],
            'Es después del 21 de enero': [('Préstamos', 'cuotas', '$ 10.000,00'), ('Impuestos', 'vencimientos', '$ 9.000,00')]})
        self.assertEqual([c['codigo'] for c in r.context['casos']], ['bancos', 'impago'])
        for texto in ('Los que ya vencieron no se restan', 'No está lo de sueldos</strong>: hacen falta tres meses', 'según la lista del 22/12/2026'):
            self.assertContains(r, texto)
        self.assertNotContains(r, 'salvo que estén cargados')
        r = self.en_caja('bancos')
        self.assertEqual(r.context['sale']['exacto'], '-$ 200,00')
        self.assertIn('Cuotas que no se pagan en esta prueba', [a['titulo'] for a in r.context['afuera']])
        self.assertContains(r, '$ 92,00')
        r = self.en_caja('impago')
        self.assertEqual((r.context['sale']['exacto'], self.primera(r)), ('-$ 338,00', {'Impuestos': '230', 'Préstamos': '58'}))
        self.assertContains(r, 'value="impago" checked')
        self.assertEqual(self.en_caja('impago', 'bancos').context['sale']['exacto'], '-$ 246,00')

    def test_probar_un_cambio_con_cuotas_e_impuestos_vencidos(self):
        """Lo vencido con bancos e impuestos guarda sus fechas; lo vencido con proveedores, sus nombres. «¿Y si…?» las confundía y se caía."""
        self.bancos([fila_banco(SALDOS, saldo=1000)])
        self.cuotas([cuota(-60, 7), cuota(3, 40), cuota(5, 60, banco='OTRO')])
        self.impuestos([impuesto(-1, 30), impuesto(4, 200)])
        for fijas in ((), ('impago',), ('bancos', 'impago'), ('probable',)):
            r = self.en_caja(*fijas)
            for g in r.context['a_pagar']:
                for f in g['filas']:
                    for cuando in ('7', 'no'):
                        r = self.client.post('/c/a/caja/probar/', dict(que='pago', quien=f['clave'], cuando=cuando, si=fijas), follow=True)
                        self.assertEqual((r.status_code, len(r.context['cambios'])), (200, 1))
        r = self.client.post('/c/a/caja/probar/', dict(que='pago', quien=self.elegir('Tasa inventada'), cuando='no'), follow=True)
        self.assertEqual(r.context['queda']['exacto'], '$ 900,00')  # 1.000 menos las dos cuotas.

    def elegir(self, quien):
        return next(f['clave'] for g in self.en_caja().context['a_pagar'] for f in g['filas'] if f['quien'] == quien)

    def primera(self, r):
        """Los egresos de la primera semana, por tipo."""
        return {h['nombre']: h['valores'][0] for h in r.context['renglones'][1]['hijos'] if h['valores'][0] != '—'}

    def estimados(self, r):
        return {h['nombre'] for h in r.context['renglones'][1]['hijos'] if h['estimado']}

    def test_lo_estimado_se_ve_y_se_explica(self):
        self.bancos([fila_banco(SALDOS, saldo=1000)])
        m.Carga.objects.filter(solapa='Banco_movimientos').delete()
        self.historia()
        self.historia(FISCO)
        r = self.en_caja()
        self.assertEqual(r.context['sale']['exacto'], '-$ 210,00')     # 105 de cada uno: el medio entre 100 y 110.
        self.assertEqual(self.estimados(r), {'Sueldos', 'Impuestos'})
        self.assertContains(r, 'Sueldos <span class="chip">estimado</span>')
        self.assertContains(r, 'últimos 4; el más bajo fue de <span class="plata">$ 90,00</span> y el más alto, de <span class="plata">$ 120,00</span>')
        self.assertContains(r, 'No llegó la lista de cuotas de préstamos')
        self.assertContains(r, 'solo está lo estimado')

    # --- La estimación

    def test_meses_completos_y_dia_habitual(self):
        d = date
        self.assertEqual(meses_completos(d(2026, 9, 2), d(2026, 12, 20), HOY), [d(2026, 11, 1), d(2026, 10, 1)])
        self.assertEqual(meses_completos(d(2026, 9, 1), d(2026, 11, 28), HOY), [d(2026, 10, 1), d(2026, 9, 1)])   # A noviembre le faltan días.
        self.assertEqual(len(meses_completos(d(2025, 1, 1), d(2026, 12, 20), HOY)), 6)
        self.assertEqual(meses_completos(None, None, HOY), [])
        self.assertEqual(dia_habitual({d(2026, 10, 3): 40, d(2026, 10, 7): 10, d(2026, 10, 20): 50, d(2026, 11, 9): 1}, [d(2026, 10, 1), d(2026, 11, 1)]), 8)

    def test_sueldos(self):
        self.historia()
        self.assertEqual(self.estimado()[0], [('sueldos', '2027-01-05', 105)])
        self.salio('2026-12-05', 130)       # El de diciembre ya se dio por terminado: no cambia nada.
        self.assertEqual(self.estimado()[0], [('sueldos', '2027-01-05', 105)])
        self.salio('2026-12-22', 25)        # Pagado diez días antes de enero: es parte del de enero.
        self.assertEqual(self.estimado()[0], [('sueldos', '2027-01-05', 80)])
        self.salio('2026-12-22', 100)
        self.assertEqual(self.estimado()[0], [])

    def test_atraso_del_mes_en_curso(self):
        self.historia()
        self.salio('2026-12-04', 30)
        en = lambda d: [e for e in self.estimado(2, hoy=date(2026, 12, d))[0]]
        self.assertEqual(en(8), [('sueldos', '2026-12-08', 75)])      # Falta una parte y pasaron tres días.
        self.assertEqual(en(10), [('sueldos', '2026-12-10', 75)])
        self.assertEqual(en(11), [])

    def test_aguinaldo(self):
        self.historia()
        agui = lambda d: [e for e in self.estimado(10, hoy=date(2026, 12, d))[0] if e[1] == '2026-12-18']
        self.assertEqual(agui(12), [('sueldos', '2026-12-18', 52.5)])
        self.salio('2026-12-14', 50)
        self.assertEqual(agui(15), [('sueldos', '2026-12-18', 2.5)])
        self.assertEqual(agui(19), [])
        self.carga('Deudas', fecha='2026-12-10', acreedor='Personal', concepto='Aguinaldo diciembre', moneda='ARS', importe='40', vencimiento='2026-12-18', pagada=False)
        self.assertEqual(agui(15), [])

    def test_lo_cargado_a_mano_manda(self):
        self.historia()
        d = self.carga('Deudas', fecha='2026-12-31', acreedor='Personal', concepto='Sueldos diciembre', moneda='ARS', importe='140', vencimiento='2027-01-04', pagada=False)
        self.assertEqual(self.estimado()[0], [])
        d.delete()
        g = self.carga('Gastos_fijos', concepto='Sueldos', moneda='ARS', importe_mensual='140', desde='2026-01-01', hasta='2026-11-30')
        self.assertEqual(len(self.estimado()[0]), 1)       # Ese gasto fijo ya terminó.
        m.Carga.objects.filter(pk=g.pk).update(datos=dict(g.datos, hasta=None))
        self.assertEqual(self.estimado()[0], [])

    def test_no_resta_dos_veces_un_impuesto(self):
        self.historia(FISCO)
        lista = lambda *f: [dict(tipo='impuestos', quien='Tasa', concepto='x', fecha=date.fromisoformat(d), importe=-i, impago=p, vencimientos=[(date.fromisoformat(d), i)]) for d, i, p in f]
        self.assertEqual(self.estimado(listados=lista(('2027-01-20', 60, False), ('2026-12-22', 5, True), ('2027-02-10', 9, False)))[0], [('impuestos', '2027-01-05', 45)])
        self.assertEqual(self.estimado(listados=lista(('2027-01-20', 200, False)))[0], [])

    def test_un_impuesto_cargado_en_los_dos_lados_se_descuenta_una_vez(self):
        self.historia(FISCO, m08={20: 100}, m09={20: 100}, m10={20: 100}, m11={20: 100})
        lista = lambda dia, importe=40: [dict(tipo='impuestos', quien='IVA', concepto='11/2026', fecha=date.fromisoformat(dia), importe=-importe)]
        self.assertEqual(self.estimado(listados=lista('2027-01-20'))[0], [('impuestos', '2026-12-22', 100), ('impuestos', '2027-01-20', 60)])
        a_mano = self.carga('Deudas', fecha='2026-12-10', acreedor='Iva', concepto='diciembre', moneda='ARS', importe='40', vencimiento='2027-01-18', pagada=False)
        self.assertEqual(self.estimado(listados=lista('2027-01-20'))[0][1], ('impuestos', '2027-01-20', 60))
        m.Carga.objects.filter(pk=a_mano.pk).update(datos=dict(a_mano.datos, vencimiento='2027-01-05'))   # Con otra fecha es otro pago: valen los dos.
        self.assertEqual(self.estimado(listados=lista('2027-01-20'))[0][1], ('impuestos', '2027-01-20', 20))

    def test_pagar_lo_vencido_no_suma_dos_veces_lo_del_mes(self):
        self.historia(FISCO, m08={24: 100}, m09={24: 100}, m10={24: 100}, m11={24: 100})
        self.impuestos([impuesto(-2, 60), impuesto(-60, 7)])      # Uno de diciembre y otro de octubre.
        self.carga('Banco_saldos', fecha=str(HOY), banco='GALICIA', cuenta='1', empresa='A', saldo='1000')
        m.Carga.objects.filter(solapa='Banco_saldos').update(fecha=HOY)
        r = reunir(self.a, HOY)
        sale = lambda *casos: -sum(d['sale'] for d in proyectar(r['grupo']['total'], r['eventos'], r['tasa'], date(2026, 12, 22), casos)[0])
        self.assertEqual((sale(), sale('impago')), (100, 107))    # 100 de diciembre, y al pagar lo vencido solo se agrega octubre.
        self.impuestos([impuesto(-2, 160)], 0, confirmar=[IMPUESTOS])
        r = reunir(self.a, HOY)
        self.assertEqual((sale(), sale('impago')), (100, 160))

    def test_aguinaldo_pagado_antes_o_a_fin_de_junio(self):
        self.historia()
        self.salio('2026-12-04', 105)
        self.salio('2026-12-10', 52)                              # Antes del 13: es lo que pasa del sueldo.
        self.assertEqual([e for e in self.estimado(10, hoy=date(2026, 12, 12))[0] if e[1] == '2026-12-18'], [('sueldos', '2026-12-18', 0.5)])

    def test_el_aguinaldo_de_junio_no_baja_el_sueldo_de_julio(self):
        self.salio('2026-02-01', 0, 'Otros')
        for mes in range(2, 7):
            self.salio(f'2026-{mes:02d}-05', 100)
        en = lambda d: self.estimado(10, hoy=date(2026, 6, d))[0]
        self.assertEqual(en(28), [('sueldos', '2026-06-30', 50), ('sueldos', '2026-07-05', 100)])
        self.salio('2026-06-29', 50)
        self.assertEqual(en(29), [('sueldos', '2026-07-05', 100)])
        self.salio('2026-06-29', 30)                              # Lo que pasa del aguinaldo ya es de julio.
        self.assertEqual(en(29), [('sueldos', '2026-07-05', 70)])

    def test_un_mes_con_datos_hasta_el_ultimo_dia_esta_entero(self):
        self.assertEqual(meses_completos(date(2026, 9, 1), date(2026, 11, 30), HOY), [date(2026, 11, 1), date(2026, 10, 1), date(2026, 9, 1)])
        self.assertEqual(meses_completos(date(2026, 9, 1), date(2026, 11, 30), date(2026, 11, 30)), [date(2026, 10, 1), date(2026, 9, 1)])

    def test_lo_cargado_a_mano_que_no_reemplaza(self):
        self.historia()
        self.historia(FISCO)
        a_mano = lambda concepto, vence, importe='40', **d: self.carga('Deudas', **dict(dict(fecha='2026-12-31', acreedor='Alguien', concepto=concepto, moneda='ARS', importe=importe, vencimiento=vence, pagada=False), **d))
        gasto = lambda concepto, desde='2026-01-01': self.carga('Gastos_fijos', concepto=concepto, moneda='ARS', importe_mensual='40', desde=desde, hasta=None)
        d = a_mano('Sueldos', None)                               # Sin vencimiento no se resta: tampoco reemplaza.
        self.assertEqual(self.estimado()[0], [('sueldos', '2027-01-05', 105), ('impuestos', '2027-01-05', 105)])
        d.delete()
        g = gasto('Sueldos', desde='2027-03-01')                  # Empieza en marzo: enero se sigue estimando.
        self.assertEqual(len(self.estimado()[0]), 2)
        g.delete()
        a_mano('IVA', '2027-01-20')                               # Es uno de los impuestos: se descuenta y queda el resto.
        self.assertEqual(self.estimado()[0], [('sueldos', '2027-01-05', 105), ('impuestos', '2027-01-05', 65)])
        gasto('Aguinaldo')
        self.assertEqual([e for e in self.estimado(10, hoy=date(2026, 12, 12))[0] if e[1] == '2026-12-18'], [])

    def test_comision_de_un_banco_se_reconoce_por_el_acreedor(self):
        for categoria in ('Comisiones', 'Gastos Bancarios'):
            self.historia(categoria)
        self.carga('Deudas', fecha='2026-12-31', acreedor='Banco Norte', concepto='Comisiones', moneda='ARS', importe='140', vencimiento='2027-01-04', pagada=False)
        self.assertEqual([e[0] for e in self.estimado()[0]], ['comisiones'])

    def test_quien_no_clasifica_no_cambia(self):
        self.salio('2026-12-01', 5, 'Otros')
        self.assertFalse(hay_listas(self.a))
        self.salio('2026-12-01', 5, 'Prestamo')
        self.assertTrue(hay_listas(self.a))

    def test_cuota_con_importe_estimado(self):
        self.cuotas([cuota(5, 100, notas='Importe estimado por tasa')])
        self.assertEqual([(e['concepto'], e['estimado']) for e in con_fecha(self.a, HOY)[0]], [('Préstamo 1, cuota 105, importe estimado', True)])

    def test_con_pocos_meses_no_estima(self):
        self.salio('2026-09-20', 100)
        for f in ('2026-10-05', '2026-11-05', '2026-12-05'):
            self.salio(f, 100)
        eventos, explicacion = self.estimado()
        self.assertEqual((eventos, [e.get('falta') for e in explicacion]), ([], [True, True]))

    # --- Comisiones, gastos bancarios y honorarios

    def test_los_demas_gastos_de_todos_los_meses(self):
        self.historia()
        self.assertEqual([e['nombre'] for e in self.estimado()[1]], ['Sueldos', 'Impuestos de todos los meses'])  # Nunca hubo de los otros: ni se nombran.
        self.salio('2026-11-09', 5, 'Comisiones')
        self.assertEqual([(e['nombre'], e.get('falta')) for e in self.estimado()[1]][2:], [('Comisiones', True)])
        for categoria, por in (('Comisiones', 1), ('Gastos Bancarios', 2), ('Honorarios y Dividendos', 3)):
            self.historia(categoria, m08={12: 100 * por}, m09={12: 120 * por}, m10={12: 90 * por}, m11={12: 110 * por})
        self.salio('2026-12-20', 50, 'Gastos Bancarios')      # Diciembre ya se dio por terminado.
        self.assertEqual(self.estimado()[0], [('sueldos', '2027-01-05', 105), ('comisiones', '2027-01-12', 107.5), ('gastos_bancarios', '2027-01-12', 210), ('honorarios', '2027-01-12', 315)])
        r = self.en_caja_con(5000)
        self.assertEqual(self.estimados(r), {'Sueldos', 'Comisiones', 'Gastos bancarios', 'Honorarios y dividendos'})
        self.assertEqual(r.context['sale']['exacto'], '-$ 737,50')

    def en_caja_con(self, saldo):
        self.carga('Banco_saldos', fecha=str(HOY), banco='GALICIA', cuenta='1', empresa='A', saldo=str(saldo))
        m.Carga.objects.filter(solapa='Banco_saldos').update(fecha=HOY)
        return self.en_caja()

    def test_un_pago_anulado_el_mismo_dia_no_salio(self):
        self.historia('Comisiones')
        self.assertEqual(self.estimado()[0], [('comisiones', '2027-01-05', 105)])
        for _ in range(2):
            self.salio('2026-11-05', 500, 'Comisiones')
        self.salio('2026-11-05', -500, 'Comisiones')
        self.salio('2026-11-05', -110, 'Otros')               # De otra categoría.
        self.salio('2026-11-06', -110, 'Comisiones')          # De otro día: puede ser otra cosa.
        self.assertEqual(self.estimado()[1][2]['maximo'], 610)
        self.salio('2026-11-05', -500, 'Comisiones')
        self.assertEqual(self.estimado()[0], [('comisiones', '2027-01-05', 105)])

    def test_cada_cosa_cargada_a_mano_reemplaza_a_la_suya(self):
        for categoria in ('Comisiones', 'Gastos Bancarios', 'Honorarios y Dividendos'):
            self.historia(categoria)
        tipos = lambda: [e[0] for e in self.estimado()[0]]
        todos = ['comisiones', 'gastos_bancarios', 'honorarios']
        self.assertEqual(tipos(), todos)
        for concepto, saca in (('Comisión bancaria', 'gastos_bancarios'), ('Gastos de los bancos', 'gastos_bancarios'), ('Intereses del descubierto', 'gastos_bancarios'), ('Comisiones de vendedores', 'comisiones'),
                               ('Honorarios contador', 'honorarios'), ('Alquiler', None)):
            g = self.carga('Gastos_fijos', concepto=concepto, moneda='ARS', importe_mensual='140', desde='2026-01-01', hasta=None)
            self.assertEqual(tipos(), [t for t in todos if t != saca], concepto)
            g.delete()

    def test_una_factura_que_ya_llego_no_se_estima_otra_vez(self):
        self.historia('Comisiones', m08={12: 200}, m09={12: 200}, m10={12: 200}, m11={12: 200})
        pago = lambda quien, importe, categoria: self.carga('Caja_movimientos', fecha='2026-08-01', cuenta='C', importe=str(-importe), categoria=categoria, concepto=quien)
        pago('PÉREZ, JUAN · PEREZ', 1, 'Comisiones')
        self.carga('Caja_movimientos', fecha='2026-12-01', cuenta='C', importe='0', categoria='Otros', concepto='x')   # Las cajas también llegan a diciembre.
        pago('Mixto', 9, 'Proveedores')
        pago('Mixto', 1, 'Comisiones')
        factura = lambda n, quien, emitida, importe, vence=20: self.fila(test_tango.PAGAR, n, vence, importe, proveedor=quien, emision=emitida and datetime.fromisoformat(emitida))
        estimado = lambda hoy: [(f, i) for t, f, i in [(e['tipo'], str(e['fecha']), -e['importe']) for e in para_la_caja(self.a, hoy, date.fromordinal(hoy.toordinal() + 30))['eventos']] if t == 'comisiones']
        self.assertEqual(estimado(HOY), [('2027-01-12', 200)])
        self.foto(test_tango.PAGAR, [factura(1, 'Perez Juan', '2026-12-22', 60), factura(2, 'Perez Juan', '2026-12-21', 30), factura(3, 'Mixto', '2026-12-22', 7), factura(4, 'Perez Juan Carlos', '2026-12-22', 5),
                                     factura(5, 'PEREZ JUAN', '2026-11-20', 9, -5)])
        # Lo emitido desde el 22 de diciembre es de enero. Diciembre ya se dio por terminado.
        self.assertEqual(estimado(HOY), [('2027-01-12', 140)])
        # El 14, diciembre sigue abierto: descuenta lo de diciembre aunque venza en enero. Lo de noviembre es de otro mes.
        self.assertEqual(estimado(date(2026, 12, 14)), [('2026-12-14', 170), ('2027-01-12', 140)])
        r = self.en_caja_con(5000)
        self.assertEqual(r.context['sale']['exacto'], '-$ 251,00')     # 60 + 30 + 7 + 5 + 9 en facturas y 140 estimado.
        self.assertContains(r, 'se resta esa factura y se descuenta de lo estimado')
        # Pagarla no cambia de qué mes es: enero sigue igual.
        pago('Perez Juan', 0, 'Comisiones')
        self.foto(test_tango.PAGAR, [factura(9, 'Otro', '2026-12-22', 1)], confirmar=[test_tango.PAGAR + ' A'])
        self.assertEqual(estimado(HOY), [('2027-01-12', 200)])
        p = self.carga('Caja_movimientos', fecha='2026-12-22', cuenta='C', importe='-60', categoria='Comisiones', concepto='Perez Juan')
        self.assertEqual(estimado(HOY), [('2027-01-12', 140)])
        p.delete()
        self.foto(test_tango.PAGAR, [factura(1, 'Perez Juan', None, 60)])     # Sin fecha de emisión, vale la de vencimiento.
        self.assertEqual(estimado(HOY), [('2027-01-12', 140)])

    # --- Lo que figura impago y ya salió

    def debito(self, n, importe, cuenta='BANCO INVENTADO 1', categoria='Prestamo'):
        return self.carga('Banco_movimientos', fecha=str(dia(n)), cuenta=cuenta, importe=str(-importe), categoria=categoria, concepto='x')

    def salieron(self):
        return [(f['concepto'], str(f['fecha']), str(f['debito']['fecha']), f['debito']['importe']) for f in con_fecha(self.a, HOY)[1]]

    def test_cuota_que_ya_salio(self):
        self.cuotas([cuota(-10, 100), cuota(3, 300)])
        d = lambda n: str(dia(n))
        self.assertEqual(self.salieron(), [])
        self.debito(-10, 100, cuenta='OTRO BANCO 1')
        self.debito(-16, 100)                                     # Seis días antes: es de otra cuota.
        self.debito(-9, 100, categoria='Transferencia Interna')
        self.assertEqual(self.salieron(), [])
        x = self.debito(-9, 100, categoria='Otros')               # Con el importe exacto no importa la categoría.
        self.assertEqual(self.salieron(), [('Préstamo 1, cuota 90', d(-10), d(-9), 100)])
        self.debito(-6, -100)                                     # El banco lo devolvió.
        self.assertEqual(self.salieron(), [])
        self.debito(-4, 106)
        self.debito(-4, 104, categoria='Otros')
        self.assertEqual(self.salieron(), [])
        self.debito(-2, 105)                                      # Con recargo.
        self.debito(0, 300)                                       # La que vence dentro de tres días ya salió: no se resta de nuevo.
        self.assertEqual(self.salieron(), [('Préstamo 1, cuota 90', d(-10), d(-2), 105), ('Préstamo 1, cuota 103', d(3), d(0), 300)])
        # Es una pista: mientras la lista no se corrija, las dos se siguen contando.
        self.assertEqual([(e['importe'], e.get('impago', False)) for e in con_fecha(self.a, HOY)[0]], [(-300, False), (-100, True)])

    def test_un_debito_que_no_es_de_la_cuota(self):
        self.cuotas([cuota(-10, 100), cuota(3, 200)])
        self.debito(-9, 100, categoria='Proveedores MP y Logist.')  # Otra cosa, del mismo importe.
        self.debito(-1, 204)                                      # Todavía no venció: no puede llevar recargo.
        self.debito(-8, 103, cuenta='BANCO INVENTADO 1')
        self.debito(-6, -103, cuenta='Banco  Inventado 1')        # Devuelto, con la cuenta escrita distinto.
        self.assertEqual(self.salieron(), [])

    def test_cuota_pagada_en_partes(self):
        self.cuotas([cuota(-10, 100)])
        self.debito(-9, 60)
        self.debito(-8, 41)
        self.assertEqual(self.salieron(), [])
        self.debito(-8, 60)
        self.assertEqual([s[3] for s in self.salieron()], [101])

    def test_cada_debito_paga_una_sola_cuota(self):
        self.cuotas([cuota(-40, 100, estado='Pagado'), cuota(-10, 100), cuota(-9, 100, linea='Préstamo 2')])
        self.debito(-14, 100)                                     # Tarde, pero es el de la que ya figura pagada.
        self.assertEqual(self.salieron(), [])
        self.debito(-8, 100)                                      # Uno para dos: no se sabe de cuál es.
        parecen = con_fecha(self.a, HOY)[1]
        self.assertEqual([(f['concepto'], f['debito']['dudoso']) for f in parecen], [('Préstamo 1, cuota 90', True), ('Préstamo 2, cuota 91', True)])
        self.debito(-8, 100)
        self.assertEqual(len(self.salieron()), 2)

    def test_impuesto_que_ya_salio(self):
        self.impuestos([impuesto(-10, 1234), impuesto(-9, 5000, impuesto='Redonda'), impuesto(-90, 77, impuesto='Vieja')])
        self.debito(-9, 1235, categoria='Impuestos')
        self.debito(-9, 5000, categoria='Impuestos')
        self.debito(-20, 77, categoria='Impuestos')
        self.assertEqual(self.salieron(), [])
        self.debito(-1, 1234, categoria='Proveedores')
        self.assertEqual(self.salieron(), [])
        self.debito(-1, 1234, categoria='Otros')
        self.assertEqual([s[0] for s in self.salieron()], ['11/2026'])

    def test_se_avisa_y_no_se_resta(self):
        self.bancos([fila_banco(SALDOS, saldo=1000)])
        self.cuotas([cuota(-10, 100), cuota(-8, 30), cuota(2, 7)])
        self.debito(-9, 102)
        r = self.en_caja()
        self.assertEqual(r.context['sale']['exacto'], '-$ 7,00')
        self.assertEqual([(a['titulo'], [(f['concepto'], f['texto']) for f in a['filas']]) for a in r.context['afuera']], [
            ('Posible pago detectado. Revisar antes de marcarlo pagado', [('Préstamo 1, cuota 90, del 12/12: hay un débito parecido el 13/12', '$ 102,00')]), ('Figura vencido y sin pagar', [('2 cuotas', '$ 130,00')])])
        self.assertContains(r, '1 vencimiento que figura sin pagar coincide con un débito')
        aviso = next(a for a in self.ver().context['avisos'] if 'sin pagar' in a['titulo'])
        self.assertEqual((aviso['titulo'], aviso['lineas']), ('Posible pago detectado: 1 vencimiento que figura sin pagar', ['Banco Inventado. Revisar antes de marcarlo pagado.']))

    # --- Avisos y pantallas

    def test_listas_viejas_conexiones_tablas_e_historial(self):
        self.bancos([fila_banco(SALDOS)])
        self.assertNotIn('Impuestos', [f.nombre for f in self.client.get('/estado/').context['panel'][0]['fuentes']])
        self.cuotas([cuota(5)], -35)
        self.impuestos([impuesto(5)], -36)
        self.impuestos([impuesto(5, estado='Pagado')], -36)
        r = self.en_caja()
        self.assertContains(r, 'La lista de impuestos es del 16/11/2026')
        self.assertNotContains(r, 'La lista de cuotas de préstamos es del')
        panel = lambda: {f.nombre: (f.color, f.motivo) for f in self.client.get('/estado/').context['panel'][0]['fuentes']}
        self.assertEqual((panel()['Cuotas de préstamos'], panel()['Impuestos']), (('verde', ''), ('amarillo', 'La lista es del 16/11/2026')))
        self.cuotas([])
        self.assertEqual(panel()['Cuotas de préstamos'], ('rojo', 'Falló la importación de Vencimientos'))
        self.assertContains(self.ver('tablas/'), 'Impuestos a pagar')
        self.assertContains(self.ver('tablas/cuotas-prestamos/'), 'BANCO INVENTADO')
        self.assertContains(self.ver('historial/'), 'Tasa inventada · 11/2026')
        self.assertNotContains(self.ver('tablas/', 'b'), 'Impuestos a pagar')
        self.assertIsNone(self.client.get('/c/b/caja/').context.get('otros'))
