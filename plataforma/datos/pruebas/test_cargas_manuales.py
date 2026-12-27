import csv
from datetime import date
from io import StringIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import warnings
from zipfile import ZipFile

from django.core.management import call_command
from django.db import connection, IntegrityError, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from openpyxl import Workbook

from datos import models as m
from datos.adaptadores.cargas_excel import importar_cargas
from datos.cargas import campos, ESQUEMAS, convertir
from datos.estado_bajadas import panel_bajadas
from datos.integridad import LIMITE_BAJAS_EXCEL, PORCENTAJE_BAJAS_EXCEL
from datos.verificacion import verificar


class CargasPrueba(TestCase):
    def setUp(self):
        self.cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.archivo = Path(self.tmp.name) / 'cargas.xlsx'
        self.libro = Workbook()
        self.libro.remove(self.libro.active)

    def hoja(self, nombre, filas, explicacion=False):
        if nombre in self.libro:
            del self.libro[nombre]
        hoja = self.libro.create_sheet(nombre)
        if explicacion:
            hoja.append(['Explicación de ejemplo'])
        columnas = [c for c, _, _ in campos(nombre)]
        hoja.append(columnas)
        for fila in filas:
            hoja.append([fila.get(c) for c in columnas])
        return hoja

    def cargar(self, **opciones):
        self.libro.save(self.archivo)
        self.informes = []
        return {c.fuente: c for c in importar_cargas(self.cliente, self.archivo, informes=self.informes, **opciones)}

    def deuda(self, **cambios):
        return dict(fecha='2026-11-01', acreedor='Ejemplo', concepto='Compra', moneda='ARS',
                    importe=123.45, pagada='No', **cambios)

    def comprobar(self):
        for completo in (False, True):
            bien, lineas = verificar(self.cliente, completo)
            self.assertTrue(bien, '\n'.join(lineas))
            call_command('verificar_integridad', cliente='ejemplo', completo=completo, stdout=StringIO())

    def test_tipos_y_solapa_totalmente_vacia(self):
        for entrada in ('sí', 'SI', 'sÍ', 'Si', True):
            self.assertIs(convertir(entrada, 'b'), True)
        for entrada in ('no', 'NO', 'No', False):
            self.assertIs(convertir(entrada, 'b'), False)
        self.assertIsNone(convertir(' ', 'b'))
        self.assertEqual(convertir(0.1 + 0.2, 'n'), '0.3')
        self.assertEqual(convertir('0.000000123456789', 'n'), '0.000000123456789')
        for entrada in ('NaN', 'Infinity', '1.1234567890123456'):
            with self.assertRaises(ValueError):
                convertir(entrada, 'n')
        self.hoja('Productos', [dict(sku='A', producto='Ejemplo')]); self.cargar()
        del self.libro['Productos']
        self.libro.create_sheet('Productos')
        self.assertEqual(self.cargar()['Productos'].estado, 'fallo')
        self.assertEqual(self.cargar(confirmar=['Productos'])['Productos'].bajas, 1)
        self.comprobar()

    def test_todas_precision_repeticion_y_capital(self):
        for nombre in ESQUEMAS:
            fila = {c: {'t': 'Ejemplo', 'sku': 1001.0, 'n': 0.123456789012345,
                        'b': 'sÍ', 'f': date(2026, 11, 1), 'p': date(2026, 11, 12)}[t]
                    for c, t, requerido in campos(nombre) if requerido}
            self.hoja(nombre, [fila], explicacion=True)
        self.libro.create_sheet('Capital').append(['CONTENIDO PRIVADO INVENTADO'])
        corridas = self.cargar()
        self.assertEqual(m.Carga.objects.count(), len(ESQUEMAS))
        self.assertTrue(all(corridas[n].estado == 'ok' for n in ESQUEMAS))
        self.assertEqual(self.informes, ['Capital: omitida a propósito'])
        self.assertFalse(m.Carga.objects.filter(solapa='Capital').exists())
        self.assertNotIn('CONTENIDO PRIVADO', str(list(m.Corrida.objects.values('mensaje', 'parametros'))))
        producto = m.Carga.objects.get(solapa='Productos')
        self.assertEqual(producto.datos['sku'], '1001')
        self.assertIsNone(producto.datos['activo'])
        self.assertIsNone(producto.fecha)
        self.assertEqual(m.Carga.objects.get(solapa='Impuestos_parametros').datos['tasa'], '0.123456789012345')
        self.assertEqual(m.Carga.objects.get(solapa='DDJJ').fecha, date(2026, 11, 1))
        self.cargar()
        self.assertEqual(m.Carga.objects.count(), len(ESQUEMAS))
        self.assertFalse(m.Cambio.objects.exists())
        self.comprobar()

    def test_correccion_baja_reactivacion_historial_y_adulteracion(self):
        fila = self.deuda()
        self.hoja('Deudas', [fila])
        self.cargar()
        deuda = m.Carga.objects.get()
        fila.update(pagada='SÍ', fecha_pago='2026-11-02')
        self.hoja('Deudas', [fila])
        c = self.cargar()['Deudas']
        self.assertEqual((c.actualizadas, c.bajas, c.nuevas), (1, 0, 0))
        cambio = m.Cambio.objects.get()
        self.assertEqual(cambio.antes['datos'], deuda.datos)
        self.assertTrue(cambio.despues['datos']['pagada'])
        self.assertEqual(set(cambio.antes['datos']), set(cambio.despues['datos']))
        self.hoja('Deudas', [])
        self.assertEqual(self.cargar()['Deudas'].estado, 'fallo')
        self.assertEqual(self.cargar(confirmar=['Deudas'])['Deudas'].bajas, 1)
        self.hoja('Deudas', [fila])
        self.assertEqual(self.cargar()['Deudas'].actualizadas, 1)
        self.assertEqual(m.Carga.objects.get().pk, deuda.pk)
        self.comprobar()
        salida = StringIO()
        call_command('historial', cliente='ejemplo', tipo='carga', registro=deuda.pk, fuente='Deudas', stdout=salida)
        self.assertIn('datos:', salida.getvalue())
        m.Carga.todos.filter(pk=deuda.pk).update(datos={'importe': '999'})
        for completo in (False, True):
            self.assertFalse(verificar(self.cliente, completo)[0])

    def test_prioriza_vigente_aunque_coincida_baja_anterior(self):
        a, b = self.deuda(), self.deuda(notas='Otra')
        self.hoja('Deudas', [a, b]); self.cargar()
        pk = m.Carga.objects.get(datos__notas='Otra').pk
        self.hoja('Deudas', [b]); self.cargar()
        self.hoja('Deudas', [a]); c = self.cargar()['Deudas']
        self.assertEqual((c.actualizadas, c.bajas), (1, 0))
        self.assertEqual(m.Carga.objects.get().pk, pk)
        self.comprobar()

    def test_repetidas_reordenar_y_corregir_una(self):
        a = dict(fecha='2026-11-01', sku=' abc ', unidades=1.234567, motivo='Rotura')
        b = dict(a, unidades=2)
        self.hoja('Mermas', [a, a, b]); self.cargar()
        self.assertEqual(m.Carga.objects.count(), 3)
        self.hoja('Mermas', [b, a, a]); c = self.cargar()['Mermas']
        self.assertEqual((c.nuevas, c.actualizadas, c.bajas), (0, 0, 0))
        self.hoja('Mermas', [b, a, dict(a, unidades=3)]); c = self.cargar()['Mermas']
        self.assertEqual((c.nuevas, c.actualizadas, c.bajas), (1, 0, 1))
        self.comprobar()

    def test_duplicados_normalizados_y_errores_aislados(self):
        self.hoja('Productos', [dict(sku='abc', producto='Ejemplo')]); self.cargar()
        self.hoja('Productos', [dict(sku='abc', producto='Ejemplo'), dict(sku=' ABC ', producto='Otro')])
        self.hoja('Deudas', [self.deuda()])
        c = self.cargar()
        self.assertEqual(c['Productos'].estado, 'fallo')
        self.assertIn('2, 3', c['Productos'].mensaje)
        self.assertEqual(c['Deudas'].estado, 'ok')
        self.assertEqual(m.Carga.objects.get(solapa='Productos').datos['producto'], 'Ejemplo')
        for error in ('#REF!', '#N/A'):
            self.hoja('Productos', [dict(sku='abc', producto=error)])
            self.assertEqual(self.cargar()['Productos'].estado, 'fallo')
        self.hoja('Productos', [dict(sku='abc', producto=None)])
        self.assertIn('2', self.cargar()['Productos'].mensaje)
        self.libro['Productos']['B1'] = 'columna errónea'
        self.assertEqual(self.cargar()['Productos'].estado, 'fallo')
        self.assertEqual(m.Carga.objects.filter(solapa='Productos').count(), 1)

    def con_formula(self, nombre, celda, resultado):
        """Guarda el Excel y cambia una celda por una fórmula, con el resultado tal como se indica."""
        self.libro.save(self.archivo)
        ruta = 'xl/worksheets/sheet%d.xml' % (self.libro.sheetnames.index(nombre) + 1)
        with ZipFile(self.archivo) as z:
            partes = {n: z.read(n) for n in z.namelist()}
        atributo, valor = resultado
        nueva = f'<c r="{celda}"{atributo}><f>1+1</f>{valor}</c>'.encode()
        partes[ruta], cambios = re.subn(rb'<c r="%s"[^>]*?(/>|>.*?</c>)' % celda.encode(), nueva, partes[ruta])
        self.assertEqual(cambios, 1)
        with ZipFile(self.archivo, 'w') as z:
            for n, contenido in partes.items():
                z.writestr(n, contenido)
        return {c.fuente: c for c in importar_cargas(self.cliente, self.archivo)}

    def test_formula_sin_resultado_no_borra_y_vacio_legitimo_si(self):
        fila = dict(contenedor='C-1', estado='En viaje', fob_usd=20)
        columna = 'H'  # fob_usd
        self.hoja('Contenedores', [fila]); self.cargar()
        for resultado in (('', ''), ('', '<v></v>'), ('', '<v/>'), (' t="str"', '')):
            c = self.con_formula('Contenedores', columna + '2', resultado)['Contenedores']
            self.assertEqual(c.estado, 'fallo')
            self.assertIn('2', c.mensaje)
            self.assertEqual(m.Carga.objects.get().datos['fob_usd'], '20')
        # Una fila que solo tiene la fórmula sin resultado tampoco se saltea.
        self.hoja('Contenedores', [fila, dict(fob_usd=1)])
        self.assertEqual(self.con_formula('Contenedores', columna + '3', ('', ''))['Contenedores'].estado, 'fallo')
        self.hoja('Contenedores', [fila])
        c = self.con_formula('Contenedores', columna + '1', ('', ''))['Contenedores']
        self.assertIn('encabezado con error', c.mensaje)
        self.assertEqual(self.con_formula('Contenedores', columna + '2', ('', '<v>25</v>'))['Contenedores'].estado, 'ok')
        self.assertEqual(m.Carga.objects.get().datos['fob_usd'], '25')
        self.assertEqual(self.con_formula('Contenedores', columna + '2', (' t="str"', '<v></v>'))['Contenedores'].estado, 'ok')
        self.assertIsNone(m.Carga.objects.get().datos['fob_usd'])
        self.comprobar()

    def test_encabezado_con_error_no_borra_la_columna(self):
        for explicacion in (False, True):
            hoja = self.hoja('Deudas', [self.deuda(notas='Importante')], explicacion); self.cargar()
            hoja.cell(2 if explicacion else 1, 9, '#REF!')
            c = self.cargar()['Deudas']
            self.assertEqual(c.estado, 'fallo')
            self.assertIn('encabezado con error', c.mensaje)
            self.assertEqual(m.Carga.objects.get().datos['notas'], 'Importante')

    def test_capital_tampoco_entra_por_rango(self):
        hoja = self.libro.create_sheet('Capital')
        hoja.append(['titulo'])
        hoja.append(['2026-11-01', 'ok', 'A', 1, 'x', 1, 'x', 'V1', 'x', 100, 0, 0, 0, 0, 0, 0, 100] + [None] * 7)
        for referencia in ('Capital!A2:X2', "'Capital'!A2:X2"):
            corridas = self.cargar(rangos_mostrador=[referencia])
            c = next(c for n, c in corridas.items() if n.startswith('Mostrador_historico'))
            self.assertEqual(c.estado, 'fallo')
            self.assertIn('Capital', c.mensaje)
        self.assertEqual(m.Venta.todos.count(), 0)

    def test_fecha_fuera_de_rango_no_escribe_el_valor(self):
        hoja = self.hoja('Deudas', [self.deuda()])
        hoja['F2'] = 98765432109
        hoja['F2'].number_format = 'yyyy-mm-dd'
        with warnings.catch_warnings(record=True) as avisos:
            warnings.simplefilter('always')
            self.assertEqual(self.cargar()['Deudas'].estado, 'fallo')
        self.assertFalse([a for a in avisos if '98765432109' in str(a.message)])

    def test_cifras_se_cuentan_sin_redondear(self):
        for malo in ('1.00000000000000000000000000001', '1234567890123456', '1e1000000', '1e999999', '1e-999999', '0e999999'):
            with self.assertRaises(ValueError):
                convertir(malo, 'n')
        for bueno in ('100000000000000000', '0.000', '123456789012345', '0.00012', '1.500000000000000000'):
            self.assertEqual(convertir(bueno, 'n'), bueno)
        # Los restos ínfimos que dejan las cuentas de Excel no frenan la solapa.
        self.assertEqual(convertir(5e-17, 'n'), '0.00000000000000005')

    def test_freno_limites_ausentes_y_vacia(self):
        for cantidad in (8, 20):
            filas = [dict(sku=str(i), producto='Ejemplo') for i in range(cantidad)]
            self.hoja('Productos', filas); self.cargar(confirmar=['Productos'])
            limite = int(max(LIMITE_BAJAS_EXCEL, cantidad * PORCENTAJE_BAJAS_EXCEL))
            self.hoja('Productos', filas[limite + 1:])
            self.assertEqual(self.cargar()['Productos'].estado, 'fallo')
            self.assertEqual(m.Carga.objects.count(), cantidad)
            self.hoja('Productos', filas[limite:])
            self.assertEqual(self.cargar()['Productos'].bajas, limite)
        del self.libro['Productos']
        self.libro.create_sheet('Otra')
        antes = m.Corrida.objects.filter(fuente='Productos').count()
        c = self.cargar()
        self.assertNotIn('Productos', c)
        self.assertIn('Productos: no está', self.informes)
        self.assertEqual(m.Corrida.objects.filter(fuente='Productos').count(), antes)
        self.assertTrue(all(c[n].estado == 'fallo' for n in ('Ventas_mostrador', 'Logistica_flex', 'Publicidad')))

    def test_avisos_columnas_csv_y_panel(self):
        fila = self.deuda(fecha_pago='2026-11-02', notas='=SUM(1)', vencimiento=None)
        hoja = self.hoja('Deudas', [fila])
        hoja['I2'].data_type = 's'
        hoja.cell(1, 11, 'Extra'); hoja.cell(2, 11, '#REF!')
        hoja.cell(1, 12, 'Importe en pesos'); hoja.cell(2, 12, '#REF!')
        hoja.cell(3, 12, 100)
        self.hoja('Mermas', [dict(fecha='2026-11-01', sku='FALTA', unidades=-1)])
        self.hoja('Contenedor_productos', [dict(contenedor='FALTA', sku='FALTA', unidades=1)])
        c = self.cargar()
        self.assertEqual(c['Deudas'].parametros['columnas_desconocidas'], ['Extra'])
        self.assertEqual(c['Deudas'].parametros['avisos']['pago_sin_coincidencia'], {'cantidad': 1, 'filas': [2]})
        self.assertEqual(set(c['Contenedor_productos'].parametros['avisos']), {'sku_desconocido', 'contenedor_desconocido'})
        destino = Path(self.tmp.name) / 'salida.csv'
        call_command('cargas', cliente='ejemplo', solapa='Deudas', archivo=str(destino))
        with destino.open(encoding='utf-8-sig') as f:
            exportada = list(csv.DictReader(f))[0]
        self.assertEqual(exportada['notas'], "'=SUM(1)")
        self.assertEqual(exportada['importe'], '123.45')
        call_command('cargas', cliente='ejemplo', solapa='Mermas', archivo=str(destino))
        self.assertIn(',-1,', destino.read_text())
        self.hoja('Deudas', [dict(fila, importe='#REF!')]); self.cargar()
        bloque = panel_bajadas([{'id': self.cliente.pk, 'nombre': 'Ejemplo'}])[0]
        manual = next(m for m in bloque['manuales'] if m['nombre'] == 'Deudas')
        self.assertEqual(manual['buena'].pk, c['Deudas'].pk)
        self.assertTrue(manual['ultima'].mensaje)
        self.assertNotIn('color', manual)

    def test_clientes_y_vinculos_postgres(self):
        self.hoja('Productos', [dict(sku='A', producto='Ejemplo')]); self.cargar()
        otra = m.Cliente.objects.create(codigo='otro', nombre='Otro')
        corrida = m.Corrida.objects.first()
        with self.assertRaises(IntegrityError), transaction.atomic():
            m.Carga.todos.bulk_create([m.Carga(cliente=otra, solapa='Productos', clave='a', datos={}, corrida_alta=corrida)])
            connection.check_constraints()
        original = m.Carga.objects.get()
        self.cliente = otra
        self.hoja('Productos', [dict(sku='A', producto='Otro')]); self.cargar()
        self.assertEqual(m.Carga.objects.get(pk=original.pk).datos['producto'], 'Ejemplo')
        salida = StringIO()
        call_command('cargas', cliente='otro', solapa='Productos', stdout=salida)
        self.assertNotIn('Ejemplo', salida.getvalue())
        with self.assertRaises(IntegrityError), transaction.atomic():
            m.Cambio.objects.bulk_create([m.Cambio(cliente=otra, corrida=m.Corrida.objects.filter(cliente=otra).first(),
                tipo='carga', registro=original.pk, accion='cambio', antes={}, despues={})])
        self.hoja('Productos', [dict(sku='A', producto='Cambio')]); self.cargar()
        with self.assertRaises(IntegrityError), transaction.atomic():
            m.Carga.todos.filter(cliente=otra).delete()


class MigracionCargaPrueba(TransactionTestCase):
    def test_ida_vuelta_restauracion(self):
        ejecutor = MigrationExecutor(connection)
        hojas = ejecutor.loader.graph.leaf_nodes()
        def funcion():
            with connection.cursor() as cursor:
                cursor.execute("SELECT prosrc FROM pg_proc WHERE proname='datos_validar_registro_historial'")
                return cursor.fetchone()[0]
        try:
            ejecutor.migrate([('datos', '0012_bajada')])
            anterior = funcion()
            MigrationExecutor(connection).migrate(hojas)
            self.assertIn("'carga'", funcion())
            MigrationExecutor(connection).migrate([('datos', '0012_bajada')])
            self.assertEqual(funcion(), anterior)
            self.assertNotIn('datos_carga', connection.introspection.table_names())
        finally:
            MigrationExecutor(connection).migrate(hojas)
