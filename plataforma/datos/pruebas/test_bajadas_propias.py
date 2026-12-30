"""Ejemplos inventados: ninguna prueba consulta internet ni carpetas de clientes."""
import csv
import io
import json
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, SimpleTestCase, TransactionTestCase
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from xlrd import XLRDError

from datos import bajadas as b, models as m
from datos.conectores.preparar import preparar, preparar_galicia, Fallo, cuenta as cuenta_normal
from datos.integridad import ArchivoMemoria
from datos.adaptadores.csv_ecommerce import importar_archivo
from datos.estado_bajadas import semaforo
from datos.verificacion import verificar

AHORA = datetime(2026, 12, 20, 10, tzinfo=ZoneInfo('America/Argentina/Buenos_Aires'))
DOLAR = b'fecha,compra,venta,fuente\r\n2026-12-19,10,11,argentinadatos\r\n'
MOV = b'fecha,concepto,referencia,importe,saldo,tipo\r\n2026-12-19,Ejemplo,R,10,20,otro\r\n'
SALDO = b'fecha,saldo\r\n2026-12-19,20\r\n'


def respuesta(archivos=None, ok=True):
    return archivos or {'dolar.csv': DOLAR}, dict(ok=ok, filas=1, desde='2026-12-19', hasta='2026-12-19', motivo='')


