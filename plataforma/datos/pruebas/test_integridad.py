import csv
import gzip
from datetime import date
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from openpyxl import Workbook

from datos.acceso import para_usuario
from datos.adaptadores.csv_ecommerce import importar_archivo
from datos.adaptadores.cargas_excel import importar_cargas
from datos.models import (Cliente, Original, Cambio, Movimiento, Corrida, Membresia,
                          Cotizacion, Venta, VentaItem, Liberacion)


class IntegridadPrueba(TestCase):
    def setUp(self):
        self.cliente = Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        self.temporal = TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        self.carpeta = Path(self.temporal.name)

    def cargar(self, filas, nombre='galicia_movimientos.csv', confirmar=False, cliente=None):
        columnas = {'galicia_movimientos.csv': 'fecha,concepto,referencia,importe,saldo,tipo',
                    'mp_movimientos.csv': 'id_origen,tipo_transaccion,monto_neto,fecha_transaccion,fecha_liquidacion,fecha_liberacion,id_venta_ml',
                    'mp_liberaciones.csv': 'fecha,id,descripcion,credito,debito,saldo,medio,unidad',
                    'dolar.csv': 'fecha,compra,venta,fuente'}[nombre].split(',')
        archivo = self.carpeta / nombre
        with archivo.open('w', newline='') as salida:
            escritor = csv.writer(salida)
            escritor.writerow(columnas)
            escritor.writerows(filas)
        return importar_archivo(cliente or self.cliente, archivo, confirmar)

    def fila(self, dia=1, importe=1, concepto='Cobro'):
        return [f'2026-11-{dia:02}', concepto, '', importe, 100, '']

    def test_fallo_total_original_unico_y_ultima_copia_buena(self):
        self.cargar([self.fila()])
        anterior = Movimiento.objects.get()
        corrida = self.cargar([self.fila(1, 2), self.fila(2, 'mal')])
        self.assertEqual((corrida.estado, corrida.rechazadas, corrida.nuevas, corrida.bajas), ('fallo', 1, 0, 0))
        self.assertEqual(Movimiento.objects.get().pk, anterior.pk)
        self.assertEqual(gzip.decompress(corrida.original.contenido), (self.carpeta / corrida.fuente).read_bytes())
        self.cargar([self.fila(1, 2), self.fila(2, 'mal')])
        self.assertEqual(Original.objects.count(), 2)
        self.assertEqual(Cambio.objects.count(), 0)

    def test_reordenar_quitar_duplicado_y_reactivar(self):
        a, b = self.fila(1, 1), self.fila(1, 2)
        self.cargar([a, b, a])
        ids = set(Movimiento.objects.values_list('pk', flat=True))
        corrida = self.cargar([b, a, a])
        self.assertEqual((corrida.nuevas, corrida.actualizadas, corrida.bajas), (0, 0, 0))
        self.assertFalse(Cambio.objects.exists())
        corrida = self.cargar([b, a])
        self.assertEqual(corrida.bajas, 1)
        self.assertEqual(Movimiento.objects.count(), 2)
        self.cargar([a, a, b])
        self.assertEqual(set(Movimiento.objects.values_list('pk', flat=True)), ids)
        self.assertEqual(Cambio.objects.filter(accion='reactivacion').count(), 1)

    def test_correccion_unica_y_productos(self):
        fila = ['pago', 'SETTLEMENT', 12, '2026-11-01', '', '', '']
        self.cargar([fila], 'mp_movimientos.csv')
        pk = Movimiento.objects.get().pk
        fila[2] = 13
        corrida = self.cargar([fila], 'mp_movimientos.csv')
        self.assertEqual((corrida.actualizadas, Movimiento.objects.get().pk), (1, pk))
        cambio = Cambio.objects.get()
        self.assertEqual(cambio.antes, {'monto': '12.00'})
        self.assertEqual(cambio.despues, {'monto': '13.00'})
        self.cargar([fila], 'mp_movimientos.csv')
        self.assertEqual(Cambio.objects.count(), 1)

    def test_cobertura_posteriores_y_anteriores(self):
        filas = [self.fila(d) for d in (1, 2, 3, 4)]
        self.cargar(filas)
        corrida = self.cargar([filas[1], filas[2]])
        self.assertEqual((corrida.bajas, corrida.posteriores), (0, 1))
        corrida = self.cargar([filas[1], self.fila(5)])
        self.assertEqual(corrida.bajas, 2)
        self.assertEqual(set(Movimiento.objects.values_list('fecha', flat=True)), {date(2026, 11, d) for d in (1, 2, 5)})

    def test_cada_freno_y_confirmacion_no_persistente(self):
        filas = [self.fila(1, i) for i in range(9)]
        self.cargar(filas)
        for recorte in (filas[:1], [], [self.fila(2)]):
            with self.subTest(recorte=len(recorte)):
                corrida = self.cargar(recorte)
                self.assertEqual(corrida.estado, 'fallo')
                self.assertEqual(Movimiento.objects.count(), 9)
                self.assertEqual(corrida.nuevas + corrida.actualizadas + corrida.bajas + corrida.repetidas, 0)
        corrida = self.cargar([], confirmar=True)
        self.assertEqual((corrida.estado, corrida.bajas), ('ok', 9))
        self.assertTrue(corrida.parametros['confirmar_bajas'])
        self.assertEqual(self.cargar([]).estado, 'ok')
        self.cargar([self.fila()])
        self.assertEqual(self.cargar([]).estado, 'fallo')

    def test_confirmar_incluye_posteriores(self):
        self.cargar([self.fila(1), self.fila(2)])
        corrida = self.cargar([self.fila(1)], confirmar=True)
        self.assertEqual((corrida.bajas, corrida.posteriores), (1, 0))
        self.assertEqual(self.cargar([self.fila(1)]).estado, 'ok')

    def test_fecha_de_cobertura_es_liquidacion(self):
        filas = [[str(i), 'SETTLEMENT', 1, '2026-10-01', f'2026-11-{i:02}', '', ''] for i in (1, 2, 3)]
        self.cargar(filas, 'mp_movimientos.csv')
        corrida = self.cargar([filas[0], filas[2]], 'mp_movimientos.csv')
        self.assertEqual(corrida.bajas, 1)
        self.assertFalse(Movimiento.objects.filter(id_externo='2').exists())

    def test_opcionales_e_interes_sin_id_saldo_no_define_identidad(self):
        fila = ['2026-11-01', '', 'Interes', 2, 0, 102, '', '']
        self.cargar([fila], 'mp_liberaciones.csv')
        pk = Liberacion.objects.get().pk
        fila[5] = 103
        corrida = self.cargar([fila], 'mp_liberaciones.csv')
        self.assertEqual((corrida.estado, corrida.actualizadas, Liberacion.objects.get().pk), ('ok', 1, pk))
        fila = ['', '', 1, '', '2026-11-01', '', '']
        self.assertEqual(self.cargar([fila], 'mp_movimientos.csv').estado, 'ok')

    def test_cliente_no_ve_ni_modifica_al_otro(self):
        otro = Cliente.objects.create(codigo='otro', nombre='Otro ejemplo')
        filas = [['2026-11-01', 10, 11, 'Ejemplo']]
        self.cargar(filas, 'dolar.csv')
        self.cargar([['2026-11-01', 20, 21, 'Ejemplo']], 'dolar.csv', cliente=otro)
        self.assertEqual(Cotizacion.objects.get(cliente=otro).compra, 20)
        salida = StringIO()
        call_command('resumen', cliente=otro.codigo, mes='2026-11', formato='json', stdout=salida)
        filas[0][1] = 12
        self.cargar(filas, 'dolar.csv')
        self.cargar([], 'dolar.csv', confirmar=True)
        posterior = StringIO()
        call_command('resumen', cliente=otro.codigo, mes='2026-11', formato='json', stdout=posterior)
        self.assertEqual(salida.getvalue(), posterior.getvalue())
        usuario = get_user_model().objects.create_user(username='lector')
        Membresia.objects.create(cliente=otro, usuario=usuario, rol='operativo')
        acceso = para_usuario(usuario)
        self.assertEqual(acceso.consultar(Original), [])
        self.assertEqual(acceso.consultar(Cambio), [])
        self.assertEqual(len(acceso.consultar(Cotizacion)), 1)
        corrida = Corrida.objects.filter(cliente=otro).first()
        with self.assertRaises(ValidationError):
            corrida.original = Original.objects.filter(cliente=self.cliente).first()
            corrida.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Corrida.objects.filter(pk=corrida.pk).update(original=corrida.original)

    def test_inmutables_instancia_y_en_bloque(self):
        self.cargar([self.fila()])
        self.cargar([], confirmar=True)
        for modelo in (Original, Cambio):
            dato = modelo.objects.first()
            with self.assertRaises(ValidationError):
                dato.save()
            with self.assertRaises(ValidationError):
                dato.delete()
            with self.assertRaises(ValidationError):
                modelo.objects.all().delete()
            with self.assertRaises(ValidationError):
                modelo.objects.filter(pk=dato.pk).update(cliente=self.cliente)
            with self.assertRaises(ValidationError):
                modelo.objects.bulk_update([dato], ['cliente'])
            with self.assertRaises(ValidationError):
                modelo(pk=dato.pk, cliente=self.cliente).save()

    def test_excel_rangos_superpuestos_reordenados_baja_y_reactivacion(self):
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Archivo de ejemplo'
        for fila in (2, 3, 4):
            for col, valor in {1: date(2026, 11, 1), 2: 'Registrada', 8: str(fila), 10: 10, 17: 8}.items():
                hoja.cell(fila, col, valor)
        archivo = self.carpeta / 'ejemplo.xlsx'
        rangos = ['Archivo de ejemplo!A2:X3', 'Archivo de ejemplo!A3:X4']
        def cargar(rs):
            libro.save(archivo)
            return importar_cargas(self.cliente, archivo, rs)[3:]
        primeras = cargar(rangos)
        ids = set(Venta.objects.values_list('pk', flat=True))
        self.assertEqual(len(ids), 3)
        otras = cargar(list(reversed(rangos)))
        self.assertEqual({c.fuente for c in primeras}, {c.fuente for c in otras})
        self.assertTrue(all(c.actualizadas == c.bajas == c.nuevas == 0 for c in otras))
        for col in range(1, 25):
            hoja.cell(3, col).value = None
        cargar(rangos)
        self.assertEqual(Venta.objects.count(), 2)
        for col, valor in {1: date(2026, 11, 1), 2: 'Registrada', 8: '3', 10: 10, 17: 8}.items():
            hoja.cell(3, col, valor)
        cargar(rangos)
        self.assertEqual(set(Venta.objects.values_list('pk', flat=True)), ids)
        self.assertEqual(Cambio.objects.filter(accion='reactivacion').count(), 1)

    def test_venta_baja_oculta_items_y_deja_de_sumar(self):
        archivo = self.carpeta / 'tn_ordenes.csv'
        archivo.write_bytes((Path(__file__).parent / 'ejemplos/tn_ordenes.csv').read_bytes())
        importar_archivo(self.cliente, archivo)
        self.assertTrue(VentaItem.objects.exists())
        antes = StringIO()
        call_command('resumen', cliente=self.cliente.codigo, mes='2026-11', formato='json', stdout=antes)
        contenido = archivo.read_bytes()
        archivo.write_bytes(contenido.splitlines(keepends=True)[0])
        corrida = importar_archivo(self.cliente, archivo, confirmar=True)
        self.assertEqual(corrida.bajas, 2)
        self.assertFalse(VentaItem.objects.exists())
        self.assertTrue(VentaItem.todos.exists())
        despues = StringIO()
        call_command('resumen', cliente=self.cliente.codigo, mes='2026-11', formato='json', stdout=despues)
        self.assertNotEqual(antes.getvalue(), despues.getvalue())
        archivo.write_bytes(contenido)
        importar_archivo(self.cliente, archivo)
        self.assertTrue(VentaItem.objects.exists())

    def test_excel_freno_confirmacion_por_solapa_y_vacio_nuevo(self):
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Logistica_flex'
        hoja.append(['periodo', 'proveedor', 'importe'])
        for numero in range(8):
            hoja.append(['2026-11', f'Proveedor de ejemplo {numero}', numero])
        otra = libro.create_sheet('Publicidad')
        otra.append(['periodo', 'plataforma', 'importe'])
        otra.append(['2026-11', 'Plataforma de ejemplo', 2])
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        importar_cargas(self.cliente, archivo)
        hoja.delete_rows(2, 8)
        otra.delete_rows(2, 1)
        libro.save(archivo)
        corridas = importar_cargas(self.cliente, archivo)
        self.assertEqual([c.estado for c in corridas[1:]], ['fallo', 'fallo'])
        corridas = importar_cargas(self.cliente, archivo, confirmar=['Logistica_flex'])
        self.assertEqual([c.estado for c in corridas[1:]], ['ok', 'fallo'])
        self.assertEqual(corridas[1].bajas, 8)
        self.assertEqual(importar_cargas(self.cliente, archivo)[1].estado, 'ok')

    def test_freno_excel_por_cantidad_y_rango_invalido_no_frena_otras(self):
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Logistica_flex'
        hoja.append(['periodo', 'proveedor', 'importe'])
        for numero in range(8):
            hoja.append(['2026-11', f'Proveedor {numero}', numero])
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        importar_cargas(self.cliente, archivo)
        hoja.delete_rows(3, 7)
        libro.save(archivo)
        corridas = importar_cargas(self.cliente, archivo, ['referencia inválida'])
        self.assertIn('superan', corridas[1].mensaje)
        self.assertEqual(corridas[-1].estado, 'fallo')

    def test_original_excel_roto_se_conserva(self):
        archivo = self.carpeta / 'ejemplo.xlsx'
        archivo.write_bytes(b'contenido inventado')
        corridas = importar_cargas(self.cliente, archivo)
        self.assertEqual(Original.objects.count(), 1)
        self.assertTrue(all(c.estado == 'fallo' and c.original_id for c in corridas))

    def test_lectura_unica(self):
        from unittest.mock import patch
        archivo = self.carpeta / 'galicia_movimientos.csv'
        contenido = b'fecha,concepto,referencia,importe,saldo,tipo\n2026-11-01,Cobro,,1,100,\n'
        with patch.object(Path, 'read_bytes', return_value=contenido) as leer:
            corrida = importar_archivo(self.cliente, archivo)
        leer.assert_called_once_with()
        self.assertEqual(corrida.estado, 'ok')
        self.assertEqual(gzip.decompress(corrida.original.contenido), contenido)

    def test_productos_se_anotan_en_historial(self):
        archivo = self.carpeta / 'tn_ordenes.csv'
        contenido = (Path(__file__).parent / 'ejemplos/tn_ordenes.csv').read_text()
        archivo.write_text(contenido)
        importar_archivo(self.cliente, archivo)
        filas = list(csv.DictReader(StringIO(contenido)))
        filas[0]['producto'] = 'Producto corregido'
        with archivo.open('w', newline='') as salida:
            escritor = csv.DictWriter(salida, fieldnames=filas[0].keys())
            escritor.writeheader()
            escritor.writerows(filas)
        importar_archivo(self.cliente, archivo)
        cambio = Cambio.objects.get()
        self.assertNotEqual(cambio.antes['productos'], cambio.despues['productos'])
        importar_archivo(self.cliente, archivo)
        self.assertEqual(Cambio.objects.count(), 1)

    def test_panel_avisa_posteriores_y_ultima_buena(self):
        from datos.estado_bajadas import panel_bajadas
        from django.utils import timezone
        self.cargar([self.fila(1), self.fila(2)])
        self.cargar([self.fila(1)])
        panel = panel_bajadas([{'id': self.cliente.pk, 'nombre': 'Ejemplo'}], ahora=timezone.now())
        self.assertEqual(panel[0]['fuentes'][0].color, 'amarillo')
        self.assertIn('posteriores', panel[0]['fuentes'][0].motivo)
        self.cargar([self.fila(1, 'mal')])
        panel = panel_bajadas([{'id': self.cliente.pk, 'nombre': 'Ejemplo'}])
        self.assertIn('último bueno', panel[0]['fuentes'][0].archivos[0].resultado)

    def test_vinculos_nuevos_rechazan_otro_cliente_en_postgres(self):
        self.cargar([self.fila()])
        otro = Cliente.objects.create(codigo='otro', nombre='Otro ejemplo')
        corrida = self.cargar([self.fila()], cliente=otro)
        for campo in ('corrida_alta', 'corrida_cambio', 'corrida_baja'):
            with self.subTest(campo=campo), self.assertRaises(IntegrityError), transaction.atomic():
                Movimiento.todos.filter(cliente=self.cliente).update(**{campo: corrida})
        with self.assertRaises(IntegrityError), transaction.atomic():
            Cambio.objects.bulk_create([Cambio(cliente=self.cliente, corrida=corrida, tipo='movimiento',
                                  registro=Movimiento.objects.get(cliente=self.cliente).pk, accion='cambio', antes={}, despues={})])

    def test_mostrador_anterior_conserva_identidad_al_reordenar(self):
        from datos.adaptadores.csv_ecommerce import huella
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Ventas_mostrador'
        hoja.append(['fecha', 'comprobante', 'sku', 'total'])
        hoja.append(['2026-11-01', 'ticket', 'A', 10])
        hoja.append(['2026-11-01', 'ticket', 'A', 20])
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        importar_cargas(self.cliente, archivo)
        anteriores = dict(Venta.objects.values_list('total', 'pk'))
        for numero, venta in enumerate(Venta.objects.order_by('pk'), 1):
            Venta.todos.filter(pk=venta.pk).update(id_externo=huella(huella('ticket', 'A'), numero), base_identidad='')
        hoja.cell(2, 4, 20)
        hoja.cell(3, 4, 10)
        libro.save(archivo)
        corrida = importar_cargas(self.cliente, archivo)[0]
        self.assertEqual((corrida.nuevas, corrida.actualizadas, corrida.bajas), (0, 0, 0))
        self.assertEqual(dict(Venta.objects.values_list('total', 'pk')), anteriores)

    def test_solapa_totalmente_vacia_nunca_cargada_es_ok(self):
        libro = Workbook()
        libro.active.title = 'Ventas_mostrador'
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        self.assertEqual(importar_cargas(self.cliente, archivo)[0].estado, 'ok')

    def test_confirmar_no_quita_lo_anterior_al_periodo(self):
        self.cargar([self.fila(1), self.fila(2), self.fila(3)])
        corrida = self.cargar([self.fila(2)], confirmar=True)
        self.assertEqual(corrida.bajas, 1)
        self.assertTrue(Movimiento.objects.filter(fecha='2026-11-01').exists())

    def test_historial_registro_inexistente_con_corrida_propia(self):
        corrida = self.cargar([self.fila()])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Cambio.objects.bulk_create([Cambio(cliente=self.cliente, corrida=corrida, tipo='movimiento',
                registro=999999, accion='cambio', antes={}, despues={})])

    def test_correccion_no_toma_un_anterior_a_cobertura(self):
        fila = ['pago', 'SETTLEMENT', 12, '2026-11-01', '', '', '']
        self.cargar([fila], 'mp_movimientos.csv')
        viejo = Movimiento.objects.get()
        fila[2:4] = [13, '2026-11-02']
        corrida = self.cargar([fila], 'mp_movimientos.csv', confirmar=True)
        viejo.refresh_from_db()
        self.assertEqual((viejo.fecha, viejo.monto, viejo.baja_en), (date(2026, 11, 1), 12, None))
        self.assertEqual((corrida.nuevas, corrida.actualizadas), (1, 0))

    def test_encabezado_obligatorio_incluso_vacio_confirmado(self):
        from datos.adaptadores.csv_ecommerce import COLUMNAS
        ejemplos = Path(__file__).parent / 'ejemplos'
        for ejemplo in sorted(ejemplos.glob('*.csv')):
            nombre = ejemplo.name
            columnas = COLUMNAS[nombre]
            archivo = self.carpeta / nombre
            for contenido in ('texto cualquiera', ','.join(sorted(columnas)[1:])):
                archivo.write_text(contenido + '\n')
                corrida = importar_archivo(self.cliente, archivo, confirmar=True)
                self.assertEqual(corrida.estado, 'fallo', nombre)
                self.assertIsNotNone(corrida.original_id)
            archivo.write_text(','.join(sorted(columnas)) + '\n')
            self.assertEqual(importar_archivo(self.cliente, archivo).estado, 'ok', nombre)

    def test_clave_unica_duplicada_rechazo_explicito(self):
        archivo = self.carpeta / 'galicia_saldo.csv'
        archivo.write_text('fecha,saldo\n2026-11-01,10\n2026-11-01,20\n')
        corrida = importar_archivo(self.cliente, archivo)
        self.assertEqual((corrida.estado, corrida.rechazadas, corrida.nuevas), ('fallo', 1, 0))
        self.assertIn('duplicadas: 1; registros 3', corrida.mensaje)

    def test_postgres_inmutable_incluso_manager_base_y_relacion(self):
        from django.db import connection
        self.cargar([self.fila()])
        corrida = self.cargar([], confirmar=True)
        for tabla in ('datos_cambio', 'datos_original'):
            for sql in (f'UPDATE {tabla} SET cliente_id = cliente_id', f'DELETE FROM {tabla}'):
                with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(sql)
        with self.assertRaises(IntegrityError), transaction.atomic():
            corrida.cambio_set.all()._raw_delete('default')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Cambio._base_manager.all().update(accion='otra')

    def test_postgres_no_borra_registro_con_historial(self):
        from django.db import connection
        self.cargar([self.fila()])
        self.cargar([], confirmar=True)
        with self.assertRaises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute('DELETE FROM datos_movimiento')

    def test_reimportacion_consultas_constantes_sin_escrituras_de_filas(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        cantidades = []
        for n in (2, 40):
            filas = [self.fila(1, i) for i in range(n)]
            self.cargar(filas)
            with CaptureQueriesContext(connection) as captura:
                corrida = self.cargar(filas)
            self.assertEqual(corrida.repetidas, n)
            self.assertFalse(any('UPDATE "datos_movimiento"' in q['sql'] for q in captura))
            cantidades.append(len(captura))
        self.assertEqual(*cantidades)

    def test_excel_errores_de_unidad_no_pierden_las_otras(self):
        from unittest.mock import patch
        from datos.adaptadores import cargas_excel as adaptador
        from django.db import OperationalError
        libro = Workbook()
        libro.active.title = 'Ventas_mostrador'
        hoja = libro.create_sheet('Publicidad')
        hoja.append(['periodo', 'plataforma', 'importe'])
        hoja.append(['2026-11', 'Ejemplo', 1])
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        real = adaptador.importar_solapa
        for error in (IndexError, KeyError, TypeError, ValidationError):
            def cargar(*args, **kwargs):
                if kwargs['nombre'] == 'Logistica_flex':
                    raise error('dato privado que no debe salir')
                return real(*args, **kwargs)
            with patch.object(adaptador, 'importar_solapa', side_effect=cargar):
                corridas = importar_cargas(self.cliente, archivo)
            self.assertEqual([c.estado for c in corridas], ['ok', 'fallo', 'ok'])
            self.assertEqual(corridas[1].mensaje, 'No se pudo publicar la unidad completa.')
            self.assertTrue(all(c.original_id and Corrida.objects.filter(pk=c.pk).exists() for c in corridas))
        with patch.object(adaptador, 'importar_solapa', side_effect=OperationalError('conexion')):
            with self.assertRaises(OperationalError):
                importar_cargas(self.cliente, archivo)

    def test_frenos_rangos_miran_estado_inicial_y_baja_compartida_una_vez(self):
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Ejemplo'
        for fila in range(1, 17):
            for col, valor in {1: date(2026, 11, 1), 2: 'Registrada', 8: str(fila), 10: 10, 17: 8}.items():
                hoja.cell(fila, col, valor)
        archivo = self.carpeta / 'ejemplo.xlsx'
        rangos = ['Ejemplo!A1:X4', 'Ejemplo!A1:X16']
        libro.save(archivo)
        clientes = [self.cliente, Cliente.objects.create(codigo='otro', nombre='Otro')]
        for cliente in clientes:
            importar_cargas(cliente, archivo, rangos)
        for fila in range(1, 5):
            for col in range(1, 25):
                hoja.cell(fila, col).value = None
        libro.save(archivo)
        resultados = []
        for cliente, orden in zip(clientes, (rangos, list(reversed(rangos)))):
            cs = importar_cargas(cliente, archivo, orden)[3:]
            resultados.append({c.parametros['rango']: (c.estado, c.bajas) for c in cs})
        self.assertEqual(*resultados)
        self.assertEqual(resultados[0][rangos[0]][0], 'fallo')
        self.assertEqual(resultados[0][rangos[1]], ('ok', 4))
        # Si ambos pasan, la baja de la celda común se aplica y cuenta una vez.
        for col, valor in {1: date(2026, 11, 1), 2: 'Registrada', 8: '1', 10: 10, 17: 8}.items():
            hoja.cell(1, col, valor)
        libro.save(archivo)
        importar_cargas(self.cliente, archivo, rangos)
        for col in range(1, 25):
            hoja.cell(1, col).value = None
        libro.save(archivo)
        cs = importar_cargas(self.cliente, archivo, rangos, confirmar=rangos)[3:]
        self.assertEqual(sum(c.bajas for c in cs), 1)

    def test_excel_error_en_rango_no_frena_el_siguiente(self):
        from unittest.mock import patch
        from datos.adaptadores import cargas_excel as adaptador
        libro = Workbook()
        libro.active.title = 'Ejemplo'
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        real = adaptador.importar_rango
        for error in (IndexError, KeyError, TypeError, ValidationError):
            def cargar(*args, **kwargs):
                if kwargs['referencia'] == 'Ejemplo!A1:X1':
                    raise error('contenido privado')
                return real(*args, **kwargs)
            with patch.object(adaptador, 'importar_rango', side_effect=cargar):
                corridas = importar_cargas(self.cliente, archivo, ['Ejemplo!A1:X1', 'Ejemplo!A2:X2'])
            self.assertEqual([c.estado for c in corridas[-2:]], ['fallo', 'ok'])
            self.assertEqual(corridas[-2].mensaje, 'No se pudo publicar la unidad completa.')
            self.assertTrue(all(c.original_id for c in corridas))

    def test_reimportacion_ventas_consultas_constantes(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        ejemplo = Path(__file__).parent / 'ejemplos/tn_ordenes.csv'
        plantilla = next(csv.DictReader(StringIO(ejemplo.read_text())))
        archivo = self.carpeta / ejemplo.name
        cantidades = []
        for cantidad in (2, 40):
            with archivo.open('w', newline='') as salida:
                escritor = csv.DictWriter(salida, fieldnames=plantilla.keys())
                escritor.writeheader()
                for numero in range(cantidad):
                    escritor.writerow({**plantilla, 'numero_orden': str(numero)})
            importar_archivo(self.cliente, archivo)
            with CaptureQueriesContext(connection) as consultas:
                corrida = importar_archivo(self.cliente, archivo)
            self.assertEqual((corrida.estado, corrida.repetidas), ('ok', cantidad))
            cantidades.append(len(consultas))
        self.assertEqual(*cantidades)

    def test_venta_que_cambia_de_fecha_se_corrige_aunque_la_anterior_quede_fuera(self):
        # El número de orden es único: es la misma venta, no una nueva que choca con la vieja.
        ejemplo = Path(__file__).parent / 'ejemplos/tn_ordenes.csv'
        plantilla = next(csv.DictReader(StringIO(ejemplo.read_text())))
        archivo = self.carpeta / ejemplo.name

        def cargar(dia):
            with archivo.open('w', newline='') as salida:
                escritor = csv.DictWriter(salida, fieldnames=plantilla.keys())
                escritor.writeheader()
                escritor.writerow({**plantilla, 'numero_orden': '1', 'fecha': plantilla['fecha'].replace(plantilla['fecha'][:10], dia)})
            return importar_archivo(self.cliente, archivo, confirmar=True)
        self.assertEqual(cargar('2026-11-01').estado, 'ok')
        corrida = cargar('2026-11-06')
        self.assertEqual((corrida.estado, corrida.actualizadas, corrida.nuevas), ('ok', 1, 0))

    def test_correccion_no_toma_un_posterior_a_cobertura(self):
        # El archivo llega solo hasta el día 6: no sabe nada del movimiento parecido del día 12.
        fila = ['pago', 'SETTLEMENT', 12, '2026-11-12', '', '', '']
        self.cargar([fila], 'mp_movimientos.csv')
        viejo = Movimiento.objects.get()
        fila[2:4] = [13, '2026-11-06']
        corrida = self.cargar([fila], 'mp_movimientos.csv')
        viejo.refresh_from_db()
        self.assertEqual((viejo.fecha, viejo.monto, viejo.baja_en), (date(2026, 11, 12), 12, None))
        self.assertEqual((corrida.nuevas, corrida.actualizadas, corrida.posteriores), (1, 0, 1))

    def test_numero_de_venta_con_espacios_no_pisa_a_otra(self):
        for nombre, campo in (('tn_ordenes.csv', 'numero_orden'), ('ml_ventas.csv', 'id_venta'), ('ml_ventas.csv', 'id_pack')):
            with self.subTest(nombre=nombre, campo=campo):
                cliente = Cliente.objects.create(codigo=f'{nombre[:2]}-{campo}'.replace('_', '-'), nombre='Ejemplo')
                ejemplo = Path(__file__).parent / 'ejemplos' / nombre
                filas = list(csv.DictReader(StringIO(ejemplo.read_text())))
                # Una venta de una sola fila, con producto e importes.
                plantilla = filas[0]
                if nombre.startswith('ml'):
                    producto = {c: filas[1][c] for c in ('sku', 'titulo', 'unidades', 'precio_unitario')}
                    plantilla = {**plantilla, **producto, 'id_pack': ''}
                archivo = self.carpeta / nombre

                def cargar(*numeros):
                    with archivo.open('w', newline='') as salida:
                        escritor = csv.DictWriter(salida, fieldnames=plantilla.keys())
                        escritor.writeheader()
                        escritor.writerows({**plantilla, campo: numero} for numero in numeros)
                    return importar_archivo(cliente, archivo)
                self.assertEqual(cargar('001').estado, 'ok')
                self.assertEqual(cargar(' 001 ').estado, 'ok')
                self.assertEqual(Venta.objects.get(cliente=cliente).id_externo, '001')
                corrida = cargar('001', ' 001 ')
                self.assertEqual((corrida.estado, corrida.nuevas, corrida.actualizadas), ('fallo', 0, 0))
                self.assertEqual(Venta.objects.filter(cliente=cliente).count(), 1)

    def test_excel_duracion_desbordada_no_revierte_el_libro(self):
        # Una duración enorme hace fallar a la biblioteca mientras lee la hoja.
        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Logistica_flex'
        hoja.append(['periodo', 'proveedor', 'importe'])
        hoja.append(['2026-11', 'Ejemplo', 987654321])
        otra = libro.create_sheet('Publicidad')
        otra.append(['periodo', 'plataforma', 'importe'])
        otra.append(['2026-11', 'Ejemplo', 1])
        archivo = self.carpeta / 'ejemplo.xlsx'
        libro.save(archivo)
        with ZipFile(archivo) as entrada:
            partes = {nombre: entrada.read(nombre) for nombre in entrada.namelist()}
        hoja_xml = partes['xl/worksheets/sheet1.xml']
        rota = hoja_xml.replace(b'<c r="C2" t="n"><v>987654321</v>', b'<c r="C2" t="d"><v>PT99999999999H</v>')
        self.assertNotEqual(hoja_xml, rota)
        with ZipFile(archivo, 'w') as salida:
            for nombre, contenido in {**partes, 'xl/worksheets/sheet1.xml': rota}.items():
                salida.writestr(nombre, contenido)
        corridas = importar_cargas(self.cliente, archivo)
        self.assertEqual([c.estado for c in corridas[1:]], ['fallo', 'ok'])
        self.assertTrue(all(c.original_id for c in corridas))

    def test_postgres_no_cambia_numero_ni_cliente_de_un_registro_con_historial(self):
        self.cargar([self.fila(1), self.fila(2)])
        self.cargar([self.fila(1)], confirmar=True)
        otro = Cliente.objects.create(codigo='otro', nombre='Otro ejemplo')
        con_historial = Movimiento.todos.filter(pk=Cambio.objects.get().registro)
        for cambio in ({'id': 999999}, {'cliente': otro}):
            with self.subTest(cambio=list(cambio)), self.assertRaisesMessage(IntegrityError, 'tiene historial'), transaction.atomic():
                con_historial.update(**cambio)
        # Un cambio legítimo sigue pasando.
        self.assertEqual(con_historial.update(monto=5, cliente=self.cliente), 1)

    def test_no_se_puede_pasar_historial_a_otra_corrida(self):
        self.cargar([self.fila()])
        self.cargar([], confirmar=True)
        otra = self.cargar([])
        with self.assertRaises((IntegrityError, ValidationError)), transaction.atomic():
            otra.cambio_set.add(Cambio.objects.get())
