"""La lista de proveedores que revisó la administración. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
import json
from datetime import datetime, timedelta

from datos import models as m
from datos.adaptadores.proveedores_json import NOMBRE
from datos.caja_futura import de_tango
from datos.cargas import PROVEEDORES
from datos.cuentas import COBRAR, PAGAR, pantalla_cuentas, pendientes, resumen_inicio, separar
from datos.pruebas import test_tango
from datos.pruebas.test_inicio import HOY

HASTA = HOY - timedelta(days=30)


class ProveedoresPrueba(test_tango.TangoPrueba):
    def factura(self, numero, codigo, importe, vence=-20, emitida=-60, **datos):
        emision = datetime(HOY.year, HOY.month, HOY.day) + timedelta(days=emitida) if emitida is not None else None
        return self.fila(PAGAR, numero, vence, importe, codigo=codigo, proveedor=f'Proveedor {codigo}', emision=emision, **datos)

    def lista(self, real=(), no_real=(), empresa='A', hasta=HASTA, texto=None, adentro='Proveedores', confirmar=()):
        """`real` y `no_real` son pares (código, importe)."""
        (self.carpeta / adentro).mkdir(exist_ok=True)
        fila = lambda campo: lambda p: {'codigo': p[0], 'nombre': f'Nombre {p[0]}', campo: p[1]}
        cuerpo = dict(empresa=empresa, fecha=str(hasta), real=list(map(fila('ajuste'), real)), no_real=list(map(fila('saldo'), no_real)))
        (self.carpeta / adentro / NOMBRE).write_text(json.dumps(cuerpo) if texto is None else texto)
        return self.importar(confirmar=confirmar, fuente=PROVEEDORES)

    def pagar(self, empresa=''):
        """Lo que suma: (quién, importe), por vencimiento."""
        return [(f['quien'].split()[-1], float(f['importe'])) for f in sorted(pendientes(self.a, HOY, empresa), key=lambda f: f['fecha']) if f['solapa'] == PAGAR and not f['motivo']]

    def mirar(self, empresa=''):
        return [(r['que'], r['cantidad'], r['texto'], r['porque'].split(':')[0].split('.')[0]) for r in pantalla_cuentas(self.a, empresa)['revisar']]

    def test_real_no_real_y_fuera_de_la_lista(self):
        self.foto(PAGAR, [self.factura(1, 'R', 100), self.factura(2, 'R', 10, -500, -520), self.factura(3, 'N', 1000), self.factura(4, 'N', 2000, -500, -520),
                          self.factura(5, 'X', 40000), self.factura(6, 'X', 50000, -500, -520), self.factura(7, 'R', 1), self.factura(8, 'X', -7), self.factura(9, 'N', -9)])
        self.assertEqual(self.pagar(), [('R', 100), ('N', 1000), ('X', 40000)])
        c = self.lista([('R', 0)], [('N', 777.5), ('M', 22.5), ('CERO', 0)])
        self.assertEqual((c.estado, c.leidas, c.nuevas), ('ok', 4, 4), c.mensaje)
        # Lo real suma aunque sea viejo.
        self.assertEqual(self.pagar(), [('R', 10), ('R', 100)])
        self.assertEqual(self.mirar(), [('Comprobantes a pagar', 1, '-$ 7,00', 'Con importe negativo'),
            ('Proveedores', 2, '$ 800,00', 'No es deuda real, según la lista de la administración'),
            ('Comprobantes a pagar', 2, '$ 90.000,00', 'De proveedores que no están en la lista de la administración')])
        # El mismo número en «Cuentas», en Inicio y en la caja que viene.
        self.assertEqual((pantalla_cuentas(self.a)['pagar']['exacto'], resumen_inicio(self.a, HOY)['pagar']['exacto'], sum(e['importe'] for e in de_tango(self.a, HOY))), ('$ 110,00', '$ 110,00', -110))
        self.assertContains(self.ver('cuentas/'), 'emitidas hasta el 22/11/2026')
        self.comprobar()

    def test_solo_lo_emitido_hasta_ese_dia(self):
        self.foto(PAGAR, [self.factura(1, 'N', 1, 1, -31), self.factura(2, 'N', 20, 2, -30), self.factura(3, 'N', 300, 3, -29), self.factura(4, 'X', 4000, 4, -29),
                          self.factura(5, 'X', 50000, 5, None), self.factura(6, 'R', 600000, -400, -29)])
        self.lista([('R', 0)], [('N', 5)])
        self.assertEqual(self.pagar(), [('N', 300), ('X', 4000), ('X', 50000)])
        self.assertEqual([r[0:3] for r in self.mirar()], [('Comprobantes a pagar', 1, '$ 600.000,00'), ('Proveedores', 1, '$ 5,00')])

    def test_es_de_una_sola_empresa_y_de_un_solo_cliente(self):
        self.foto(PAGAR, [self.factura(1, 'X', 100)])
        self.foto(PAGAR, [self.factura(2, 'X', 50)], empresa='AA')
        self.foto(COBRAR, [self.fila(COBRAR, 1, 5, 9, codigo='X')])
        self.lista([('R', 5)], [('N', 3)])
        self.importar('b')
        m.Carga.objects.filter(cliente=self.b, solapa=PROVEEDORES).delete()
        self.assertEqual((self.pagar(), self.pagar('A'), self.pagar('AA')), ([('X', 50)], [], [('X', 50)]))
        self.assertEqual(len(separar(pendientes(self.a, HOY))[COBRAR]), 1)
        self.assertEqual(sum(f['importe'] for f in separar(pendientes(self.b, HOY))[PAGAR]), 150)
        self.assertEqual((len(self.mirar('A')), self.mirar('AA')), (3, []))
        self.assertContains(self.ver('cuentas/'), 'En lo que se debe de A, manda la lista')
        self.assertNotContains(self.ver('cuentas/?empresa=AA'), 'manda la lista')
        self.assertNotContains(self.ver('cuentas/', 'b'), 'manda la lista')

    def test_ajustes(self):
        vence = lambda n, codigo: [self.factura(n, codigo, 100, -20), self.factura(n + 1, codigo, 50, -40), self.factura(n + 2, codigo, 30, 5, -29)]
        self.foto(PAGAR, [f for i, c in enumerate(('MENOS', 'JUSTO', 'SOBRA', 'MAS')) for f in vence(i * 10, c)])
        self.lista([('MENOS', -60.25), ('JUSTO', -50), ('SOBRA', -200), ('MAS', 7.5), ('NADA', 11), ('NADIE', -3)])
        por = lambda codigo: [i for c, i in self.pagar() if c == codigo]
        # Descuenta de lo que vence primero, nunca de lo emitido después de la lista.
        self.assertEqual((por('MENOS'), por('JUSTO'), por('SOBRA'), por('MAS')), ([89.75, 30], [100, 30], [30], [50, 107.5, 30]))
        self.assertEqual([r[:3] for r in self.mirar()], [('Ajustes sin aplicar', 2, '$ 53,00'), ('Ajustes sin aplicar', 1, '$ 11,00')])
        self.assertEqual(pantalla_cuentas(self.a)['pagar']['cantidad'], 8)
        # La lista de Tango queda guardada como vino.
        self.assertEqual({d['pendiente'] for d in self.vigentes(PAGAR).values_list('datos', flat=True)}, {'100', '50', '30'})
        self.comprobar()

    def test_una_lista_mala_no_entra_ni_cuenta_datos(self):
        self.foto(PAGAR, [self.factura(1, 'R', 100), self.factura(2, 'X', 5)])
        self.assertEqual(self.lista([('R', 0)]).estado, 'ok')
        bueno = {'codigo': 'SECRETO', 'nombre': 'SECRETO'}
        malos = ['', '[]', '{"empresa": "A"', json.dumps(dict(empresa='A', fecha='ayer', real=[], no_real=[])), json.dumps(dict(empresa=1, fecha=str(HASTA), real=[], no_real=[])),
                 json.dumps(dict(empresa='A', fecha=str(HASTA), real={}, no_real=[]))]
        for texto in malos:
            c = self.lista(texto=texto)
            self.assertEqual((c.estado, c.mensaje), ('fallo', 'La lista de proveedores no tiene la forma esperada.'), texto)
        for real, no_real in (([dict(bueno, ajuste='SECRETO')], []), ([dict(bueno, ajuste=True)], []), ([dict(bueno, ajuste=float('nan'))], []), ([bueno], []), (['SECRETO'], []),
                              ([dict(bueno, ajuste=1, codigo=' ')], []), ([dict(bueno, ajuste=1, nombre=None)], []), ([], [dict(bueno, saldo=-1)]),
                              ([dict(bueno, ajuste=1)], [dict(bueno, saldo=1)])):
            c = self.lista(texto=json.dumps(dict(empresa='A', fecha=str(HASTA), real=real, no_real=no_real)))
            self.assertEqual((c.estado, c.bajas), ('fallo', 0), (real, no_real))
            self.assertIn('renglones inválidos: 1 de «', c.mensaje)
            self.assertNotIn('SECRETO', c.mensaje)
        self.assertEqual(self.lista([('R', 0)], hasta=HASTA - timedelta(days=1)).mensaje, 'La foto es más vieja que la última guardada.')
        self.assertEqual(self.lista([('R', 0)], hasta=HOY + timedelta(days=1)).estado, 'fallo')
        self.assertIn('vacía', self.lista().mensaje)
        self.assertEqual(self.pagar(), [('R', 100)])  # Sigue valiendo la última buena.
        fuente = next(f for f in self.client.get('/estado/').context['panel'][0]['fuentes'] if f.nombre == 'Tango')
        self.assertEqual((fuente.color, fuente.hasta), ('rojo', HOY))
        self.assertIn('Falló la importación de Proveedores revisados', fuente.motivo)
        self.comprobar()

    def test_correccion_dos_archivos_falta_y_dejar_de_usarla(self):
        self.foto(PAGAR, [self.factura(1, 'R', 100), self.factura(2, 'X', 5)])
        self.lista([('R', 0)])
        fuente = next(f for f in self.client.get('/estado/').context['panel'][0]['fuentes'] if f.nombre == 'Tango')
        self.assertEqual((fuente.color, fuente.hasta), ('verde', HOY))  # Que la lista sea de hace un mes no es un atraso.
        c = self.lista([('R', -10), ('X', 0)])
        self.assertEqual((c.nuevas, c.actualizadas, self.pagar()), (1, 1, [('R', 90), ('X', 5)]))
        c = self.lista([('R', 0)], adentro='Copia')
        self.assertIn('Hay más de un archivo', c.mensaje)
        self.assertEqual(m.Corrida.objects.filter(fuente=PAGAR + ' A').order_by('-pk').first().estado, 'ok')  # Tango entra igual.
        for carpeta in ('Copia', 'Proveedores'):
            (self.carpeta / carpeta / NOMBRE).unlink()
        self.importar()
        self.assertIn('Sigue valiendo la última guardada, del 22/11/2026', self.salida.getvalue())
        self.assertEqual(self.pagar(), [('R', 90), ('X', 5)])
        self.assertEqual(self.lista(confirmar=[PROVEEDORES]).bajas, 2)
        self.assertEqual(self.pagar(), [('R', 100), ('X', 5)])
        self.comprobar()

    def test_otra_empresa_claves_repetidas_vacia_y_redondeo(self):
        self.foto(PAGAR, [self.factura(1, 'R', 100)])
        self.assertIn('vino vacía', self.lista().mensaje)
        self.assertEqual(self.lista([('R', 2.675)]).estado, 'ok')  # Si la vacía hubiera entrado, esta también, pero sin nada adentro.
        self.assertEqual(self.pagar(), [('R', 102.67)])  # Redondea como la planilla.
        c = self.lista([('R', 0)], empresa='AA')
        self.assertEqual((c.estado, c.mensaje), ('fallo', 'La lista de proveedores es de otra empresa que la guardada.'))
        repetida = '{"empresa": "A", "fecha": "%s", "real": [{"codigo": "R", "nombre": "R", "ajuste": 1, "ajuste": 5}], "no_real": []}' % HASTA
        self.assertEqual(self.lista(texto=repetida).estado, 'fallo')
        self.assertEqual(self.pagar(), [('R', 102.67)])
        self.comprobar()

    def test_tabla_historial_y_quien_no_la_usa(self):
        self.foto(PAGAR, [self.factura(1, 'R', 100)])
        self.assertNotContains(self.ver('tablas/'), 'Proveedores revisados')
        self.assertNotContains(self.ver('cuentas/'), 'manda la lista')
        self.lista([('R', 0)], [('N', 5)])
        self.lista([('R', -10)], [('N', 5)])
        self.assertContains(self.ver('tablas/'), 'Proveedores revisados')
        self.assertContains(self.ver('tablas/lista-proveedores/'), 'Nombre N')
        self.assertContains(self.ver('historial/'), 'Nombre R')