class BajadasPrueba(TestCase):
    def setUp(self):
        self.cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        self.bajada = m.Bajada.objects.create(cliente=self.cliente, fuente='dolar', activa=True)
        # Una llamada accidental a red falla inmediatamente, también dentro de las ingestas.
        self.red = patch('urllib.request.urlopen', side_effect=AssertionError('Sin red en pruebas'))
        self.red.start()
        self.addCleanup(self.red.stop)

    def correr(self, archivos=None, ok=True, **kwargs):
        with patch.object(b, 'preparar', return_value=respuesta(archivos, ok)):
            return b.correr(self.bajada, ahora=AHORA, **kwargs)

    def importar(self, nombre, contenido):
        return importar_archivo(self.cliente, ArchivoMemoria(nombre, contenido))

    def test_exito_repetida_y_recuperacion(self):
        self.assertTrue(self.correr()[0])
        self.assertEqual(m.Original.objects.count(), 1)
        self.assertIn('Repetida', self.correr(forzar=True)[1])
        self.assertEqual(m.Original.objects.count(), 1)
        self.bajada.refresh_from_db()
        self.assertEqual(timezone.localtime(self.bajada.proximo_intento).hour, 7)
        self.assertEqual(timezone.localtime(self.bajada.proximo_intento).minute, 30)
        with patch.object(b, 'preparar', side_effect=OSError('dato privado')):
            self.assertFalse(b.correr(self.bajada, ahora=AHORA, forzar=True)[0])
        self.assertTrue(self.correr(forzar=True)[0])
        self.bajada.refresh_from_db()
        self.assertEqual(self.bajada.fallos_seguidos, 0)
        self.assertEqual(m.Cotizacion.objects.count(), 1)
        for completo in (False, True):
            resultado = verificar(self.cliente, completo=completo)
            self.assertTrue(resultado[0], resultado)

    def test_escalones_sin_filtrar_excepcion(self):
        with patch.object(b, 'preparar', side_effect=OSError('texto privado /ruta')), patch.object(b.timezone, 'now', return_value=AHORA):
            for minutos in (5, 15, 45, 120, 120):
                ok, mensaje = b.correr(self.bajada, ahora=AHORA, forzar=True)
                self.assertFalse(ok)
                self.assertNotIn('privado', mensaje)
                self.bajada.refresh_from_db()
                self.assertEqual(self.bajada.proximo_intento, AHORA + timedelta(minutes=minutos))

    def test_inactiva_y_espera_no_consultan(self):
        self.bajada.activa = False
        self.bajada.save()
        with patch.object(b, 'preparar') as preparar_mock:
            self.assertIsNone(b.correr(self.bajada, ahora=AHORA)[0])
            preparar_mock.assert_not_called()
        self.bajada.activa = True
        self.bajada.proximo_intento = AHORA + timedelta(days=1)
        self.bajada.save()
        with patch.object(b, 'preparar') as preparar_mock:
            self.assertIsNone(b.correr(self.bajada, ahora=AHORA)[0])
            preparar_mock.assert_not_called()

    def test_ok_falso_no_publica(self):
        self.assertFalse(self.correr(ok=False)[0])
        self.assertFalse(m.Original.objects.exists())
        self.assertFalse(m.Cotizacion.objects.exists())

    def test_sin_original_y_original_incompleto(self):
        self.importar('dolar.csv', DOLAR)
        self.importar('dolar.csv', DOLAR.replace(b'19', b'18'))
        with self.assertRaisesMessage(b.Fallo, 'CSV completo'):
            b.historia(self.cliente, 'dolar')
        otro = m.Cliente.objects.create(codigo='otro', nombre='Otro ejemplo')
        m.Cotizacion.objects.create(cliente=otro, origen='dolar.csv', fecha='2026-12-19',
            tipo='oficial', moneda='ARS', moneda_base='USD', compra=10, venta=11, fuente='ejemplo')
        with self.assertRaises(b.Fallo):
            b.historia(otro, 'dolar')

    def test_dos_archivos_revierten_y_guardan_fallidos(self):
        self.bajada.fuente = 'galicia'
        self.bajada.save()
        archivos = {'galicia_movimientos.csv': MOV, 'galicia_saldo.csv': b'fecha,saldo\n2026-12-19,invalido\n'}
        self.assertFalse(self.correr(archivos)[0])
        self.assertFalse(m.Movimiento.objects.exists())
        self.assertFalse(m.SaldoDiario.objects.exists())
        self.assertEqual(m.Original.objects.count(), 2)
        corridas = m.Corrida.objects.filter(es_control=False)
        self.assertEqual(corridas.count(), 2)
        for c in corridas:
            self.assertEqual(c.estado, 'fallo')
            self.assertEqual((c.nuevas, c.actualizadas, c.bajas), (0, 0, 0))

    def test_freno_y_confirmacion_del_original(self):
        self.correr()
        vacio = b'fecha,compra,venta,fuente\r\n'
        self.assertFalse(self.correr({'dolar.csv': vacio}, forzar=True)[0])
        rechazada = m.Corrida.objects.filter(es_control=False, estado='fallo').latest('pk')
        self.assertEqual(m.Cotizacion.objects.count(), 1)
        call_command('bajada', cliente='ejemplo', fuente='dolar', confirmar_bajas=rechazada.pk, stdout=io.StringIO())
        self.assertEqual(m.Cotizacion.objects.count(), 0)
        self.assertTrue(m.RegistroAcceso.objects.filter(accion='bajada_confirmar_bajas').exists())
        with self.assertRaises(CommandError):
            call_command('bajada', cliente='ejemplo', fuente='dolar', confirmar_bajas=rechazada.pk)

    def test_confirmacion_galicia_no_autoriza_al_companero(self):
        self.bajada.fuente = 'galicia'
        self.bajada.save()
        self.assertTrue(self.correr({'galicia_movimientos.csv': MOV, 'galicia_saldo.csv': SALDO})[0])
        self.assertEqual(set(b.historia(self.cliente, 'galicia')), {'galicia_movimientos.csv', 'galicia_saldo.csv'})
        vacios = {'galicia_movimientos.csv': MOV.splitlines(keepends=True)[0],
                  'galicia_saldo.csv': SALDO.splitlines(keepends=True)[0]}
        self.assertFalse(self.correr(vacios, forzar=True)[0])
        c = m.Corrida.objects.filter(fuente='galicia_movimientos.csv', estado='fallo').latest('pk')
        self.assertFalse(b.confirmar_bajas(self.bajada, c.pk))
        self.assertEqual(m.Movimiento.objects.count(), 1)
        self.assertEqual(m.SaldoDiario.objects.count(), 1)

    def test_importacion_mac_y_pausa(self):
        self.correr(ok=False)
        control = json.dumps({'corrida': AHORA.isoformat(), 'fuentes': {
            'dolar': dict(ok=True, filas=1, desde='2026-12-19', hasta='2026-12-19')}}).encode()
        self.importar('control.json', control)
        c = m.Corrida.objects.get(es_control=True, fuente='dolar')
        self.assertEqual(c.estado, 'fallo')
        with TemporaryDirectory() as carpeta:
            Path(carpeta, 'dolar.csv').write_bytes(DOLAR)
            salida = io.StringIO()
            call_command('importar_csv', cliente='ejemplo', carpeta=carpeta, stdout=salida)
            self.assertIn('dolar.csv: omitido', salida.getvalue())
            self.assertFalse(m.Cotizacion.objects.exists())
        call_command('bajada', cliente='ejemplo', fuente='dolar', pausar=True, stdout=io.StringIO())
        c.refresh_from_db()
        self.assertEqual(semaforo('dolar', c, None, [], AHORA)[0], 'amarillo')
        self.importar('control.json', control)
        c.refresh_from_db()
        self.assertTrue(c.detalle_control.get('pausada'))
        datos = json.loads(control)
        datos['corrida'] = (timezone.now() + timedelta(minutes=1)).isoformat()
        self.importar('control.json', json.dumps(datos).encode())
        c.refresh_from_db()
        self.assertEqual(c.estado, 'ok')
        self.assertNotIn('origen', c.detalle_control)

    def test_aislamiento_y_comparacion_sin_escrituras(self):
        self.correr()
        otro = m.Cliente.objects.create(codigo='otro', nombre='Otro ejemplo')
        self.assertEqual(b.historia(otro, 'dolar'), {})
        with self.assertNumQueries(1):
            resultado = b.comparar(self.cliente, 'dolar.csv', DOLAR.replace(b',11,', b',12,'))
        self.assertEqual(resultado['fechas'][0]['difieren'], 1)
        self.assertEqual(m.Original.objects.count(), 1)
        resultado = b.comparar(self.cliente, 'dolar.csv', DOLAR.replace(b'19', b'18'))
        self.assertFalse(resultado['fechas'])
        self.assertEqual(resultado['solo_base'], ['2026-12-19'])

    def test_comparacion_cuenta_repeticiones(self):
        self.importar('galicia_movimientos.csv', MOV + MOV.splitlines(keepends=True)[1])
        r = b.comparar(self.cliente, 'galicia_movimientos.csv', MOV)['fechas'][0]
        self.assertEqual((r['coinciden'], r['sobran']), (1, 1))
        r = b.comparar(self.cliente, 'galicia_movimientos.csv', MOV + MOV.splitlines(keepends=True)[1]*2)['fechas'][0]
        self.assertEqual(r['faltan'], 1)

    def test_galicia_en_proceso_real_y_verificacion(self):
        self.bajada.fuente = 'galicia'
        self.bajada.save()
        real_run = subprocess.run
        with TemporaryDirectory() as carpeta:
            _, cfg = ConectoresPrueba.galicia(self, carpeta)
            def ejecutar(args, **kwargs):
                self.assertNotIn('FINAUTO_DB_URL', kwargs['env'])
                ruta = Path(args[-1]) / 'pedido.json'
                pedido = json.loads(ruta.read_text())
                pedido['configuracion'] = cfg
                ruta.write_text(json.dumps(pedido))
                return real_run(args, **kwargs)
            with patch.object(b.subprocess, 'run', side_effect=ejecutar):
                self.assertTrue(b.correr(self.bajada, ahora=AHORA)[0])
                self.assertTrue(b.correr(self.bajada, ahora=AHORA, forzar=True)[0])
        self.assertEqual(m.Movimiento.objects.count(), 2)
        self.assertEqual(m.Original.objects.count(), 2)
        for completo in (False, True):
            resultado = verificar(self.cliente, completo=completo)
            self.assertTrue(resultado[0], resultado)

    def test_confirmar_galicia_recupera_los_dos_originales(self):
        self.bajada.fuente = 'galicia'
        self.bajada.save()
        self.correr({'galicia_movimientos.csv': MOV, 'galicia_saldo.csv': SALDO})
        archivos = {'galicia_movimientos.csv': MOV.splitlines(keepends=True)[0], 'galicia_saldo.csv': SALDO.replace(b',20', b',35')}
        self.assertFalse(self.correr(archivos, forzar=True)[0])
        c = m.Corrida.objects.filter(fuente='galicia_movimientos.csv', estado='fallo').latest('pk')
        self.bajada.activa = False
        self.bajada.save()
        with patch.object(b, 'preparar', side_effect=AssertionError('No releer carpeta')):
            self.assertTrue(b.confirmar_bajas(self.bajada, c.pk))
        self.assertEqual(m.Movimiento.objects.count(), 0)
        self.assertEqual(m.SaldoDiario.objects.count(), 1)
        self.assertEqual(m.SaldoDiario.objects.get().saldo, 35)
        self.assertTrue(m.Corrida.objects.get(es_control=True, fuente='galicia').detalle_control['pausada'])

    def test_historia_cambiada_durante_espera_no_se_pisa(self):
        self.correr()
        cambiado = DOLAR.replace(b',11,', b',12,')
        def preparar_mock(*args):
            self.importar('dolar.csv', cambiado)
            return respuesta()
        with patch.object(b, 'preparar', side_effect=preparar_mock):
            ok, motivo = b.correr(self.bajada, ahora=AHORA, forzar=True)
        self.assertFalse(ok)
        self.assertIn('cambió', motivo)
        self.assertEqual(m.Cotizacion.objects.get().venta, 12)

    def test_acciones_y_fuente_aislada(self):
        antes = m.RegistroAcceso.objects.count()
        call_command('bajada', cliente='ejemplo', fuente='dolar_tipos', activar=True, stdout=io.StringIO())
        otra = m.Bajada.objects.get(fuente='dolar_tipos')
        self.assertTrue(otra.activa)
        otra.proximo_intento = AHORA + timedelta(days=1)
        otra.save()
        call_command('bajada', cliente='ejemplo', fuente='dolar_tipos', reintentar=True, stdout=io.StringIO())
        otra.refresh_from_db()
        self.assertIsNone(otra.proximo_intento)
        self.assertEqual(m.RegistroAcceso.objects.count(), antes + 2)
        self.bajada.refresh_from_db()
        self.assertIsNone(self.bajada.ultimo_intento)

    def test_comparar_comando_no_deja_rastro(self):
        self.correr()
        with TemporaryDirectory() as carpeta:
            for nombre, contenido in {'dolar.csv': DOLAR, 'dolar_tipos.csv': b'fecha,tipo,compra,venta,fuente\n',
                                      'galicia_movimientos.csv': MOV, 'galicia_saldo.csv': SALDO}.items():
                Path(carpeta, nombre).write_bytes(contenido)
            antes = {modelo: modelo.objects.count() for modelo in (m.Corrida, m.Cuenta, m.Original, m.Cambio)}
            call_command('comparar_bajadas', cliente='ejemplo', carpeta=carpeta, stdout=io.StringIO())
            Path(carpeta, 'dolar.csv').write_bytes(DOLAR.replace(b',11,', b',12,'))
            with self.assertRaises(CommandError):
                call_command('comparar_bajadas', cliente='ejemplo', carpeta=carpeta, stdout=io.StringIO())
            self.assertEqual(antes, {modelo: modelo.objects.count() for modelo in antes})

    def test_historia_y_comparacion_distinguen_cuenta_y_moneda(self):
        self.importar('galicia_movimientos.csv', MOV)
        for identificador, moneda in (('otra', 'ARS'), ('galicia-principal', 'USD')):
            with self.subTest(identificador=identificador, moneda=moneda):
                cuenta, _ = m.Cuenta.objects.get_or_create(cliente=self.cliente, identificador=identificador, defaults={'moneda': moneda})
                m.Cuenta.objects.filter(pk=cuenta.pk).update(moneda=moneda)
                m.Movimiento.objects.update(cuenta=cuenta)
                with self.assertRaisesMessage(b.Fallo, 'CSV completo'):
                    b.historia(self.cliente, 'galicia')
                r = b.comparar(self.cliente, 'galicia_movimientos.csv', MOV)['fechas'][0]
                self.assertEqual((r['coinciden'], r['difieren']), (0, 1))

    def test_no_confirmar_companero_ni_rechazo_ajeno_a_bajas(self):
        self.bajada.fuente = 'galicia'
        self.bajada.save()
        self.correr({'galicia_movimientos.csv': MOV, 'galicia_saldo.csv': SALDO})
        self.correr({'galicia_movimientos.csv': MOV.splitlines(keepends=True)[0],
                     'galicia_saldo.csv': SALDO}, forzar=True)
        companera = m.Corrida.objects.filter(fuente='galicia_saldo.csv', estado='fallo').latest('pk')
        with self.assertRaisesMessage(b.Fallo, 'no originó'):
            b.confirmar_bajas(self.bajada, companera.pk)
        self.correr({'galicia_movimientos.csv': MOV, 'galicia_saldo.csv': b'fecha,saldo\n2026-12-19,invalido\n'}, forzar=True)
        invalida = m.Corrida.objects.filter(fuente='galicia_saldo.csv', estado='fallo').latest('pk')
        with self.assertRaisesMessage(b.Fallo, 'no originó'):
            b.confirmar_bajas(self.bajada, invalida.pk)

    def test_motivo_del_segundo_archivo_llega_a_salida_y_panel(self):
        self.bajada.fuente = 'galicia'
        self.bajada.save()
        self.correr({'galicia_movimientos.csv': MOV, 'galicia_saldo.csv': SALDO})
        ok, motivo = self.correr({'galicia_movimientos.csv': MOV,
                                 'galicia_saldo.csv': SALDO.splitlines(keepends=True)[0]}, forzar=True)
        self.assertFalse(ok)
        self.assertIn('La unidad vino vacía', motivo)
        self.assertNotIn('otro archivo', motivo)
        self.bajada.refresh_from_db()
        self.assertEqual(self.bajada.motivo, motivo)
        self.assertEqual(m.Corrida.objects.get(es_control=True, fuente='galicia').detalle_control['motivo'], motivo)
        self.assertEqual(m.SaldoDiario.objects.get().saldo, 20)

    def test_espera_desde_el_fin_del_fallo(self):
        fin = AHORA + timedelta(minutes=5)
        with patch.object(b.timezone, 'now', return_value=fin):
            self.correr(ok=False)
        self.bajada.refresh_from_db()
        self.assertEqual(self.bajada.ultimo_intento, AHORA)
        self.assertEqual(self.bajada.proximo_intento, fin + timedelta(minutes=5))
        self.assertEqual(m.Corrida.objects.get(es_control=True).fin, fin)

    def test_reactivar_quita_pausa_y_espera_primera_corrida(self):
        for accion in ('pausar', 'activar'):
            call_command('bajada', cliente='ejemplo', fuente='dolar', **{accion: True}, stdout=io.StringIO())
        control = m.Corrida.objects.get(es_control=True)
        self.assertNotIn('pausada', control.detalle_control)
        color, motivo = semaforo('dolar', control, None, [], AHORA)
        self.assertEqual(color, 'amarillo')
        self.assertIn('primera corrida', motivo)
        self.correr()
        control.refresh_from_db()
        self.assertNotIn('esperando', control.detalle_control)

    def test_comparar_resume_limita_y_continua_tras_csv_invalido(self):
        filas = [dict(fecha=f'2026-11-{i:02}', coinciden=1, faltan=1, sobran=0, difieren=0) for i in range(1, 26)]
        resultado = dict(fechas=filas + [dict(fecha='2026-11-30', coinciden=2, faltan=0, sobran=0, difieren=0)], solo_base=[], solo_archivo=[])
        with TemporaryDirectory() as carpeta:
            for nombre in ('dolar.csv', 'dolar_tipos.csv', 'galicia_movimientos.csv', 'galicia_saldo.csv'):
                Path(carpeta, nombre).write_bytes(b'')
            salida = io.StringIO()
            with patch('datos.management.commands.comparar_bajadas.comparar', side_effect=[csv.Error(), resultado, resultado, resultado]) as comparar:
                with self.assertRaises(CommandError):
                    call_command('comparar_bajadas', cliente='ejemplo', carpeta=carpeta, stdout=salida)
            self.assertEqual(comparar.call_count, 4)
            texto = salida.getvalue()
            self.assertIn('26 fechas comparadas; 27 coinciden, 25 faltan', texto)
            self.assertEqual(texto.count('y 5 más'), 3)
            self.assertNotIn('2026-11-21', texto)
            self.assertNotIn('2026-11-30', texto)


