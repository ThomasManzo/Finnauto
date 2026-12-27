"""Cierres de caja y descubiertos desde la planilla. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
import gzip
from datetime import datetime
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from openpyxl import Workbook

from datos import models as m
from datos.adaptadores.planilla_excel import CIERRES, DESCUBIERTOS, buscar_copia
from datos.bancos import acuerdos_por_vencer, cuentas_propias
from datos.pruebas.test_bancos import CAJA, SALDOS, BancosPrueba, dia, fila
from datos.pruebas.test_inicio import HOY

SALDOS_COL = ['Fecha', 'Banco', 'Empresa', 'Cuenta / Nro', 'Saldo (caja real, sin cheques)', 'Origen', 'Observaciones']
DEUDA_COL = ['Banco', 'Empresa', 'Linea / Producto', 'Capital Original', 'Capital Vigente', 'Observaciones']


def cierre(n, saldo, caja='Caja A', origen='Manual', notas='Contado'):
    d = dia(n)
    return [datetime(d.year, d.month, d.day), caja, 'A', None, saldo, origen, notas]


def linea(banco, importe, producto='Descubierto'):
    return [banco, 'A', producto, importe, 5, 'Secreto de otra columna']


class PlanillaPrueba(BancosPrueba):
    def copia(self, cierres=(), lineas=(), dias=0, hora='0900', confirmar=(), saldos_col=SALDOS_COL, sin=(), cliente='Comercio A'):
        libro = Workbook()
        libro.active.title = 'Cash'
        libro.active.append(['Otra solapa privada'])
        for solapa, filas in (('Saldos Bancarios', [saldos_col, *cierres]), ('Deuda Bancaria', [['A) Lineas de Credito'], DEUDA_COL, *lineas])):
            if solapa not in sin:
                hoja = libro.create_sheet(solapa)
                for f in filas:
                    hoja.append(f)
        libro.save(self.carpeta / f'{cliente} - Cash Flow {dia(dias)} {hora}.xlsx')
        return self.traer_planilla(confirmar) if cliente == 'Comercio A' else None

    def traer_planilla(self, confirmar=(), carpeta=None):
        self.salida = StringIO()
        call_command('importar_planilla', cliente='a', carpeta=str(carpeta or self.carpeta), confirmar_bajas=list(confirmar), stdout=self.salida)
        return [m.Corrida.objects.filter(cliente=self.a, fuente=n).order_by('-pk').first() for n in (CIERRES, DESCUBIERTOS)]

    def guardado(self, solapa):
        return [(d.get('fecha'), d['cuenta'], d.get('saldo') or d.get('importe')) for d in
                m.Carga.objects.filter(cliente=self.a, solapa=solapa).order_by('fecha', 'datos__cuenta').values_list('datos', flat=True)]

    def test_alta_repeticion_correccion_y_baja(self):
        c, d = self.copia([cierre(-5, 100.5), cierre(-2, -80), cierre(-2, 300, 'Caja AA')], [linea('GALICIA', 1000)])
        self.assertEqual((c.estado, c.nuevas, d.estado, d.nuevas), ('ok', 3, 'ok', 1), (c.mensaje, d.mensaje))
        self.assertEqual(self.guardado(CIERRES), [(str(dia(-5)), 'Caja A', '100.5'), (str(dia(-2)), 'Caja A', '-80'), (str(dia(-2)), 'Caja AA', '300')])
        c, d = self.traer_planilla()
        self.assertEqual((c.repetidas, d.repetidas, c.nuevas, c.bajas), (3, 1, 0, 0))
        c, d = self.copia([cierre(-5, 100.5), cierre(-2, -90)], [linea('GALICIA', 1500)], hora='1000')
        self.assertEqual((c.actualizadas, c.repetidas, c.bajas, d.actualizadas), (1, 1, 1, 1))

    def test_manda_la_copia_mas_nueva(self):
        self.copia([cierre(-1, 1)], hora='0900')
        self.copia([cierre(-1, 2)], hora='1100')
        c, _ = self.copia([cierre(-1, 3)], hora='1000')  # Se guardó después, pero es de antes.
        self.assertEqual(self.guardado(CIERRES)[0][2], '2')
        for nombre in ('Comercio A - Cash Flow 2026-12-30 0900 (1)', 'Comercio A - Cash Flow 2026-99-30 0900', 'Comercio 2026-12-30'):
            (self.carpeta / f'{nombre}.xlsx').touch()
        self.assertEqual(buscar_copia(self.a, self.carpeta)[0], HOY)

    def test_dos_copias_distintas_de_la_misma_hora_frenan(self):
        self.copia([cierre(-1, 1)], hora='0900')
        nombre = next(self.carpeta.glob('*.xlsx')).name
        otra = self.carpeta / 'Vieja'
        otra.mkdir()
        (otra / nombre).write_bytes((self.carpeta / nombre).read_bytes())
        self.traer_planilla()                                     # La misma en dos carpetas: no molesta.
        self.copia([cierre(-1, 2)], hora='1000')
        distinta = next(self.carpeta.glob('* 1000.xlsx'))
        (otra / distinta.name).write_bytes((self.carpeta / nombre).read_bytes())
        with self.assertRaisesMessage(CommandError, 'copias distintas'):
            self.traer_planilla()
        self.assertEqual(self.guardado(CIERRES)[0][2], '2')
        self.assertEqual(m.Corrida.objects.filter(fuente=CIERRES).latest('pk').estado, 'fallo')

    def test_solo_las_cajas_y_avisa_si_hay_un_banco_a_mano(self):
        c, _ = self.copia([cierre(-1, 10), cierre(-1, 20, 'GALICIA', 'Extracto GALICIA'), cierre(-1, 30, 'BBVA'), [None] * 7])
        self.assertEqual((c.estado, c.leidas), ('ok', 1))
        self.assertIn('puestos a mano en la planilla: 1.', c.mensaje)
        r = self.client.get('/estado/')
        self.assertContains(r, 'puestos a mano en la planilla: 1.')

    def test_un_renglon_a_medio_cargar_frena_su_lista_y_deja_lo_anterior(self):
        self.copia([cierre(-3, 10)], [linea('GALICIA', 1000)], -1)
        roto = cierre(-1, None)
        for malo in (roto, [None, *cierre(-1, 5)[1:]], cierre(-1, '#REF!')):
            c, d = self.copia([cierre(-3, 10), malo], [linea('GALICIA', 2000)])
            self.assertEqual((c.estado, d.estado), ('fallo', 'ok'))
            self.assertIn('Filas inválidas en el Excel: 3.', c.mensaje)
        self.assertEqual(self.guardado(CIERRES), [(str(dia(-3)), 'Caja A', '10')])
        c, _ = self.copia([cierre(-1, 5), cierre(-1, 6)])  # Dos cierres de la misma caja el mismo día.
        self.assertEqual(c.estado, 'fallo')
        self.assertContains(self.client.get('/estado/'), 'Falló la importación de Cierres de caja')

    def test_solapa_o_columna_que_falta(self):
        c, d = self.copia([cierre(-1, 5)], [linea('GALICIA', 1)], sin=('Saldos Bancarios',))
        self.assertEqual((c.estado, d.estado), ('fallo', 'ok'))
        self.assertIn('Saldos Bancarios', c.mensaje)
        c, _ = self.copia([cierre(-1, 5)], saldos_col=['Dia', *SALDOS_COL[1:]])
        self.assertEqual(c.estado, 'fallo')
        self.assertIn('Falta alguna columna', c.mensaje)

    def test_descubiertos_solo_de_las_lineas_y_con_importe(self):
        lineas = [linea('GALICIA', 1000.25), linea('GALICIA', 500, 'Cuenta corriente (descubierto)'), linea('MACRO', None), linea('BBVA', 0), linea('NACION', 900, 'Préstamo'),
                  [None] * 6, ['B) Cronograma'], DEUDA_COL, linea('NACION', 7000)]
        _, d = self.copia(lineas=lineas)
        self.assertEqual((d.estado, sorted(x[2] for x in self.guardado(DESCUBIERTOS))), ('ok', ['1000.25', '500']), d.mensaje)
        self.assertEqual([d for d in acuerdos_por_vencer(self.a, HOY, 30)], [])
        for malo in ('mil', -5):
            _, d = self.copia(lineas=[linea('GALICIA', 1000), linea('MACRO', malo)])
            self.assertEqual(d.estado, 'fallo')

    def test_freno_y_confirmacion(self):
        muchos = [cierre(-n, n) for n in range(1, 8)]
        self.copia(muchos, [linea('GALICIA', 1), linea('MACRO', 2), linea('NACION', 3)], -1)
        c, d = self.copia(muchos[:4], [linea('GALICIA', 1)])
        self.assertEqual((c.estado, d.estado), ('fallo', 'fallo'))
        self.assertIn('Las bajas superan el límite', c.mensaje)
        self.assertEqual(self.copia([], [])[0].estado, 'fallo')
        c, d = self.copia(muchos[:4], [linea('GALICIA', 1)], confirmar=(CIERRES, DESCUBIERTOS))
        self.assertEqual((c.estado, c.bajas, d.estado, d.bajas), ('ok', 3, 'ok', 2))

    def test_no_pisa_lo_cargado_a_mano_sin_confirmar(self):
        libro = Workbook()
        libro.active.title = CIERRES
        libro.active.append(['cuenta', 'fecha', 'saldo', 'notas'])
        libro.active.append(['Caja A', cierre(-3, 0)[0], 77, None])
        libro.save(self.carpeta / 'cargas.xlsx')
        call_command('importar_cargas', cliente='a', archivo=str(self.carpeta / 'cargas.xlsx'), stdout=StringIO(), stderr=StringIO())
        self.assertEqual(self.guardado(CIERRES), [(str(dia(-3)), 'Caja A', '77')])
        c, _ = self.copia([cierre(-3, 10)])
        self.assertEqual(c.estado, 'fallo')
        self.assertIn('a mano', c.mensaje)
        self.assertEqual(self.guardado(CIERRES)[0][2], '77')
        self.assertEqual(self.copia([cierre(-3, 10)], confirmar=(CIERRES,))[0].estado, 'ok')
        self.assertEqual(self.traer_planilla()[0].estado, 'ok')  # Desde ahí manda la planilla.

    def test_se_guarda_solo_el_recorte_y_se_puede_repetir(self):
        self.copia([cierre(-1, 10), cierre(-1, 20, 'GALICIA', 'Extracto GALICIA')], [linea('GALICIA', 1000)])
        self.traer_planilla()
        textos = [gzip.decompress(o.contenido).decode() for o in m.Original.objects.filter(cliente=self.a)]
        self.assertEqual(len(textos), 2)  # Traerlo dos veces no lo guarda dos veces.
        for t in textos:
            for ajeno in ('Secreto', 'privada', 'Extracto'):
                self.assertNotIn(ajeno, t)
        salida = StringIO()
        call_command('verificar_integridad', cliente='a', stdout=salida, stderr=salida)
        self.assertIn('carga / Cierres_caja: 1 coinciden', salida.getvalue())
        self.assertIn('carga / Descubiertos: 1 coinciden', salida.getvalue())

    def test_saldo_de_la_caja_y_descubierto(self):
        self.bancos([fila(SALDOS, -1, saldo=-400)])
        self.cajas([fila(CAJA, -3, importe=5), fila(CAJA, -1, importe=-30)])
        self.copia([cierre(-2, 100)], [linea('GALICIA', 1000)])
        cuentas, sueltos = cuentas_propias(self.a, HOY)
        self.assertEqual(sueltos, [])
        caja, banco = next(c for c in cuentas if c['caja']), next(c for c in cuentas if not c['caja'])
        self.assertEqual((caja['saldos'][dia(-1)], banco['descubierto']), (70, 1000))

    def test_pantallas(self):
        self.copia([cierre(-1, 10)], [linea('GALICIA', 1000)])
        r = self.client.get('/estado/')
        bloque = next(b for b in r.context['panel'] if b['cliente']['codigo'] == 'a')
        planilla = next(f for f in bloque['fuentes'] if f.nombre == 'Planilla')
        self.assertEqual((planilla.color, planilla.hasta, [a.ultimo_dato for a in planilla.archivos], bloque['manuales']), ('verde', HOY, [dia(-1), HOY], []))
        self.copia([cierre(-1, 12)], [linea('GALICIA', 1000)], hora='1000')
        self.assertContains(self.client.get('/c/a/tablas/cierres-caja/'), 'Caja A')
        self.assertContains(self.client.get('/c/a/historial/'), 'Se corrigió')

    def test_sin_copia(self):
        """Queda anotado: si no, Conexiones seguiría en verde con lo de ayer."""
        self.copia([cierre(-1, 10)], [linea('GALICIA', 1000)], cliente='Comercio B')
        for carpeta in (None, self.carpeta / 'no-existe'):
            with self.assertRaises(CommandError):
                self.traer_planilla(carpeta=carpeta)
        self.assertEqual(list(m.Corrida.objects.filter(cliente=self.a).values_list('estado', flat=True)), ['fallo'] * 4)
        self.assertFalse(m.Carga.objects.filter(solapa__in=(CIERRES, DESCUBIERTOS)).exists())
        self.assertContains(self.client.get('/estado/'), 'Falló la importación de Cierres de caja')

    def test_no_vuelve_a_una_copia_de_mas_temprano(self):
        self.copia([cierre(-1, 2)], [linea('GALICIA', 1000)], hora='1100')
        next(self.carpeta.glob('*1100.xlsx')).unlink()
        c, _ = self.copia([cierre(-1, 1)], [linea('GALICIA', 1000)], hora='0900')
        self.assertEqual((c.estado, c.mensaje, self.guardado(CIERRES)[0][2]), ('fallo', 'La foto es más vieja que la última guardada.', '2'))

    def test_renglones_que_no_se_entienden(self):
        """Se rechazan de a uno, antes de sumar."""
        for malo in ([*cierre(-1, 5)[:1], None, *cierre(-1, 5)[2:]], cierre(-1, 5, '#REF!')):
            c, _ = self.copia([cierre(-3, 10), malo], [linea('GALICIA', 1)])
            self.assertEqual((c.estado, c.rechazadas), ('fallo', 1), c.mensaje)
        for malo in (linea('GALICIA', -5), linea('#REF!', 5), linea(None, 5)):
            _, d = self.copia([cierre(-3, 10)], [linea('GALICIA', 1000), malo])
            self.assertEqual((d.estado, d.rechazadas), ('fallo', 1), d.mensaje)
        _, d = self.copia([cierre(-3, 10)], [linea('GALICIA', 1000), DEUDA_COL, linea('NACION', 7000)])  # Falta el «B)» del cronograma.
        self.assertEqual((d.estado, self.guardado(DESCUBIERTOS)), ('ok', [(None, 'GALICIA', '1000')]), d.mensaje)

    def test_el_excel_de_cargas_no_pisa_la_planilla(self):
        self.copia([cierre(-3, 10)], [linea('GALICIA', 1000)])
        libro = Workbook()
        libro.active.title = CIERRES
        libro.active.append(['cuenta', 'fecha', 'saldo', 'notas'])
        libro.active.append(['Caja A', cierre(-3, 0)[0], 77, None])
        libro.save(self.carpeta / 'cargas.xlsx')
        call_command('importar_cargas', cliente='a', archivo=str(self.carpeta / 'cargas.xlsx'), stdout=StringIO(), stderr=StringIO())
        ultima = m.Corrida.objects.filter(cliente=self.a, fuente=CIERRES).order_by('-pk').first()
        self.assertEqual((ultima.estado, self.guardado(CIERRES)[0][2]), ('fallo', '10'))
        self.assertIn('planilla del cliente', ultima.mensaje)
        # El intento fallido no esconde la Planilla en Conexiones.
        bloque = next(b for b in self.client.get('/estado/').context['panel'] if b['cliente']['codigo'] == 'a')
        self.assertIn('Planilla', [f.nombre for f in bloque['fuentes']])
        self.assertIn(CIERRES, [x['nombre'] for x in bloque['manuales']])

    # --- Avisos de la caja

    def test_vencimiento_del_descubierto(self):
        """La columna es opcional. Avisa desde 30 días antes, y en los últimos 7 como urgente."""
        global DEUDA_COL
        fecha = lambda n: datetime(dia(n).year, dia(n).month, dia(n).day)
        avisos = lambda: [(str(a['titulo']), a['grave']) for a in self.ver().context['avisos'] if 'descubierto' in str(a['titulo'])]
        _, d = self.copia([], [linea('GALICIA', 1000)])
        self.assertEqual((d.estado, avisos()), ('ok', []))
        original = DEUDA_COL
        try:
            DEUDA_COL = [*original, 'Fecha Vto. Final']
            _, d = self.copia([], [[*linea('GALICIA', 1000), fecha(31)], [*linea('MACRO', 500), fecha(30)], [*linea('MACRO', 70, 'Descubierto 2'), fecha(60)], linea('BBVA', 5)], hora='1000')
            self.assertEqual((d.estado, d.actualizadas, d.nuevas), ('ok', 1, 3), d.mensaje)
            # Cada acuerdo avisa lo suyo: lo que vence en 60 días no se suma a lo que vence en 30.
            self.assertEqual(avisos(), [('Vence el descubierto de Macro: <span class="plata">$ 500,00</span>', False)])
            self.assertContains(self.ver(), 'Es en 30 días, el 21 de enero.')
            self.copia([], [[*linea('MACRO', 500), fecha(7)], [*linea('GALICIA', 1000), fecha(-1)]], hora='1100', confirmar=[DESCUBIERTOS])
            self.assertEqual([(t.split(' de ')[0], g) for t, g in avisos()], [('Venció el descubierto', True), ('Vence el descubierto', True)])
            self.assertContains(self.ver('tablas/descubiertos/'), dia(7).strftime('%d/%m/%Y'))
            _, d = self.copia([], [[*linea('MACRO', 500), 'a confirmar']], hora='1200', confirmar=[DESCUBIERTOS])
            self.assertEqual((d.estado, avisos()), ('ok', []))
            # El mismo producto con dos vencimientos: se suman para el límite, no para el aviso. Renovar uno no es una baja.
            _, d = self.copia([], [[*linea('MACRO', 500), fecha(5)], [*linea('MACRO', 70), fecha(20)], [*linea('MACRO', 30), fecha(20)]], hora='1300')
            self.assertEqual((d.estado, d.actualizadas, d.nuevas), ('ok', 1, 1), d.mensaje)
            self.assertEqual([a[2] for a in acuerdos_por_vencer(self.a, HOY, 30)], [500, 100])
            _, d = self.copia([], [[*linea('MACRO', 500), fecha(300)], [*linea('MACRO', 100), fecha(20)]], hora='1400')
            self.assertEqual((d.estado, d.actualizadas, d.bajas), ('ok', 1, 0), d.mensaje)
        finally:
            DEUDA_COL = original
