import gzip
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase

from datos import models as m
from datos.adaptadores.csv_ecommerce import importar_archivo
from datos.pruebas import test_integridad
from datos.verificacion import verificar


class VerificacionPrueba(TestCase):
    setUp = test_integridad.IntegridadPrueba.setUp
    cargar = test_integridad.IntegridadPrueba.cargar
    fila = test_integridad.IntegridadPrueba.fila

    def foto(self):
        return {modelo._meta.label: list(modelo._base_manager.order_by('pk').values())
                for modelo in apps.get_models()}

    def comprobar(self, bien=True):
        antes = self.foto()
        for completo in (False, True):
            resultado, lineas = verificar(self.cliente, completo)
            self.assertEqual(resultado, bien, '\n'.join(lineas))
            self.assertEqual(antes, self.foto())
        return lineas

    def sql(self, tabla, cambio, pk):
        with connection.cursor() as cursor:
            cursor.execute(f'UPDATE datos_{tabla} SET {cambio} WHERE id = %s', [pk])

    def test_altas_bajas_reactivaciones_y_posteriores_sin_rastro(self):
        a, b, c = [self.fila(d) for d in (1, 2, 3)]
        self.cargar([a, b, c])
        self.cargar([a, c])
        self.cargar([a, b, c])
        self.cargar([a, b])
        self.comprobar()

    def test_correccion_historial_y_sql(self):
        fila = ['origen-ejemplo', 'SETTLEMENT', 12, '2026-11-01', '', '', '']
        self.cargar([fila], 'mp_movimientos.csv')
        fila[2] = 13
        self.cargar([fila], 'mp_movimientos.csv')
        self.comprobar()
        self.sql('movimiento', 'monto=14', m.Movimiento.objects.get().pk)
        self.comprobar(False)

    def test_producto_sql_y_venta_cambiada_de_fecha(self):
        archivo = self.carpeta / 'tn_ordenes.csv'
        contenido = (Path(__file__).parent / 'ejemplos/tn_ordenes.csv').read_bytes()
        archivo.write_bytes(contenido)
        importar_archivo(self.cliente, archivo)
        archivo.write_bytes(contenido.replace(b'2026-11-', b'2026-12-'))
        corrida = importar_archivo(self.cliente, archivo, confirmar=True)
        self.assertEqual((corrida.estado, corrida.nuevas), ('ok', 0))
        self.assertGreater(corrida.actualizadas, 0)
        self.comprobar()
        self.sql('ventaitem', 'unidades=unidades+1', m.VentaItem.objects.first().pk)
        self.comprobar(False)

    def test_duplicado_borrado_sql(self):
        self.cargar([self.fila(), self.fila()])
        self.comprobar()
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM datos_movimiento WHERE id=%s', [m.Movimiento.objects.first().pk])
        self.comprobar(False)

    def test_posterior_borrado_sql(self):
        self.cargar([self.fila(1), self.fila(2)])
        self.cargar([self.fila(1)])
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM datos_movimiento WHERE fecha=%s', ['2026-11-02'])
        self.comprobar(False)

    def test_orden_galicia(self):
        self.cargar([self.fila(1, 1), self.fila(1, 2)])
        self.sql('movimiento', 'orden_origen=99', m.Movimiento.objects.first().pk)
        self.comprobar(False)

    def test_vacio_confirmado_y_fallo_no_repetido(self):
        self.cargar([self.fila()])
        self.cargar([], confirmar=True)
        self.cargar([self.fila(1, 'mal')])
        self.comprobar()
        self.cargar([self.fila()])
        self.comprobar()

    def cambiar_original(self, corrida, otro):
        """La base no deja cambiar el original de una importación. Solo el dueño puede, sacando la protección."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            m.Corrida.objects.filter(pk=corrida.pk).update(original=otro)
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as c:
            c.execute('DELETE FROM datos_corrida WHERE id=%s', [corrida.pk])
        with connection.cursor() as c:
            c.execute('SET CONSTRAINTS ALL IMMEDIATE')
            c.execute('ALTER TABLE datos_corrida DISABLE TRIGGER original_fijo')
            m.Corrida.objects.filter(pk=corrida.pk).update(original=otro)
            c.execute('ALTER TABLE datos_corrida ENABLE TRIGGER original_fijo')

    def test_original_roto_no_extrae(self):
        corrida = self.cargar([self.fila()])
        roto = m.Original.objects.create(cliente=self.cliente, fuente=corrida.fuente,
            sha256='0'*64, tamano=1, contenido=gzip.compress(b'x'))
        self.cambiar_original(corrida, roto)
        self.comprobar(False)
        with self.assertRaises(CommandError):
            call_command('originales', cliente=self.cliente.codigo, extraer=roto.pk,
                         destino=str(self.carpeta / 'salida'), stdout=StringIO())
        self.assertFalse((self.carpeta / 'salida').exists())

    def test_historial_roto_insertado(self):
        corrida = self.cargar([self.fila()])
        dato = m.Movimiento.objects.get()
        for antes, despues in [('0.00', '1.00'), ('7.00', '1.00')]:
            m.Cambio.objects.create(cliente=self.cliente, corrida=corrida, tipo='movimiento',
                registro=dato.pk, accion='cambio', antes={'monto': antes}, despues={'monto': despues})
        self.comprobar(False)

    def test_error_revierte_todas_las_tablas(self):
        self.cargar([self.fila()])
        antes = self.foto()
        from datos.verificacion import repetir
        def falla(*args):
            repetir(*args)
            raise RuntimeError('fallo inventado')
        with patch('datos.verificacion.repetir', side_effect=falla):
            bien, lineas = verificar(self.cliente)
        self.assertFalse(bien)
        self.assertNotIn('inventado', '\n'.join(lineas))
        self.assertEqual(antes, self.foto())

    def test_solo_fallos_y_control(self):
        self.cargar([self.fila(1, 'mal')])
        importar_archivo(self.cliente, Path(__file__).parent / 'ejemplos/control.json')
        self.comprobar(False)
        with self.assertRaises(CommandError):
            call_command('verificar_integridad', cliente=self.cliente.codigo, stdout=StringIO())

    def test_extraer_permisos_no_pisar_ni_git_y_aislamiento(self):
        corrida = self.cargar([self.fila()])
        salida = self.carpeta / 'salida'
        call_command('originales', cliente=self.cliente.codigo, extraer=corrida.original_id,
                     destino=str(salida), stdout=StringIO())
        self.assertEqual(salida.read_bytes(), (self.carpeta / corrida.fuente).read_bytes())
        self.assertEqual(salida.stat().st_mode & 0o777, 0o600)
        for destino in (salida, Path.cwd() / 'datos-privados.csv'):
            with self.assertRaises(CommandError):
                call_command('originales', cliente=self.cliente.codigo, extraer=corrida.original_id,
                             destino=str(destino), stdout=StringIO())
        otro = m.Cliente.objects.create(codigo='otro', nombre='Otro')
        self.cargar([self.fila(1, 5, 'Nombre privado inventado')], cliente=otro)
        self.cargar([], confirmar=True, cliente=otro)
        for comando in ('historial', 'originales', 'verificar_integridad'):
            out = StringIO()
            call_command(comando, cliente=self.cliente.codigo, stdout=out)
            self.assertNotIn('Nombre privado inventado', out.getvalue())
        out = StringIO()
        call_command('historial', cliente=self.cliente.codigo, tipo='movimiento',
                     registro=m.Movimiento.todos.filter(cliente=otro).get().pk, stdout=out)
        inexistente = StringIO()
        call_command('historial', cliente=self.cliente.codigo, tipo='movimiento', registro=999999, stdout=inexistente)
        self.assertEqual(out.getvalue(), inexistente.getvalue())

    def test_legacy_fuera_aviso_dentro_rojo_y_alta_sql(self):
        self.cargar([self.fila(1), self.fila(2)])
        dato = m.Movimiento.objects.first()
        self.sql('movimiento', "fecha='2026-10-01', corrida_alta_id=NULL", dato.pk)
        self.cargar([self.fila(2)])
        # La reconstrucción completa todavía espera el dato original: cambiarlo es rojo.
        self.assertFalse(verificar(self.cliente, True)[0])
        self.sql('movimiento', "fecha='2026-11-01'", dato.pk)
        self.comprobar()
        self.sql('movimiento', 'monto=123', dato.pk)
        self.assertFalse(verificar(self.cliente, True)[0])

    def test_excel_superpuesto(self):
        from openpyxl import Workbook
        from datos.adaptadores.cargas_excel import importar_cargas
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Ejemplo'
        for fila in (2, 3, 4):
            for col, valor in {1: '2026-11-01', 2: 'Registrada', 8: str(fila), 10: 10, 17: 8}.items():
                hoja.cell(fila, col, valor)
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        importar_cargas(self.cliente, archivo, ['Ejemplo!A2:X3', 'Ejemplo!A3:X4'])
        self.comprobar()
        hoja.cell(3, 17, 9)
        libro.save(archivo)
        importar_cargas(self.cliente, archivo, ['Ejemplo!A3:X4'])
        self.comprobar()

    def test_legacy_fuera_de_toda_cobertura_es_aviso(self):
        self.cargar([self.fila(2)])
        dato = m.Movimiento.objects.get()
        # Simulamos una fila anterior a la conservación de originales, con SQL.
        with connection.cursor() as cursor:
            cursor.execute('''INSERT INTO datos_movimiento
                (cliente_id, cuenta_id, fuente, fecha, moneda, clave, id_externo, descripcion,
                 referencia, monto, saldo, tipo, corrida_id, base_identidad)
                SELECT cliente_id, cuenta_id, fuente, '2026-10-01', moneda, 'vieja', id_externo,
                 descripcion, referencia, monto, saldo, tipo, corrida_id, base_identidad
                FROM datos_movimiento WHERE id=%s''', [dato.pk])
        bien, lineas = verificar(self.cliente, True)
        self.assertTrue(bien, lineas)
        self.assertEqual(lineas[-1], 'Coincide, con avisos')
        vieja = m.Movimiento.objects.get(clave='vieja')
        self.sql('movimiento', "fecha='2026-11-02'", vieja.pk)
        self.comprobar(False)

    def test_busqueda_exacta_fechas_y_campos_seguros(self):
        fila = ['id-ejemplo', 'SETTLEMENT', 12, '2026-11-01', '', '', '']
        self.cargar([fila], 'mp_movimientos.csv')
        fila[2] = 13
        corrida = self.cargar([fila], 'mp_movimientos.csv')
        from django.utils import timezone
        dia = timezone.localdate().isoformat()
        out = StringIO()
        call_command('historial', cliente=self.cliente.codigo, buscar='id-ejemplo',
                     desde=dia, hasta=dia, stdout=out)
        self.assertIn('monto: 12.00 → 13.00', out.getvalue())
        self.assertIn(f'original {corrida.original_id}', out.getvalue())
        out = StringIO()
        call_command('historial', cliente=self.cliente.codigo, buscar='id-', stdout=out)
        self.assertNotIn('vigente', out.getvalue())
        self.sql('movimiento', 'monto=14', m.Movimiento.objects.get().pk)
        _, lineas = verificar(self.cliente)
        texto = '\n'.join(lineas)
        self.assertIn('Campos: monto.', texto)
        self.assertNotIn('14.00', texto)
        self.assertNotIn('id-ejemplo', texto)

    def test_fuente_sin_corrida_no_pasa(self):
        self.cargar([self.fila()])
        self.sql('movimiento', "fuente='fuente-inventada'", m.Movimiento.objects.get().pk)
        self.comprobar(False)

    def test_confirmacion_se_repite_y_no_confirma_un_recorte(self):
        self.cargar([self.fila(1), self.fila(2)])
        self.cargar([self.fila(3)], confirmar=True)
        self.comprobar()
        self.cargar([self.fila(3), self.fila(4)])
        self.cargar([self.fila(3)])
        self.comprobar()

    def test_historial_fechas_con_huso_local_equivalen_a_utc(self):
        fila = ['ejemplo', 'SETTLEMENT', 12, '2026-11-01', '', '2026-11-02T10:00:00-03:00', '']
        self.cargar([fila], 'mp_movimientos.csv')
        fila[5] = '2026-11-03T10:00:00-03:00'
        self.cargar([fila], 'mp_movimientos.csv')
        self.comprobar()
        fila[5] = '2026-11-04T10:00:00-03:00'
        self.cargar([fila], 'mp_movimientos.csv')
        self.comprobar()

    def test_renombrar_la_cuenta_no_es_una_diferencia(self):
        # El nombre del banco se puede editar en la plataforma: no sale del archivo.
        self.cargar([self.fila()])
        m.Cuenta.objects.update(entidad='Otro nombre', descubierto=5)
        self.comprobar()

    def test_moneda_de_la_cuenta_cambiada_es_roja(self):
        self.cargar([self.fila()])
        m.Cuenta.objects.update(moneda='USD')
        self.comprobar(False)

    def test_posterior_anterior_a_los_originales_borrado_es_rojo_en_los_dos_modos(self):
        self.cargar([self.fila(1)])
        dato = m.Movimiento.objects.get()
        with connection.cursor() as cursor:
            cursor.execute('''INSERT INTO datos_movimiento
                (cliente_id, cuenta_id, fuente, fecha, moneda, clave, id_externo, descripcion,
                 referencia, monto, saldo, tipo, corrida_id, base_identidad)
                SELECT cliente_id, cuenta_id, fuente, '2026-11-09', moneda, 'vieja', id_externo,
                 descripcion, referencia, monto, saldo, tipo, corrida_id, base_identidad
                FROM datos_movimiento WHERE id=%s''', [dato.pk])
        self.assertEqual(self.cargar([self.fila(1)]).posteriores, 1)
        self.comprobar()
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM datos_movimiento WHERE clave='vieja'")
        self.comprobar(False)

    def test_baja_anotada_sin_fecha_es_roja(self):
        corrida = self.cargar([self.fila()])
        m.Cambio.objects.create(cliente=self.cliente, corrida=corrida, tipo='movimiento',
            registro=m.Movimiento.objects.get().pk, accion='baja', antes={}, despues={})
        self.comprobar(False)

    def test_aviso_de_la_biblioteca_de_excel_no_muestra_valores(self):
        import warnings
        from openpyxl import Workbook
        from datos.adaptadores.cargas_excel import importar_cargas
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Publicidad'
        hoja.append(['periodo', 'plataforma', 'importe', 'otra'])
        hoja.append(['2026-11', 'Ejemplo', 1, 987654321987])
        hoja.cell(2, 4).number_format = 'yyyy-mm-dd'
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            self.assertEqual(importar_cargas(self.cliente, archivo)[-1].estado, 'ok')
        with warnings.catch_warnings(record=True) as avisos:
            warnings.simplefilter('always')
            verificar(self.cliente)
        self.assertEqual([str(a.message) for a in avisos], [])

    def test_buscar_dentro_de_un_rango_historico(self):
        from openpyxl import Workbook
        from datos.adaptadores.cargas_excel import importar_cargas
        libro = Workbook()
        libro.active.title = 'Ejemplo'
        for col, valor in {1: '2026-11-01', 2: 'Registrada', 8: '1', 10: 10, 17: 8}.items():
            libro.active.cell(2, col, valor)
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        corrida = importar_cargas(self.cliente, archivo, ['Ejemplo!A2:X2'])[-1]
        out = StringIO()
        call_command('historial', cliente=self.cliente.codigo, fuente=corrida.fuente, buscar='x', stdout=out)
        self.assertIn('No hay cambios', out.getvalue())

    def test_fila_metida_por_sql_con_el_archivo_vacio_es_roja(self):
        self.cargar([self.fila()])
        self.cargar([], confirmar=True)
        self.cargar([])
        self.cargar([], 'mp_movimientos.csv')
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO datos_movimiento
                (cliente_id, cuenta_id, fuente, fecha, moneda, clave, id_externo, descripcion,
                 referencia, monto, tipo, corrida_id, base_identidad)
                SELECT cliente_id, cuenta_id, 'mp_movimientos.csv', fecha, moneda, 'metida', '',
                 descripcion, referencia, monto, tipo, corrida_id, '' FROM datos_movimiento""")
        self.comprobar(False)

    def test_un_original_que_no_se_puede_repetir_dice_cual(self):
        corrida = self.cargar([self.fila()])
        contenido = b'fecha,concepto\n2026-11-01,Dato privado inventado\n'
        import hashlib
        otro = m.Original.objects.create(cliente=self.cliente, fuente=corrida.fuente, tamano=len(contenido),
            sha256=hashlib.sha256(contenido).hexdigest(), contenido=gzip.compress(contenido))
        self.cambiar_original(corrida, otro)
        texto = '\n'.join(self.comprobar(False))
        self.assertIn(f'No se pudo repetir {corrida.fuente} (corrida {corrida.pk})', texto)
        self.assertNotIn('privado', texto)

    def test_cada_original_se_lee_de_a_uno(self):
        # Con miles de archivos guardados, traerlos todos juntos llenaría la memoria.
        from django.test.utils import CaptureQueriesContext
        for importe in (1, 2, 3):
            self.cargar([self.fila(1, importe)])
        with CaptureQueriesContext(connection) as consultas:
            self.assertTrue(verificar(self.cliente, True)[0])
        listados = [q['sql'] for q in consultas if 'FROM "datos_corrida"' in q['sql'] and 'JOIN "datos_original"' in q['sql']]
        self.assertTrue(listados)
        self.assertFalse(any('"datos_original"."contenido"' in sql for sql in listados))

    def test_cliente_inexistente_y_sin_cambios_se_dicen(self):
        for comando in ('historial', 'originales'):
            with self.assertRaisesMessage(CommandError, 'El cliente no existe'):
                call_command(comando, cliente='no-existe', stdout=StringIO())
        out = StringIO()
        call_command('historial', cliente=self.cliente.codigo, stdout=out)
        self.assertIn('No hay cambios', out.getvalue())

    def test_historial_de_productos_se_lee_en_criollo(self):
        archivo = self.carpeta / 'tn_ordenes.csv'
        contenido = (Path(__file__).parent / 'ejemplos/tn_ordenes.csv').read_text()
        archivo.write_text(contenido)
        importar_archivo(self.cliente, archivo)
        archivo.write_text(contenido.replace('Sobre,3,5', 'Sobre,4,5'))
        importar_archivo(self.cliente, archivo)
        out = StringIO()
        call_command('historial', cliente=self.cliente.codigo, stdout=out)
        self.assertIn('producto antes: 3 × Sobre (S-1) a 5.00 ARS', out.getvalue())
        self.assertIn('producto después: 4 × Sobre (S-1) a 5.00 ARS', out.getvalue())
        self.comprobar()


class BloqueoVerificacionPrueba(TransactionTestCase):
    def test_toma_el_candado_antes_de_controlar(self):
        import psycopg
        cliente = m.Cliente.objects.create(codigo='bloqueo-ejemplo', nombre='Ejemplo')
        observado = []
        def controlar_bloqueo(_mensaje):
            parametros = connection.get_connection_params()
            parametros.pop('cursor_factory', None)
            parametros.pop('context', None)
            with psycopg.connect(**parametros) as otra:
                with self.assertRaises(psycopg.errors.LockNotAvailable):
                    otra.execute('SELECT id FROM datos_cliente WHERE id=%s FOR UPDATE NOWAIT', [cliente.pk])
                otra.rollback()
            observado.append(True)
        verificar(cliente, anunciar=controlar_bloqueo)
        self.assertEqual(observado, [True])
