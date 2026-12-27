"""Bancos, cajas en efectivo y «Lo que viene» con Tango. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from openpyxl import Workbook

from datos import models as m
from datos.adaptadores.bancos_excel import LISTAS, buscar_fotos
from datos.bancos import cuentas_propias, nombre_banco
from datos.cuentas import COBRAR, PAGAR, PROPIOS, TERCEROS
from datos.inicio import cajas
from datos.pruebas.test_inicio import HOY
from datos.pruebas.test_tango import TangoPrueba as Base

SALDOS, BANCO, CAJA, *_ = LISTAS


def dia(n):
    return HOY + timedelta(days=n)


def fila(lista, n=0, **datos):
    """Una fila con todas las columnas; `n` son los días desde hoy."""
    base = dict(fecha=datetime(HOY.year, HOY.month, HOY.day) + timedelta(days=n), banco='GALICIA', empresa='A', saldo=1000, notas=None, tipo='Ingreso', categoria='Otros',
                concepto='Movimiento inventado', importe=100, medio='Transferencia', referencia='R1', estado='Real', cuenta_tango='Venta', leyenda='Ejemplo',
                cuenta={SALDOS: '111', BANCO: 'GALICIA 111', CAJA: 'Caja A'}[lista])
    base.update(datos)
    return [base[c] for c in LISTAS[lista][2]]


class BancosPrueba(Base):
    def foto_de(self, archivo, solapas, dias=0, confirmar=(), encabezados=None):
        libro = Workbook()
        libro.remove(libro.active)
        for lista, filas in solapas.items():
            hoja = libro.create_sheet(LISTAS[lista][1])
            hoja.append(encabezados or list(LISTAS[lista][2].values()))
            for f in filas:
                hoja.append(f)
        libro.save(self.carpeta / f'para_pegar_{archivo}_{dia(dias)}.xlsx')
        return self.traer(confirmar)

    def traer(self, confirmar=()):
        self.salida = StringIO()
        call_command('importar_bancos', cliente='a', carpeta=str(self.carpeta), confirmar_bajas=list(confirmar), stdout=self.salida)
        return {n: m.Corrida.objects.filter(cliente=self.a, fuente=n).order_by('-pk').first() for n in LISTAS}

    def bancos(self, saldos, movimientos=(), dias=0, **otros):
        return self.foto_de('bancos', {SALDOS: saldos, BANCO: movimientos or [fila(BANCO)]}, dias, **otros)

    def cajas(self, movimientos, dias=0, **otros):
        return self.foto_de('cajas', {CAJA: movimientos}, dias, **otros)

    def cierre(self, n, saldo, cuenta='Caja A'):
        return self.carga('Cierres_caja', cuenta=cuenta, fecha=str(dia(n)), saldo=str(saldo))

    def en_caja(self, *casos):
        r = self.client.get('/c/a/caja/', {'si': casos})
        self.assertEqual(r.status_code, 200)
        return r

    # --- Importar

    def test_alta_repeticion_correccion_baja_y_vuelta(self):
        movs = [fila(BANCO, -3), fila(BANCO, -3), fila(BANCO, -2, importe=-50.25)]
        c = self.bancos([fila(SALDOS, -3), fila(SALDOS, -2, saldo=950)], movs, -2)
        self.assertEqual([(c[n].estado, c[n].nuevas) for n in (SALDOS, BANCO)], [('ok', 2), ('ok', 3)])  # Dos iguales el mismo día son dos.
        self.assertIsNone(c[CAJA])
        self.assertEqual([(x.nuevas, x.repetidas, x.bajas) for x in list(self.traer().values())[:2]], [(0, 2, 0), (0, 3, 0)])
        c = self.bancos([fila(SALDOS, -3), fila(SALDOS, -2, saldo=940), fila(SALDOS, -1)], movs[1:], -1)
        self.assertEqual((c[SALDOS].nuevas, c[SALDOS].actualizadas, c[BANCO].bajas), (1, 1, 1))
        c = self.bancos([fila(SALDOS, -3), fila(SALDOS, -2, saldo=940), fila(SALDOS, -1)], movs)
        self.assertEqual((c[BANCO].nuevas, c[BANCO].actualizadas), (0, 1))
        self.assertEqual(m.Carga.objects.filter(solapa=BANCO).count(), 3)
        self.comprobar()

    def test_verificacion_con_cajas_y_encuentra_un_cambio(self):
        self.bancos([fila(SALDOS)])
        self.cajas([fila(CAJA), fila(CAJA, leyenda='Otra', referencia='R2')])
        self.comprobar()
        c = m.Carga.objects.filter(solapa=CAJA).first()
        m.Carga.objects.filter(pk=c.pk).update(datos=dict(c.datos, importe='7'))
        self.comprobar(False)

    def test_frenos(self):
        self.bancos([fila(SALDOS)], [fila(BANCO, referencia=str(n)) for n in range(40)], -1)
        for filas, dias, texto in (([], 0, 'vac'), ([fila(BANCO, referencia=str(n)) for n in range(20)], 0, 'bajas'), ([fila(BANCO)], 2, 'futura')):
            c = self.foto_de('bancos', {SALDOS: [fila(SALDOS)], BANCO: filas}, dias)[BANCO]
            self.assertEqual(c.estado, 'fallo', texto)
            self.assertEqual(m.Carga.objects.filter(solapa=BANCO).count(), 40)
            (self.carpeta / f'para_pegar_bancos_{dia(dias)}.xlsx').unlink()
        (self.carpeta / f'para_pegar_bancos_{dia(-1)}.xlsx').unlink()
        self.assertEqual(self.bancos([fila(SALDOS)], dias=-2)[BANCO].estado, 'fallo')   # Más vieja que la guardada.
        c = self.foto_de('bancos', {SALDOS: [fila(SALDOS)], BANCO: [fila(BANCO)]}, confirmar=[BANCO])[BANCO]
        self.assertEqual((c.estado, m.Carga.objects.filter(solapa=BANCO).count()), ('ok', 1))
        self.comprobar()

    def test_las_cajas_aceptan_mas_correcciones(self):
        filas = [fila(CAJA, referencia=str(n)) for n in range(100)]
        self.cajas(filas, -1)
        self.assertEqual(self.cajas(filas[60:])[CAJA].bajas, 60)

    def test_archivos_malos_no_cambian_nada(self):
        self.bancos([fila(SALDOS)], dias=-1)
        columnas = list(LISTAS[SALDOS][2].values())
        for solapas, otros in (({SALDOS: [fila(SALDOS, saldo='#REF!')]}, {}), ({SALDOS: [fila(SALDOS, saldo=None)]}, {}), ({SALDOS: [fila(SALDOS, fecha=None)]}, {}),
                               ({SALDOS: [fila(SALDOS), fila(SALDOS, saldo=5)]}, {}),        # Dos saldos distintos del mismo día: no se adivina.
                               ({SALDOS: [fila(SALDOS)]}, dict(encabezados=columnas[:-2] + ['Otra', 'Nada']))):
            c = self.foto_de('bancos', solapas, **otros)
            self.assertEqual((c[SALDOS].estado, c[BANCO].estado), ('fallo', 'fallo'))        # Falta la solapa Movimientos.
            self.assertNotIn('Movimiento inventado', c[SALDOS].mensaje)
        self.assertEqual(self.bancos([fila(SALDOS)], [fila(BANCO, estado='Proyectado')])[BANCO].estado, 'fallo')
        (self.carpeta / f'para_pegar_bancos_{HOY}.xlsx').write_bytes(b'roto')
        self.assertEqual({c.estado for n, c in self.traer().items() if c}, {'fallo'})
        self.assertEqual(m.Carga.objects.get(solapa=SALDOS).datos['saldo'], '1000')

    def test_busca_la_ultima_e_ignora_lo_demas(self):
        for nombre in ('para_pegar_bancos_2026-12-20', 'para_pegar_bancos_2026-12-21', 'Copia de para_pegar_bancos_2026-12-22', '~$para_pegar_bancos_2026-12-22',
                       'para_pegar_bancos_2026-13-40', 'para_pegar_bancos_2026-12-22 (1)'):
            (self.carpeta / f'{nombre}.xlsx').write_bytes(b'')
        self.assertEqual({k: v[1].stem for k, v in buscar_fotos(self.carpeta).items()}, dict.fromkeys((SALDOS, BANCO), 'para_pegar_bancos_2026-12-21'))
        for f in self.carpeta.iterdir():
            f.unlink()
        with self.assertRaises(CommandError):
            self.traer()

    # --- Saldos

    def test_saldo_de_caja(self):
        self.cajas([fila(CAJA, -9, importe=5000), fila(CAJA, -5, importe=700), fila(CAJA, -4, importe=-30), fila(CAJA, -1, importe=2.5), fila(CAJA, 3, importe=9999)])
        sin, _ = cuentas_propias(self.a, HOY)
        self.assertEqual(sin[0]['saldos'], {})
        self.assertContains(self.ver(), 'Falta el saldo de Caja A')
        self.cierre(-5, 100)      # Lo del día del cierre ya está adentro.
        caja, = cuentas_propias(self.a, HOY)[0]
        self.assertEqual(caja['saldos'], {dia(-5): 100, dia(-4): 70, dia(-1): Decimal('72.5')})
        self.cierre(-2, 60)       # Un cierre nuevo manda desde su día; lo de antes no cambia.
        caja, = cuentas_propias(self.a, HOY)[0]
        self.assertEqual(caja['saldos'], {dia(-5): 100, dia(-4): 70, dia(-2): 60, dia(-1): Decimal('62.5')})
        self.cierre(2, 1)         # Un cierre con fecha futura no cuenta.
        self.assertEqual(cuentas_propias(self.a, HOY)[0][0]['saldos'][dia(-1)], Decimal('62.5'))
        self.assertContains(self.ver(), 'desde el cierre del 20/12')

    def test_cada_caja_por_separado(self):
        self.cajas([fila(CAJA, -1, importe=5), fila(CAJA, -1, cuenta='Caja B', importe=7)])
        self.cierre(-3, 100, 'CAJA  a')
        a, b = cuentas_propias(self.a, HOY)[0]
        self.assertEqual((a['saldos'][dia(-1)], b['saldos']), (105, {}))
        g, = cajas(self.a, HOY)
        self.assertEqual((g['total'], g['faltan'], [c['nombre'] for c in g['cuentas']]), (105, ['Caja B'], ['Caja A']))
        self.cierre(-1, -200, 'Caja B')   # Con las dos, van en un solo renglón.
        g, = cajas(self.a, HOY)
        self.assertEqual((g['total'], [(c['nombre'], c['valor'], c['partes']) for c in g['cuentas']]),
                         (-95, [('Cajas en efectivo', '-$ 95,00', [('Caja A', '$ 105,00'), ('Caja B', '-$ 200,00')])]))
        self.assertContains(self.ver(), 'Se miran juntas')

    def test_suma_todo_y_avisa_lo_viejo_y_el_descubierto(self):
        self.bancos([fila(SALDOS, 0, saldo=-300), fila(SALDOS, -20, banco='BBVA', cuenta='7', saldo=50), fila(SALDOS, -40, banco='NACION', cuenta='8', saldo=1)])
        self.cierre(-1, 1000)
        for cuenta, importe in (('Galicia', 500), ('bbva 7', 0), ('Nación', 3), ('Otro banco', 9)):
            self.carga('Descubiertos', cuenta=cuenta, importe=str(importe))
        g, = cajas(self.a, HOY)
        self.assertEqual((g['total'], g['sueltos']), (751, ['Otro banco']))
        self.assertEqual([(c['nombre'], c['vieja'], c['limite'] and c['limite']['texto']) for c in g['cuentas']],
                         [('BBVA', True, '$ 50,00'), ('Galicia', False, '$ 200,00'), ('Nación', True, '$ 4,00'), ('Caja A', False, None)])
        r = self.ver()
        self.assertContains(r, 'Hasta el límite del descubierto quedan')
        self.assertContains(r, 'Hay un descubierto cargado para Otro banco')
        self.assertContains(self.en_caja(), 'El saldo de Nación es del 12/11/2026')
        m.Carga.objects.filter(solapa='Descubiertos', datos__cuenta='Galicia').update(datos=dict(cuenta='Galicia', importe='250'))
        self.assertContains(self.ver(), 'Pasado del descubierto por')

    def test_dos_cuentas_del_mismo_banco(self):
        self.bancos([fila(SALDOS, cuenta='7'), fila(SALDOS, cuenta='8', saldo=1)])
        self.carga('Descubiertos', cuenta='Galicia', importe='5')   # No dice cuál de las dos: no se adivina.
        g, = cajas(self.a, HOY)
        self.assertEqual(([c['nombre'] for c in g['cuentas']], g['sueltos'], g['total']), (['Galicia 7', 'Galicia 8'], ['Galicia'], 1001))
        self.assertEqual([nombre_banco(b) for b in ('BBVA', 'NACION', 'CORRIENTES', 'Banco  del Sol')], ['BBVA', 'Nación', 'Corrientes', 'Banco del Sol'])

    # --- Lo que viene

    def llenar(self):
        self.bancos([fila(SALDOS, saldo=1000)])
        self.foto(COBRAR, [self.fila(COBRAR, 1, -5, 400), self.fila(COBRAR, 2, 3, 200), self.fila(COBRAR, 3, 20, 70), self.fila(COBRAR, 4, 40, 5), self.fila(COBRAR, 5, -400, 88)])
        self.foto(PAGAR, [self.fila(PAGAR, 1, -50, 900), self.fila(PAGAR, 2, -1, 100), self.fila(PAGAR, 3, 10, 30), self.fila(PAGAR, 4, 5, -77)])
        self.foto(TERCEROS, [self.fila(TERCEROS, 1, 4, 60), self.fila(TERCEROS, 2, -1, 999)])
        self.foto(PROPIOS, [self.fila(PROPIOS, 1, 0, 11), self.fila(PROPIOS, 2, -3, 999)])

    def test_caja_futura_contra_una_cuenta_a_mano(self):
        self.llenar()
        r = self.en_caja()
        # Entra 200 + 70 + 60; sale 900 + 100 + 30 + 11. Lo vencido a cobrar y lo que «Cuentas» manda a revisar no entra.
        self.assertEqual([r.context[k]['exacto'] for k in ('saldo', 'entra', 'sale', 'queda')], ['$ 1.000,00', '$ 330,00', '-$ 1.041,00', '$ 289,00'])
        self.assertEqual((r.context['justo']['exacto'], r.context['justo']['fecha']), ('-$ 11,00', HOY))
        self.assertEqual({a['titulo']: [f['texto'] for f in a['filas']] for a in r.context['afuera']},
                         {'Ya venció y no se sabe cuándo entra': ['$ 400,00'], 'Es después del 21 de enero': ['$ 5,00']})
        self.assertContains(r, '2 comprobantes vencidos')
        self.assertContains(r, 'No están: sueldos, impuestos, cuotas de préstamos.')
        self.assertNotContains(r, 'Si se sigue vendiendo')
        # Los mismos números que «Cuentas».
        c = self.ver('cuentas/').context
        self.assertEqual((c['cobrar']['exacto'], c['pagar']['exacto'], c['terceros']['exacto'], c['propios']['exacto']), ('$ 675,00', '$ 1.030,00', '$ 60,00', '$ 11,00'))

    def test_y_si(self):
        self.llenar()
        self.assertEqual([c['codigo'] for c in self.en_caja().context['casos']], ['clientes', 'vencido'])
        r = self.en_caja('clientes')      # Los 70 del día 20 pasan al 35: quedan afuera. El cheque no se mueve.
        self.assertEqual((r.context['entra']['exacto'], r.context['queda']['exacto']), ('$ 260,00', '$ 219,00'))
        r = self.en_caja('vencido')
        self.assertEqual((r.context['queda']['exacto'], r.context['justo']['exacto']), ('$ 689,00', '-$ 11,00'))
        self.assertNotIn('Ya venció y no se sabe cuándo entra', [a['titulo'] for a in r.context['afuera']])
        self.assertEqual(self.en_caja('clientes', 'vencido').context['queda']['exacto'], '$ 619,00')

    def test_avisa_listas_que_faltan_y_viejas(self):
        self.bancos([fila(SALDOS)])
        self.foto(COBRAR, [self.fila(COBRAR, 1)], -3)
        r = self.en_caja()
        self.assertContains(r, 'No llegó de Tango: comprobantes a pagar, cheques de terceros, cheques propios')
        self.assertContains(r, 'La lista de comprobantes a cobrar es del 19/12/2026')

    def test_varios_avisos_van_en_un_solo_recuadro(self):
        self.bancos([fila(SALDOS)])
        r = self.en_caja()
        self.assertEqual(r.context['ojo'], [])
        self.assertNotContains(r, 'class="ojo"')
        self.foto(COBRAR, [self.fila(COBRAR, 1)])
        r = self.en_caja()
        self.assertEqual(len(r.context['ojo']), 1)
        self.assertNotContains(r, 'class="ojo"')
        self.bancos([fila(SALDOS), fila(SALDOS, -30, banco='BBVA', cuenta='7')])
        r = self.en_caja()
        self.assertEqual(len(r.context['ojo']), 2)
        self.assertContains(r, 'Hay 2 avisos sobre los datos')
        self.assertContains(r, 'El saldo de BBVA es del 22/11/2026')

    def test_inicio_avisa_el_dia_que_falta_plata(self):
        self.bancos([fila(SALDOS, saldo=100)])
        falta = lambda: [(str(a['titulo']), a['lineas'][0]) for a in self.ver().context['avisos'] if 'Falta plata' in str(a['titulo'])]
        self.foto(PAGAR, [self.fila(PAGAR, 1, 9, 100)])
        self.assertEqual(falta(), [])                      # Queda en cero: alcanza.
        self.foto(PAGAR, [self.fila(PAGAR, 1, 9, 130)])
        self.foto(COBRAR, [self.fila(COBRAR, 1, 12, 500)])
        self.assertEqual(falta(), [('Falta plata en los próximos 30 días: <span class="plata">-$ 30,00</span>', 'Es el día más justo, el 31 de diciembre, en 9 días, con lo que ya se sabe. No cuenta ventas nuevas.')])
        self.assertIn('Falta plata', str(self.ver().context['avisos'][0]['titulo']))
        self.assertEqual(self.en_caja().context['justo']['exacto'], '-$ 30,00')

    def test_un_banco_que_entra_por_dos_caminos(self):
        def planilla(numero, *saldos):
            for dia, saldo in saldos:
                self.carga('Banco_saldos', banco='GALICIA', cuenta=numero, fecha=str(dia), saldo=str(saldo))
        ayer = HOY - timedelta(days=1)
        def caja():
            g, = self.ver().context['cajas']
            return g['total'], [c['nombre'] for c in g['cuentas']], g['dobles']
        g = self.cuenta(identificador='galicia')
        self.saldo(g, ayer, 100)
        self.saldo(g, HOY, 130)
        planilla('1234-5', (ayer, 100))
        self.assertEqual(caja(), (130, ['Galicia'], []))                         # Los saldos coinciden: es la misma, con el dato más nuevo.
        m.Carga.objects.update(datos=dict(banco='GALICIA', cuenta='1234-5', fecha=str(ayer), saldo='90'))
        self.assertEqual(caja(), (220, ['Galicia', 'Galicia'], ['Galicia']))     # No se sabe: se suman las dos y se avisa.
        self.assertContains(self.ver(), 'entra por dos caminos')
        self.assertContains(self.ver('caja/'), 'está sumada dos veces')
        m.Cuenta.objects.filter(pk=g.pk).update(identificador='galicia-0012345')
        self.assertEqual(caja(), (130, ['Galicia'], []))                         # El número lo dice, aunque un saldo no coincida.

    def test_cuatro_cifras_iguales_sin_un_dia_para_comparar(self):
        self.saldo(self.cuenta(identificador='galicia-1111234'), HOY, 100)
        ayer = HOY - timedelta(days=1)
        self.carga('Banco_saldos', banco='GALICIA', cuenta='1234', fecha=str(ayer), saldo='40')
        r = self.ver()
        self.assertContains(r, '$ 140,00')
        self.assertContains(r, 'Galicia')
        self.carga('Banco_saldos', banco='GALICIA', cuenta='1234', fecha=str(HOY), saldo='100')
        self.assertContains(self.ver(), '$ 100,00')               # Un día con el mismo saldo: ahora sí es la misma.

    def test_dos_cuentas_con_las_mismas_ultimas_cifras(self):
        ayer = HOY - timedelta(days=1)
        una, otra = self.cuenta(identificador='galicia-1111234'), self.cuenta(identificador='galicia-2221234')
        self.saldo(una, HOY, 100)
        self.saldo(otra, HOY, 40)
        self.carga('Banco_saldos', banco='GALICIA', cuenta='1234', fecha=str(ayer), saldo='100')
        g, = self.ver().context['cajas']
        self.assertEqual((g['total'], len(g['cuentas']), g['dobles']), (240, 3, ['Galicia', 'Galicia']))   # No se sabe cuál es: no desaparece ninguna.
        self.saldo(una, ayer, 100)
        self.saldo(otra, ayer, 35)
        g, = self.ver().context['cajas']
        self.assertEqual((g['total'], len(g['cuentas']), g['dobles']), (140, 2, ['Galicia']))             # Los saldos dicen cuál.

    def test_stock_en_el_menu(self):
        self.assertContains(self.ver(), '>Stock</a>')
        self.foto(COBRAR, [self.fila(COBRAR, 1)])
        self.assertNotContains(self.ver(), '>Stock</a>')
        self.assertNotContains(self.ver('stock/'), '>Stock</a>')   # Entrar por la dirección no lo hace aparecer.
        self.carga('Productos', sku='A1', producto='Taza')
        self.assertContains(self.ver(), '>Stock</a>')

    def test_sin_saldo_no_arma_la_caja(self):
        self.foto(COBRAR, [self.fila(COBRAR, 1)])
        r = self.en_caja()
        self.assertContains(r, 'Falta el saldo en pesos')
        self.assertContains(r, 'Ver lo que falta cobrar y pagar en Tango')

    # --- Pantallas

    def test_inicio_sin_ventas_online(self):
        self.llenar()
        for consulta in ('', '?primero=ventas', '?primero=pagos'):
            r = self.ver(consulta)
            self.assertNotContains(r, 'Publicidad')
            self.assertNotContains(r, 'Mercadería en camino')
            self.assertNotContains(r, 'Ventas menos comisiones')
        self.assertContains(self.ver('', 'b'), 'Publicidad')
        self.venta(dia(-1), 10)
        self.assertContains(self.ver(), 'Publicidad')

    def test_conexiones(self):
        panel = lambda: {f.nombre: f for f in self.client.get('/estado/').context['panel'][0]['fuentes']}
        self.bancos([fila(SALDOS), fila(SALDOS, -20, banco='BBVA', cuenta='7')])
        self.cajas([fila(CAJA)])
        p = panel()
        self.assertEqual((p['Bancos'].color, p['Bancos'].motivo, p['Cajas'].color), ('amarillo', 'BBVA llega al 02/12/2026', 'verde'))
        self.assertEqual([a.nombre for a in p['Bancos'].archivos], ['Saldos de BBVA', 'Saldos de Galicia', 'Movimientos'])
        self.assertContains(self.ver(), 'BBVA llega al 02/12/2026')
        self.bancos([], [fila(BANCO)])
        self.assertEqual(panel()['Bancos'].color, 'rojo')
        self.assertIn('Falló la importación de Saldos', panel()['Bancos'].motivo)
        self.assertContains(self.client.get('/estado/'), 'Se muestra lo último bueno')

    def test_tablas_historial_y_otro_cliente(self):
        ajeno = [self.ver(p, 'b').content for p in ('', 'caja/', 'tablas/', 'historial/')]
        self.assertNotContains(self.ver('tablas/'), 'Bancos y cajas')
        self.assertNotContains(self.ver('tablas/'), 'Cierres de caja')
        self.bancos([fila(SALDOS, -1)], [fila(BANCO, -1), fila(BANCO, -1, referencia='R2')], -1)
        self.bancos([fila(SALDOS, -1, saldo=9)], [fila(BANCO, -1)])
        self.cierre(-1, 10)
        r = self.ver('tablas/')
        for texto in ('Saldos de los bancos', 'Movimientos de los bancos', 'Cierres de caja'):
            self.assertContains(r, texto)
        self.assertNotContains(r, 'Movimientos de las cajas')
        self.assertContains(self.ver('tablas/banco-movimientos/'), 'Movimiento inventado')
        r = self.ver('historial/')
        self.assertContains(r, 'GALICIA · 111')
        self.assertContains(r, 'GALICIA 111 · Movimiento inventado')
        import re
        limpio = lambda t: re.sub(rb'name="csrfmiddlewaretoken" value="[^"]*"|nonce-?[^ >]*', b'', t)
        self.assertEqual([limpio(x) for x in ajeno], [limpio(self.ver(p, 'b').content) for p in ('', 'caja/', 'tablas/', 'historial/')])
        self.assertEqual(self.client.get('/c/b/tablas/banco-saldos/').context['filas'], [])
        self.usuario.user_permissions.clear()
        self.assertEqual(self.client.get('/c/a/tablas/banco-saldos/').status_code, 404)