class ConectoresPrueba(SimpleTestCase):
    def test_dolar_sin_nuevos_y_respuesta_invalida(self):
        from ingestas import dolar
        with TemporaryDirectory() as carpeta, patch('urllib.request.urlopen', side_effect=AssertionError('Sin red')):
            ruta = Path(carpeta)
            (ruta/'dolar.csv').write_bytes(DOLAR)
            with patch.object(dolar, '_consultar', return_value=b'[]'):
                with self.assertRaisesMessage(Fallo, 'no agregó'):
                    preparar('dolar', ruta, date(2026,12,18), date(2026,12,19), None)
                archivos, resumen = preparar('dolar', ruta, date(2026,12,19), date(2026,12,19), None)
                self.assertTrue(resumen['ok'])
                self.assertEqual(archivos['dolar.csv'], DOLAR)
            with patch.object(dolar, '_consultar', return_value=b'{}'):
                with self.assertRaises(dolar.ml.ErrorDatos):
                    preparar('dolar', ruta, date(2026,12,19), date(2026,12,19), None)

    def test_dolar_tipos_primera_vez(self):
        from ingestas import dolar
        datos = [dict(fecha='2026-12-19', casa=tipo, compra=10, venta=11) for tipo in ('oficial','bolsa','blue')]
        with TemporaryDirectory() as carpeta, patch.object(dolar, '_consultar', return_value=json.dumps(datos).encode()):
            archivos, resumen = preparar('dolar_tipos', Path(carpeta), date(2026,12,19), date(2026,12,19), None)
            self.assertEqual(resumen['filas'], 3)
            self.assertIn(b'mep', archivos['dolar_tipos.csv'])

    def galicia(self, carpeta, cuenta='123-4'):
        ruta = Path(carpeta)
        banco = ruta/'fuente'
        banco.mkdir()
        trabajo = ruta/'trabajo'
        trabajo.mkdir()
        datos = dict(fecha='2026-12-19', generado='2026-12-19T10:00:00',
                     empresas=[dict(cuenta=cuenta, saldo_actual=20)])
        for dia in ('19', '20'):
            datos['empresas'][0]['archivo_extracto'] = f'Ejemplo 2026-12-{dia}.xlsx'
            (banco/f'_SALDOS_Galicia_ejemplo_{dia}.json').write_text(json.dumps(datos))
            libro = Workbook()
            hoja = libro.active
            hoja.append(['Fecha', 'Descripción', 'Débitos', 'Créditos', 'Saldo', 'Número de Comprobante'])
            for _ in range(2):
                hoja.append([datetime(2026,12,19), 'Ejemplo', 0, 10, 20, 'R'])
            libro.save(banco/f'Ejemplo 2026-12-{dia}.xlsx')
        return trabajo, dict(carpeta_drive_destino=str(banco), prefijo_archivo='Ejemplo', cuenta='123-4')

    def test_galicia_duplicados_superpuestos_y_historia(self):
        for historia, primero, segundo in ((1, 3, 2), (4, 1, 2), (1, 2, 4)):
            with self.subTest(cantidades=(historia, primero, segundo)), TemporaryDirectory() as carpeta:
                trabajo, cfg = self.galicia(carpeta)
                (trabajo/'galicia_movimientos.csv').write_bytes(MOV.splitlines(keepends=True)[0] + MOV.splitlines(keepends=True)[1]*historia)
                for dia, cantidad in (('19', primero), ('20', segundo)):
                    ruta = Path(cfg['carpeta_drive_destino'], f'Ejemplo 2026-12-{dia}.xlsx')
                    libro = load_workbook(ruta)
                    hoja = libro.active
                    fila = [c.value for c in hoja[2]]
                    hoja.delete_rows(2, hoja.max_row)
                    for _ in range(cantidad):
                        hoja.append(fila)
                    libro.save(ruta)
                archivos, resumen = preparar_galicia(trabajo, cfg, date(2026,12,20))
                self.assertEqual(resumen['filas'], max(historia, primero, segundo))
                self.assertEqual(len(list(csv.DictReader(io.StringIO(archivos['galicia_movimientos.csv'].decode())))), max(historia, primero, segundo))

    def test_saldo_sin_su_excel_no_se_publica(self):
        with TemporaryDirectory() as carpeta:
            trabajo, cfg = self.galicia(carpeta)
            Path(cfg['carpeta_drive_destino'], 'Ejemplo 2026-12-20.xlsx').unlink()
            with self.assertRaisesMessage(Fallo, 'Falta el extracto'):
                preparar_galicia(trabajo, cfg, date(2026,12,20))

    def test_cuenta_enmascarada_o_ambigua_se_rechaza(self):
        for cuenta in ('***123-4', 'XX123-4', '123-4 o 123-4'):
            with self.subTest(cuenta=cuenta), TemporaryDirectory() as carpeta:
                trabajo, cfg = self.galicia(carpeta, cuenta)
                with self.assertRaisesMessage(Fallo, 'cuenta'):
                    preparar_galicia(trabajo, cfg, date(2026,12,20))

    def test_cuenta_numerica_con_decimales_se_rechaza(self):
        # Astra: 123.0 en el JSON no puede pasar como la cuenta 123-0.
        for valor in (123.0, 1230.0, True):
            with self.subTest(valor=valor), self.assertRaisesMessage(Fallo, 'cuenta'):
                cuenta_normal(valor)
        self.assertEqual(cuenta_normal('123-0'), cuenta_normal(1230))

    def test_cambio_de_anio_exige_historia_para_excel_sin_json(self):
        for respaldado in (True, False):
            with self.subTest(respaldado=respaldado), TemporaryDirectory() as carpeta:
                trabajo, cfg = self.galicia(carpeta)
                banco = Path(cfg['carpeta_drive_destino'])
                libro = load_workbook(banco/'Ejemplo 2026-12-20.xlsx')
                for fila in libro.active.iter_rows(min_row=2):
                    fila[0].value = datetime(2025, 12, 19)
                libro.save(banco/'Ejemplo 2025-12-20.xlsx')
                if respaldado:
                    (trabajo/'galicia_movimientos.csv').write_bytes((MOV + MOV.splitlines(keepends=True)[1]).replace(b'2026', b'2025'))
                    self.assertTrue(preparar_galicia(trabajo, cfg, date(2026,12,20))[1]['ok'])
                else:
                    with self.assertRaisesMessage(Fallo, 'historia completa'):
                        preparar_galicia(trabajo, cfg, date(2026,12,20))

    def test_galicia_cuenta_equivocada_y_desconocida(self):
        for cuenta in ('999-0', ''):
            with self.subTest(cuenta=cuenta), TemporaryDirectory() as carpeta:
                trabajo, cfg = self.galicia(carpeta, cuenta)
                with self.assertRaisesMessage(Fallo, 'cuenta'):
                    preparar_galicia(trabajo, cfg, date(2026,12,20))

    def test_galicia_no_adivina_empresa_ni_extracto(self):
        for caso in ('empresas', 'archivo'):
            with self.subTest(caso=caso), TemporaryDirectory() as carpeta:
                trabajo, cfg = self.galicia(carpeta)
                ruta = next(Path(cfg['carpeta_drive_destino']).glob('*.json'))
                datos = json.loads(ruta.read_text())
                if caso == 'empresas':
                    datos['empresas'].append(dict(cuenta='123-4', saldo_actual=30))
                else:
                    datos['empresas'][0]['archivo_extracto'] = 'otro.xlsx'
                ruta.write_text(json.dumps(datos))
                with self.assertRaises(Fallo):
                    preparar_galicia(trabajo, cfg, date(2026,12,20))

    def test_galicia_archivo_roto_y_resumen_falso(self):
        with TemporaryDirectory() as carpeta:
            trabajo, cfg = self.galicia(carpeta)
            Path(cfg['carpeta_drive_destino'], 'Ejemplo 2026-12-20.xlsx').write_bytes(b'roto')
            with self.assertRaises(XLRDError):  # El lector mira el contenido: si no es un Excel nuevo, prueba con el viejo.
                preparar_galicia(trabajo, cfg, date(2026,12,20))
        with TemporaryDirectory() as carpeta:
            trabajo, cfg = self.galicia(carpeta)
            with self.assertRaisesMessage(Fallo, 'reciente'):
                preparar_galicia(trabajo, cfg, date(2026,12,30))

    def test_cuelgue_real_se_mata_y_borra_temporal(self):
        real_run = subprocess.run
        carpetas = []
        def colgado(args, **kwargs):
            carpeta = Path(args[-1])
            carpetas.append(carpeta)
            self.assertEqual(carpeta.stat().st_mode & 0o777, 0o700)
            return real_run([sys.executable, '-c', 'import time; time.sleep(60)'], **kwargs)
        with patch.object(b.subprocess, 'run', side_effect=colgado):
            with self.assertRaisesMessage(b.Fallo, 'tiempo máximo'):
                b.preparar(m.Cliente(codigo='ejemplo'), 'dolar', {}, AHORA, limite=.1)
        self.assertTrue(all(not p.exists() for p in carpetas))

    def test_temporal_borrado_ante_fallo(self):
        carpetas = []
        def falla(args, **kwargs):
            carpetas.append(Path(args[-1]))
            raise subprocess.CalledProcessError(1, args)
        with patch.object(b.subprocess, 'run', side_effect=falla):
            with self.assertRaises(b.Fallo):
                b.preparar(m.Cliente(codigo='ejemplo'), 'dolar', {}, AHORA)
        self.assertTrue(all(not p.exists() for p in carpetas))


