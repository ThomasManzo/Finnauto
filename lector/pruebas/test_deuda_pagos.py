"""Pagos y ajustes con ejemplos inventados, sin Drive ni red."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl
from lector import deuda_bancaria as deuda
from clientes.navar.herramientas import vigilante

D = dt.date


def cuota(importe=1000000, fecha=D(2026, 10, 1)):
    return {'Banco': 'GALICIA', 'Linea / Producto': 'Préstamo ejemplo', 'Nro Cuota': 1,
            'Fecha Vencimiento': fecha, 'Importe Capital': importe, 'Importe Interes': 0,
            'Estado': 'Pendiente', 'Observaciones': ''}


def pago(importe, fecha=D(2026, 10, 25), tipo='prestamo', banco='GALICIA'):
    return dict(banco=banco, fecha=fecha, importe=-importe, concepto=tipo, tipo=tipo)


def cruzar(cuotas, pagos, desde=D(2026, 9, 1)):
    deuda._cruzar_con_pagos(cuotas, pagos, D(2026, 11, 1), {}, desde, [])
    return [c['Estado'] for c in cuotas]


class Pagos(unittest.TestCase):
    def test_tardio_y_partido(self):
        c = cuota()
        self.assertEqual(cruzar([c], [pago(1036000)]), ['Pagado'])
        c = cuota(800000)
        self.assertEqual(cruzar([c], [pago(650000), pago(148000)]), ['Pagado'])
        self.assertIn('$650.000', c['Observaciones'])
        self.assertIn('$148.000', c['Observaciones'])
        self.assertIn('25/10/2026', c['Observaciones'])

    def test_limites(self):
        for pg in [pago(1120001, D(2026, 12, 20)), pago(1050000, D(2026, 9, 30)),
                   pago(1000000, D(2026, 9, 25)), pago(960000)]:
            with self.subTest(pg=pg):
                self.assertEqual(cruzar([cuota()], [pg]), ['Pendiente'])
        self.assertEqual(cruzar([cuota()], [pago(1000000)], D(2026, 10, 25)), ['Pendiente'])
        self.assertEqual(cruzar([cuota(fecha=D(2026, 11, 9))], [pago(1000000, D(2026, 11, 9))]), ['Pendiente'])

    def test_mas_vieja_y_sin_reuso(self):
        nuevas = [cuota(fecha=D(2026, 10, 15)), cuota()]
        self.assertEqual(cruzar(nuevas, [pago(1000000)]), ['Pendiente', 'Pagado'])
        self.assertEqual(cruzar([cuota(800000), cuota(800000)], [pago(650000), pago(148000)]), ['Pagado', 'Pendiente'])

    def test_no_sumar_tarjeta_otro_dia_u_otro_banco(self):
        for pg in [pago(148000, tipo='tarjeta'), pago(148000, D(2026, 10, 24)), pago(148000, banco='BBVA')]:
            self.assertEqual(cruzar([cuota(800000)], [pago(650000), pg]), ['Pendiente'])

    def test_individuales_antes_de_sumas(self):
        cs = [cuota(800000), cuota(650000)]
        self.assertEqual(cruzar(cs, [pago(650000), pago(150000)]), ['Pendiente', 'Pagado'])

    def test_mejor_combinacion_y_tres_debitos(self):
        c = cuota(800000)
        self.assertEqual(cruzar([c], [pago(600000), pago(190000), pago(200000)]), ['Pagado'])
        self.assertNotIn('$190.000', c['Observaciones'])
        self.assertEqual(cruzar([cuota(800000)], [pago(300000), pago(300000), pago(200000)]), ['Pagado'])


class Archivos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.raiz = Path(self.tmp.name)
        self.mapa = self.raiz / 'mapa.xlsx'
        self.mapa.write_bytes(b'mapa inventado')
        self.ajuste = self.raiz / 'ajustes.json'

    def test_ajustes(self):
        self.assertFalse(deuda.leer_ajuste(self.mapa))
        for valor in [True, False]:
            self.ajuste.write_text(json.dumps({'sin_debito_automatico': valor}))
            self.assertEqual(deuda.leer_ajuste(self.mapa), valor)
        for texto in ['{roto', '[]', '{"sin_debito_automatico": "false"}']:
            self.ajuste.write_text(texto)
            with self.assertRaisesRegex(ValueError, 'ajustes.json'):
                deuda.leer_ajuste(self.mapa)
        with patch('sys.argv', ['deuda', '--archivo', str(self.mapa)]), patch.object(deuda, 'escribir_para_pegar') as publicar:
            with self.assertRaises(ValueError):
                deuda.main()
            publicar.assert_not_called()
        with patch('builtins.open', side_effect=PermissionError('sin lectura')):
            with self.assertRaisesRegex(ValueError, 'ajustes.json'):
                deuda.leer_ajuste(self.mapa)

    def test_ajuste_en_lineas_cuotas_y_resumen(self):
        p = dict(banco_corto='GALICIA', tipo='prestamo', producto='Ejemplo',
                 valor_cuota=1000, saldo=1000, cuotas=1, valor_original=1000,
                 tna=0, alta=None, situacion=1, obs='', **deuda._leer_observaciones('Próxima cuota 1 vto. 1/10/2026 por $1.000'))
        mapa = dict(titulo='', archivo='ejemplo.xlsx', productos=[p])
        for activo in [False, True]:
            res = deuda.armar(mapa, D(2026, 10, 1), sin_debito_automatico=activo)
            for fila in res['lineas'] + res['cuotas']:
                self.assertEqual(fila['Debito Automatico'], 'No' if activo else 'Si')
            self.assertEqual('Ajuste activo' in deuda.resumen(res, mapa, 'salida.xlsx', D(2026, 10, 1)), activo)
        p['tipo'] = 'descuento'
        self.assertEqual(deuda.armar(mapa, D(2026, 10, 1), sin_debito_automatico=True)['lineas'][0]['Debito Automatico'], '')

    def bancos(self, nombre, filas):
        ruta = self.raiz / nombre
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Movimientos'
        ws.append(['Tipo', 'Fecha', 'Categoria', 'Concepto / Detalle', 'Banco / Cuenta', 'Importe'])
        for categoria, concepto, importe in filas:
            ws.append(['Egreso', D(2026, 10, 25), categoria, concepto, 'GALICIA cuenta', importe])
        wb.save(ruta)
        wb.close()
        return str(ruta)

    def test_firma(self):
        filas = [('Prestamo', 'Cuota', -1000), ('Otros', 'TARJETA', -500)]
        a = self.bancos('a.xlsx', filas)
        b = self.bancos('b.xlsx', list(reversed(filas)) + [('Otros', 'Compra', -200)])
        archivos = [(str(self.mapa), 0)]
        with patch.object(vigilante, 'DRIVE', self.tmp.name):
            original = vigilante.firma(archivos)
            def firma(ruta):
                return vigilante.firma_deuda(archivos, ruta, str(self.mapa))
            inicial = firma(a)
            self.assertEqual(inicial, firma(b))
            b = self.bancos('b.xlsx', filas + [filas[0]])
            self.assertNotEqual(inicial, firma(b))
            self.ajuste.write_text('{"sin_debito_automatico":true}')
            ajuste = firma(a)
            self.assertNotEqual(inicial, ajuste)
            self.ajuste.write_text('{"sin_debito_automatico":false}')
            self.assertNotEqual(ajuste, firma(a))
            self.assertEqual(original, vigilante.firma(archivos))
        pagos = deuda.leer_pagos_reales(a)
        self.assertEqual([p['tipo'] for p in pagos], ['prestamo', 'tarjeta'])

    def test_drive_ilegible_no_frena_otra_fuente(self):
        estado = self.raiz / 'estado.json'
        fuente = lambda n: dict(nombre=n, archivos=[(str(self.mapa), 0)], mapa=str(self.mapa),
                                cmd=lambda: ['python', 'ejemplo.py'], salidas=lambda: str(self.raiz))
        with patch.multiple(vigilante, DRIVE=str(self.raiz), ESTADO=str(estado)), \
             patch.object(vigilante, 'fuentes', return_value=[fuente('deuda'), fuente('impuestos')]), \
             patch.object(vigilante, 'firma_deuda', side_effect=OSError('Drive pendiente')), \
             patch.object(vigilante, 'ultimo_con_prefijo', return_value='incompleto.xlsx'), \
             patch.object(vigilante, 'marcar_vida'), patch.object(vigilante, 'log') as log, \
             patch('sys.argv', ['vigilante', '--simular']):
            self.assertEqual(vigilante.main(), 0)
        self.assertTrue(any('impuestos: correría' in c.args[0] for c in log.call_args_list))
        self.assertNotIn('deuda', json.loads(estado.read_text()))


if __name__ == '__main__':
    unittest.main()