class ConcurrenciaPrueba(TransactionTestCase):
    def test_segunda_conexion_se_retira_y_libera(self):
        from datos.auditoria import conexion_independiente
        cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        bajada = m.Bajada.objects.create(cliente=cliente, fuente='dolar', activa=True)
        with conexion_independiente() as otra:
            otra.execute('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [f'bajada:{cliente.pk}:dolar'])
            with patch.object(b, 'preparar') as preparacion:
                self.assertIsNone(b.correr(bajada, ahora=AHORA)[0])
                preparacion.assert_not_called()
        with b.candado(cliente, 'dolar') as tomado:
            self.assertTrue(tomado)

    def test_red_fuera_de_transaccion_y_sigue_otra_fuente(self):
        cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        for fuente in ('dolar', 'dolar_tipos'):
            m.Bajada.objects.create(cliente=cliente, fuente=fuente, activa=True)
        llamadas = []
        preparar_real, ejecutar_real = b.preparar, subprocess.run
        def colgado(args, **kwargs):
            return ejecutar_real([sys.executable, '-c', 'import time; time.sleep(60)'], **kwargs)
        def preparar_mock(cliente, fuente, anteriores, ahora):
            self.assertFalse(connection.in_atomic_block)
            llamadas.append(fuente)
            if fuente == 'dolar':
                with patch.object(b.subprocess, 'run', side_effect=colgado):
                    return preparar_real(cliente, fuente, anteriores, ahora, limite=.1)
            return respuesta({'dolar_tipos.csv': DOLAR.replace(b'fecha,', b'fecha,tipo,').replace(b'19,', b'19,oficial,')})
        with patch.object(b, 'preparar', side_effect=preparar_mock):
            with self.assertRaises(CommandError):
                call_command('correr_bajadas', cliente='ejemplo', stdout=io.StringIO())
        self.assertEqual(llamadas, ['dolar', 'dolar_tipos'])
        self.assertEqual(m.Cotizacion.objects.count(), 1)

    def test_migracion_ida_y_vuelta(self):
        anterior = [('datos', '0011_protecciones_seguridad')]
        actual = [('datos', '0012_bajada')]
        try:
            MigrationExecutor(connection).migrate(anterior)
            MigrationExecutor(connection).migrate(actual)
            cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
            self.assertFalse(m.Bajada.objects.create(cliente=cliente, fuente='galicia').activa)
            MigrationExecutor(connection).migrate(anterior)
            self.assertTrue(m.Cliente.objects.filter(pk=cliente.pk).exists())
        finally:
            ejecutor = MigrationExecutor(connection)
            ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
