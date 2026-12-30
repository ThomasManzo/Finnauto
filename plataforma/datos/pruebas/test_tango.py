"""Tango: fotos diarias y la pantalla «Cuentas», con datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import datetime, timedelta, timezone as zona_utc
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from openpyxl import Workbook

from datos import models as m
from datos.adaptadores.tango_excel import COLUMNAS, NOMBRES, buscar_fotos
from datos.caja_futura import de_tango
from datos.cuentas import COBRAR, PAGAR, PROPIOS, TERCEROS, corte, pantalla_cuentas, pendientes, por_nombre, resumen_inicio, separar, total
from datos.pruebas.test_inicio import HOY, InicioPrueba as Base
from datos.verificacion import verificar

ARCHIVOS = {v: k for k, v in NOMBRES.items()}


class TangoPrueba(Base):
    def setUp(self):
        super().setUp()
        # Como el reloj de verdad: en hora universal, que es la que guarda la base.
        reloj = patch('django.utils.timezone.now', return_value=datetime(2026, 12, 22, 13, tzinfo=zona_utc.utc))
        reloj.start()
        self.addCleanup(reloj.stop)
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)

    def fila(self, lista, numero, dias=10, importe=1000, **datos):
        dia = datetime(HOY.year, HOY.month, HOY.day) + timedelta(days=dias)
        base = dict(numero_interno=numero, codigo='X001', emision=datetime(2026, 1, 5), estado='En Cartera' if lista == TERCEROS else 'Al Cobro',
                    codigo_estado='C' if lista == TERCEROS else 'E', numero=5000 + numero, banco='Banco inventado', tipo='FAC', comprobante=f'A{numero:08d}',
                    condicion='30 días', cuenta_emision='1', cliente='Cliente inventado', proveedor='Proveedor inventado', vencimiento=dia, fecha=dia,
                    total=importe, pendiente=importe, importe=importe)
        base.update(datos)
        return [base[c] for c in COLUMNAS[lista]]

    def foto(self, lista, filas, dias=0, empresa='A', encabezados=None, adentro='', cliente='a', confirmar=()):
        """Escribe el Excel como lo deja la bajada e importa la carpeta."""
        libro = Workbook()
        libro.active.append(encabezados or list(COLUMNAS[lista].values()))
        for f in filas:
            libro.active.append(f)
        carpeta = self.carpeta / adentro
        carpeta.mkdir(exist_ok=True)
        libro.save(carpeta / f'{empresa} {ARCHIVOS[lista]} {HOY + timedelta(days=dias)}.xlsx')
        return self.importar(cliente, confirmar, f'{lista} {empresa}')

    def importar(self, cliente='a', confirmar=(), fuente=None):
        self.salida = StringIO()
        call_command('importar_tango', cliente=cliente, carpeta=str(self.carpeta), confirmar_bajas=list(confirmar), stdout=self.salida)
        return m.Corrida.objects.filter(cliente__codigo=cliente, **({'fuente': fuente} if fuente else {})).order_by('-pk').first()

    def vigentes(self, lista=COBRAR, **filtros):
        return m.Carga.objects.filter(solapa=lista, **filtros)

    def comprobar(self, bien=True):
        for completo in (False, True):
            resultado, lineas = verificar(self.a, completo)
            self.assertEqual(resultado, bien, '\n'.join(lineas))

    def motivos(self, lista):
        return [f['motivo'] for f in sorted(pendientes(self.a, HOY), key=lambda f: f['fecha']) if f['solapa'] == lista]

    # --- Importar

    def test_alta_repeticion_cobro_parcial_cobro_y_vuelta(self):
        f = lambda n, **d: self.fila(COBRAR, n, **d)
        c = self.foto(COBRAR, [f(1), f(2), f(3)], -4, adentro='Cuentas a cobrar')
        self.assertEqual((c.estado, c.leidas, c.nuevas, c.bajas, c.parametros['foto']), ('ok', 3, 3, 0, '2026-12-18'))
        c = self.importar()
        self.assertEqual((c.nuevas, c.repetidas, c.bajas), (0, 3, 0))
        self.assertFalse(m.Cambio.objects.exists())
        c = self.foto(COBRAR, [f(1), f(2, pendiente=400.55)], -3)
        self.assertEqual((c.actualizadas, c.repetidas, c.bajas), (1, 1, 1))
        self.assertEqual(self.vigentes(datos__numero_interno='2').get().datos['pendiente'], '400.55')
        pk = m.Carga.todos.get(datos__numero_interno='3').pk
        c = self.foto(COBRAR, [f(1), f(2, pendiente=400.55), f(3)], -2)
        self.assertEqual((c.nuevas, c.actualizadas), (0, 1))
        self.assertEqual(self.vigentes(datos__numero_interno='3').get().pk, pk)
        self.assertEqual(list(m.Cambio.objects.order_by('pk').values_list('accion', flat=True)), ['cambio', 'baja', 'reactivacion'])
        self.comprobar()

    def test_un_comprobante_con_dos_vencimientos(self):
        filas = [self.fila(PAGAR, 1, 5, 100), self.fila(PAGAR, 1, 35, 200), self.fila(PAGAR, 2, 5, 10), self.fila(PAGAR, 3, 5, 10)]
        self.assertEqual(self.foto(PAGAR, filas, -1).nuevas, 4)
        c = self.foto(PAGAR, filas[1:3])
        self.assertEqual((c.repetidas, c.bajas), (2, 2))
        self.assertEqual(sum(Decimal(d['pendiente']) for d in self.vigentes(PAGAR).values_list('datos', flat=True)), 210)
        # El mismo renglón dos veces se contaría dos veces: la foto entera no entra.
        c = self.foto(PAGAR, [filas[1], filas[1]])
        self.assertEqual((c.estado, c.rechazadas, self.vigentes(PAGAR).count()), ('fallo', 1, 2))
        self.comprobar()

    def test_no_reemplaza_todo_ni_empieza_vacia(self):
        for lista in (COBRAR, TERCEROS):
            c = self.foto(lista, [], -5)
            self.assertEqual((c.estado, self.vigentes(lista).count()), ('fallo', 0))
            self.assertIn('vino vacía', c.mensaje)
            for ruta in self.carpeta.glob('*.xlsx'):
                ruta.unlink()
            self.assertEqual(self.foto(lista, [self.fila(lista, n) for n in range(1, 16)], -3).nuevas, 15)
            c = self.foto(lista, [self.fila(lista, 99)], -2)
            self.assertEqual((c.estado, self.vigentes(lista).count()), ('fallo', 15))
            self.assertIn('Las bajas son todo lo que había', c.mensaje)
            self.assertEqual(self.importar(confirmar=[f'{lista} A'], fuente=f'{lista} A').bajas, 15)
        self.comprobar()

    def test_dos_archivos_distintos_del_mismo_dia(self):
        self.foto(COBRAR, [self.fila(COBRAR, 1)], adentro='copia')
        (self.carpeta / f'A cobranzas {HOY}.xlsx').write_bytes((self.carpeta / 'copia' / f'A cobranzas {HOY}.xlsx').read_bytes())
        self.assertEqual(self.importar().estado, 'ok')  # Iguales no molesta.
        c = self.foto(COBRAR, [self.fila(COBRAR, 1), self.fila(COBRAR, 2)])
        self.assertEqual((c.estado, self.vigentes().count()), ('fallo', 1))
        self.assertIn('dos archivos distintos', c.mensaje)

    def test_la_fecha_de_la_foto_tambien_se_controla(self):
        c = self.foto(COBRAR, [self.fila(COBRAR, 1)], -3)
        self.comprobar()
        m.Corrida.objects.filter(pk=c.pk).update(parametros={**c.parametros, 'foto': str(HOY)})
        self.comprobar(False)

    def test_cada_empresa_y_cada_cliente_por_su_lado(self):
        self.foto(COBRAR, [self.fila(COBRAR, 1)], -1)
        self.foto(COBRAR, [self.fila(COBRAR, 1), self.fila(COBRAR, 2)], -1, empresa='AA')
        self.assertEqual(self.vigentes().count(), 3)
        c = self.foto(COBRAR, [self.fila(COBRAR, 2)], empresa='AA')
        self.assertEqual((c.fuente, c.bajas), ('Tango_a_cobrar AA', 1))
        self.assertEqual(self.vigentes(datos__empresa='A').count(), 1)
        self.importar('b')
        self.assertEqual(self.vigentes(cliente=self.b).count(), 2)
        self.assertEqual(self.vigentes(cliente=self.a).count(), 2)
        self.comprobar()

    def test_frenos_vacio_foto_vieja_y_futura(self):
        fuente = COBRAR + ' A'
        self.foto(COBRAR, [self.fila(COBRAR, 1)], -3)
        c = self.foto(COBRAR, [], -2)
        self.assertEqual((c.estado, c.bajas, self.vigentes().count()), ('fallo', 0, 1))
        self.assertIn('vacía', c.mensaje)
        self.assertEqual(self.importar(confirmar=[fuente]).bajas, 1)
        for ruta in self.carpeta.glob('*.xlsx'):
            ruta.unlink()
        c = self.foto(COBRAR, [self.fila(COBRAR, 9)], -5)
        self.assertEqual((c.estado, c.mensaje), ('fallo', 'La foto es más vieja que la última guardada.'))
        c = self.foto(COBRAR, [self.fila(COBRAR, 9)], 1)
        self.assertEqual((c.estado, c.mensaje), ('fallo', 'La foto tiene una fecha futura.'))
        self.assertFalse(self.vigentes().exists())
        self.comprobar()

    def test_tope_en_facturas_pero_no_en_cheques(self):
        filas = [self.fila(COBRAR, n) for n in range(50)]
        self.foto(COBRAR, filas, -4)
        self.assertEqual(self.foto(COBRAR, filas[20:], -3).bajas, 20)     # Justo el 40%.
        c = self.foto(COBRAR, filas[36:], -2)                            # 16 de 30: más de 15 y más del 40%.
        self.assertEqual((c.estado, self.vigentes().count()), ('fallo', 30))
        self.assertIn('Las bajas superan el límite: 16', c.mensaje)
        self.assertEqual(self.importar(confirmar=[COBRAR + ' A']).bajas, 16)
        self.assertEqual(self.foto(COBRAR, filas[49:], -1).bajas, 13)     # Hasta 15 pasa aunque sean casi todas.
        cheques = [self.fila(TERCEROS, n) for n in range(30)]
        self.foto(TERCEROS, cheques, -1)
        self.assertEqual(self.foto(TERCEROS, cheques[29:]).bajas, 29)
        for ruta in self.carpeta.glob('*.xlsx'):
            ruta.unlink()
        self.assertEqual(self.foto(TERCEROS, []).estado, 'fallo')
        self.comprobar()

    def test_un_archivo_malo_no_cambia_nada_ni_cuenta_datos_privados(self):
        self.foto(COBRAR, [self.fila(COBRAR, 1)], -1)
        titulos = list(COLUMNAS[COBRAR].values())
        casos = [('Falta la columna «ID_GVA12» o está repetida.', dict(filas=[self.fila(COBRAR, 2)], encabezados=titulos[:-1])),
                 ('Filas inválidas en el Excel: 3.', dict(filas=[self.fila(COBRAR, 1), self.fila(COBRAR, 2, vencimiento='SECRETO')])),
                 ('Filas inválidas en el Excel: 2.', dict(filas=[self.fila(COBRAR, 1, pendiente='#N/A')])),
                 ('Filas inválidas en el Excel: 2.', dict(filas=[self.fila(COBRAR, 1, cliente=None)])),
                 ('Filas inválidas en el Excel: 2.', dict(filas=[self.fila(COBRAR, 1, pendiente=None)]))]
        for mensaje, datos in casos:
            with self.subTest(mensaje):
                c = self.foto(COBRAR, **datos)
                self.assertEqual((c.estado, c.mensaje, c.nuevas, c.bajas), ('fallo', mensaje, 0, 0))
                self.assertEqual(self.vigentes().get().datos['numero_interno'], '1')
        (self.carpeta / f'A cobranzas {HOY}.xlsx').write_bytes(b'SECRETO roto')
        c = self.importar()
        self.assertEqual((c.estado, c.mensaje), ('fallo', 'No se pudo leer el Excel.'))
        self.assertNotIn('SECRETO', self.salida.getvalue() + str(list(m.Corrida.objects.values('mensaje', 'parametros'))))
        self.comprobar()

    def test_renglon_de_totales_y_nombres_de_archivo(self):
        totales = [None] * len(COLUMNAS[COBRAR])
        totales[list(COLUMNAS[COBRAR]).index('pendiente')] = 9999
        self.assertEqual(self.foto(COBRAR, [self.fila(COBRAR, 1), totales], -1).leidas, 1)
        for nombre in ('A Cheques_Terceros 2026-12-01', 'A cheques terceros 2026-12-03', 'aa PAGOS 2026-12-02', 'A cobranzas', 'A tesoreria 2026-12-01',
                       'A pagos 2026-13-40', '~$A pagos 2026-12-01', 'Resumen A pagos 2026-12-01'):
            (self.carpeta / f'{nombre}.xlsx').write_bytes(b'')
        self.assertEqual({k: str(f) for k, (f, _) in buscar_fotos(self.carpeta).items()},
                         {'Tango_a_cobrar A': '2026-12-21', 'Tango_a_pagar AA': '2026-12-02', 'Tango_cheques_terceros A': '2026-12-03'})

    def test_errores_del_comando(self):
        for datos in (dict(cliente='nadie', carpeta=str(self.carpeta)), dict(cliente='a', carpeta='/no/existe'), dict(cliente='a', carpeta=str(self.carpeta))):
            with self.assertRaises(CommandError):
                call_command('importar_tango', **datos)

    def test_la_verificacion_encuentra_un_dato_tocado(self):
        self.foto(PAGAR, [self.fila(PAGAR, 1), self.fila(PAGAR, 2)])
        self.comprobar()
        dato = self.vigentes(PAGAR).first()
        m.Carga.todos.filter(pk=dato.pk).update(datos=dict(dato.datos, pendiente='1'))
        self.comprobar(False)

    # --- Qué suma y qué no

    def test_reglas_de_los_comprobantes(self):
        filas = [self.fila(COBRAR, 1, -366), self.fila(COBRAR, 2, -365), self.fila(COBRAR, 3, 0), self.fila(COBRAR, 4, 1, 1), self.fila(COBRAR, 5, 2, -1),
                 self.fila(COBRAR, 6, 3, 1.01), self.fila(COBRAR, 7, 4, -50)]
        self.foto(COBRAR, filas)
        self.assertEqual(self.motivos(COBRAR), ['vieja', '', '', '', 'a_favor'])
        t = total(separar(pendientes(self.a, HOY))[COBRAR])
        self.assertEqual((t['exacto'], t['cantidad'], t['vencido']['exacto'], t['parte']), ('$ 2.001,01', 3, '$ 1.000,00', 50))

    def corte(self, valor=None):
        salida = StringIO()
        call_command('parametro', cliente='a', nombre='deuda_vieja_antes_de', **({'valor': valor} if valor else {}), stdout=salida)
        return salida.getvalue().strip()

    def test_el_corte_es_una_fecha_fija(self):
        # HOY es el 22/12/2026: -356 es el 31/12/2025, -355 el 01/01/2026 y -354 el 02/01/2026.
        self.foto(COBRAR, [self.fila(COBRAR, 1, -356, 1), self.fila(COBRAR, 2, -356, 10), self.fila(COBRAR, 3, -355, 100), self.fila(COBRAR, 4, -354, 1000), self.fila(COBRAR, 5, -300, 10000)])
        self.foto(PAGAR, [self.fila(PAGAR, 1, -356, 20), self.fila(PAGAR, 2, -355, 200)])
        suma = lambda hoy, lista=COBRAR: sum(f['importe'] for f in separar(pendientes(self.a, hoy))[lista])
        enero, octubre = HOY + timedelta(days=13), HOY + timedelta(days=300)
        # Sin fecha, la ventana de un año se va comiendo la deuda sola.
        self.assertEqual(self.corte(), 'deuda_vieja_antes_de = sin dato')
        self.assertEqual([suma(d) for d in (HOY, enero, octubre)], [11110, 10000, 0])
        self.assertContains(self.ver('cuentas/'), 'Lo vencido hace más de 365 días no se cuenta.')
        self.assertEqual(self.corte('2026-01-01'), 'deuda_vieja_antes_de = 2026-01-01')
        self.assertEqual(self.corte(), 'deuda_vieja_antes_de = 2026-01-01')
        self.assertEqual([suma(d) for d in (HOY, enero, octubre)], [11100, 11100, 11100])
        self.assertEqual((suma(HOY, PAGAR), suma(octubre, PAGAR)), (200, 200))
        p = pantalla_cuentas(self.a)
        # El mismo número en «Cuentas», en Inicio y en la caja que viene.
        r = resumen_inicio(self.a, HOY)
        self.assertEqual((p['cobrar']['exacto'], p['pagar']['exacto'], r['cobrar']['exacto'], r['pagar']['exacto']), ('$ 11.100,00', '$ 200,00') * 2)
        self.assertEqual({e['tipo']: e['importe'] for e in de_tango(self.a, HOY)}, {COBRAR: 11100, PAGAR: -200})
        self.assertEqual([(r['cantidad'], r['texto']) for r in p['revisar']], [(1, '$ 10,00'), (1, '$ 20,00')])
        self.assertTrue(all(r['porque'].startswith('Vencido antes del 01/01/2026: ') for r in p['revisar']))
        self.assertContains(self.ver('cuentas/'), 'Lo que venció antes del 01/01/2026 no se cuenta.')
        # Otro cliente no hereda la fecha.
        self.assertEqual((corte(self.a, HOY)[1], corte(self.b, HOY)), (True, (HOY - timedelta(days=365), False)))

    def test_una_fecha_mal_puesta_no_entra(self):
        self.corte('2026-01-01')
        for valor in ('2026-13-01', '01/01/2026', '20260101', '2026-W01-1', '365', '1999-12-31', '2026-12-23', 'ayer'):
            with self.assertRaises(CommandError, msg=valor):
                self.corte(valor)
        self.assertEqual(self.corte('2026-12-22'), 'deuda_vieja_antes_de = 2026-12-22')
        with self.assertRaises(CommandError):
            call_command('parametro', cliente='a', nombre='dias_deuda_vieja', valor='90')

    def test_reglas_de_los_cheques(self):
        self.foto(TERCEROS, [self.fila(TERCEROS, 1, -1), self.fila(TERCEROS, 2, 0), self.fila(TERCEROS, 3, 1, estado='Depositado', codigo_estado='D'),
                             self.fila(TERCEROS, 4, 2, estado=None), self.fila(TERCEROS, 5, 3, codigo_estado='D'), self.fila(TERCEROS, 6, 4, estado=None, codigo_estado=None),
                             self.fila(TERCEROS, 7, 5, cliente=None, codigo=None)])
        self.assertEqual(self.motivos(TERCEROS), ['pasado', '', 'otro_estado', '', 'otro_estado', 'otro_estado', ''])
        self.foto(PROPIOS, [self.fila(PROPIOS, 1, -31), self.fila(PROPIOS, 2, -30), self.fila(PROPIOS, 3, -1), self.fila(PROPIOS, 4, 0), self.fila(PROPIOS, 5, 1, estado='Rechazado')])
        self.assertEqual(self.motivos(PROPIOS), ['muy_viejo', 'sin_debitar', 'sin_debitar', '', 'otro_estado'])

    def test_los_tramos_suman_el_total_y_no_se_pisan(self):
        dias = (-400, -300, -91, -90, -31, -30, -1, 0, 7, 8, 30, 31, 200)
        self.foto(COBRAR, [self.fila(COBRAR, n, d, 100) for n, d in enumerate(dias)])
        self.foto(PAGAR, [self.fila(PAGAR, n, d, 10) for n, d in enumerate(dias)])
        self.foto(TERCEROS, [self.fila(TERCEROS, 1, 3, 5)])
        self.foto(PROPIOS, [self.fila(PROPIOS, 1, 40, 7)])
        p = pantalla_cuentas(self.a)
        self.assertEqual([f['columnas'][0][1] for f in p['tramos']], ['$ 200,00'] * 6)
        self.assertEqual([f['neto'] for f in p['tramos']], ['$ 180,00'] * 3 + ['$ 185,00', '$ 180,00', '$ 173,00'])
        self.assertEqual((p['suma']['neto'], p['cobrar']['exacto'], p['pagar']['exacto']), ('$ 1.078,00', '$ 1.200,00', '$ 120,00'))

    def test_ranking_junta_por_nombre_y_resume_el_resto(self):
        fila = lambda quien, importe, dias=1: dict(quien=quien, importe=Decimal(importe), dias=dias)
        r = por_nombre([fila('Uno SA', 50, -3), fila(' uno  sa', 50, -9), fila('Dos', 30)] + [fila(f'Chico {n:02d}', 2) for n in range(10)])
        self.assertEqual([(p['quien'], p['atraso'], p['parte']) for p in r['lista'][:2]], [('Uno SA', 9, 67), ('Dos', 0, 20)])
        self.assertEqual((len(r['lista']), r['otros'], r['otros_texto']), (10, 2, '$ 4,00'))
        self.assertEqual(por_nombre([])['lista'], [])

    # --- Pantallas

    def test_pantalla_con_filtro_por_empresa(self):
        self.foto(COBRAR, [self.fila(COBRAR, 1, 5, 100), self.fila(COBRAR, 2, -500, 7777)])
        r = self.ver('cuentas/')
        self.assertEqual(r.context['empresas'], [])
        self.foto(COBRAR, [self.fila(COBRAR, 1, 5, 40)], -1, empresa='AA')
        r = self.ver('cuentas/')
        self.assertContains(r, '$ 140,00')
        self.assertContains(r, 'Comprobantes a cobrar: 1 por <span class="plata">$ 7.777,00</span>')
        self.assertContains(r, 'comprobantes a cobrar de AA (21/12)')
        self.assertContains(r, 'cheques propios de AA')
        self.assertEqual(self.ver('cuentas/?empresa=AA').context['cobrar']['exacto'], '$ 40,00')
        self.assertEqual(self.ver('cuentas/?empresa=OTRA').context['empresa'], '')
        self.assertNotContains(self.ver('cuentas/', 'b'), '$ 140,00')

    def test_inicio_caja_menu_y_tablas(self):
        r = self.ver()
        self.assertNotContains(r, '/c/a/cuentas/')
        self.assertNotIn('A pagar', [n['nombre'] for n in r.context['numeros']])
        self.assertNotIn('Tango', self.ver('tablas/').content.decode())
        self.foto(PAGAR, [self.fila(PAGAR, 1, -5, 2_500_000)])
        r = self.ver()
        self.assertEqual({n['nombre']: n['importe']['exacto'] for n in r.context['numeros'] if n['importe']}, {'Vencido con proveedores': '$ 2.500.000,00', 'A pagar': '$ 2.500.000,00'})
        self.assertNotContains(r, 'Falta pagar')
        self.deuda(HOY)
        self.assertContains(self.ver(), 'Falta pagar, cargado a mano')
        self.assertContains(self.ver('caja/'), 'Ver lo que falta cobrar y pagar en Tango')
        self.assertContains(self.ver('tablas/'), 'Comprobantes a pagar')
        self.assertContains(self.ver('tablas/tango-a-pagar/'), 'Proveedor inventado')
        self.assertNotContains(self.ver('', 'b'), 'Tango')

    def test_si_falta_la_lista_de_una_empresa_lo_vencido_tambien_lo_dice(self):
        self.foto(PAGAR, [self.fila(PAGAR, 1, 5, 100)])
        self.foto(COBRAR, [self.fila(COBRAR, 1, 5, 40)], empresa='AA')
        numeros = {n['nombre']: n for n in self.ver().context['numeros']}
        self.assertEqual((numeros['Vencido con proveedores']['importe']['exacto'], numeros['Vencido con proveedores']['incompleto']), ('$ 0,00', 'Falta la lista de AA.'))

    def en_la_caja(self):
        from datos.caja_futura import de_tango
        return sorted((e['quien'], e['concepto'], int(e['importe'])) for e in de_tango(self.a, HOY))

    def test_factura_vieja_y_cheque_nuevo_se_cuentan_una_vez(self):
        dia = lambda n: datetime(HOY.year, HOY.month, HOY.day) + timedelta(days=n)
        self.foto(PAGAR, [self.fila(PAGAR, 1, 5, 100), self.fila(PAGAR, 2, 9, 100), self.fila(PAGAR, 3, 5, 70, codigo='X002', proveedor='Otro')], -2)
        self.foto(PROPIOS, [self.fila(PROPIOS, 1, 20, 130, emision=dia(-1)), self.fila(PROPIOS, 2, 20, 50, emision=dia(-30))], 0)
        # El cheque de ayer pagó una factura entera y parte de la otra. El de hace un mes ya estaba cuando se sacó la lista.
        self.assertEqual(self.en_la_caja(), [('Otro', 'factura', -70), ('Proveedor inventado', 'cheque propio', -130), ('Proveedor inventado', 'cheque propio', -50), ('Proveedor inventado', 'factura', -70)])
        self.foto(PAGAR, [self.fila(PAGAR, 1, 5, 100), self.fila(PAGAR, 2, 9, 100), self.fila(PAGAR, 3, 5, 70, codigo='X002', proveedor='Otro')], 0)
        self.assertEqual(sum(i for *_, i in self.en_la_caja()), -450)       # Del mismo día: valen las dos listas como vienen.

    def test_cheque_del_mismo_dia_que_la_lista(self):
        dia = datetime(HOY.year, HOY.month, HOY.day) - timedelta(days=1)
        factura = [self.fila(PAGAR, 1, 5, 100)]
        cheque = [self.fila(PROPIOS, 1, 20, 100, emision=dia)]
        self.foto(PAGAR, factura, -1)
        self.foto(PROPIOS, cheque, -1)
        self.foto(PROPIOS, cheque, 0)
        # Ya estaba en la lista de ese día: Tango había descontado lo que pagaba. La factura que queda es otra.
        self.assertEqual(sum(i for *_, i in self.en_la_caja()), -200)

    def test_lo_vencido_se_puede_mover_de_a_un_proveedor(self):
        from datos.caja_futura import TIPOS, de_tango, proyectar
        from datos.y_si import opciones
        self.foto(PAGAR, [self.fila(PAGAR, 1, -40, 300), self.fila(PAGAR, 2, 5, 50), self.fila(PAGAR, 3, -3, 100, proveedor='Otro')])
        self.importar()
        eventos = de_tango(self.a, HOY)
        dias = lambda *cambios: [(d['fecha'], sorted((e['quien'], int(e['pesos']), e['concepto']) for e in d['eventos'])) for d in proyectar(0, eventos, None, HOY, (), cambios)[0] if d['eventos']]
        en = lambda n: HOY + timedelta(days=n)
        self.assertEqual(dias(), [(HOY, [('Vencido con proveedores', -400, '2 comprobantes vencidos')]), (en(5), [('Proveedor inventado', -50, 'factura')])])
        grupo, = opciones(proyectar(0, eventos, None, HOY)[0], TIPOS)[1]
        clave = {f['quien']: f['clave'] for f in grupo['filas']}
        self.assertEqual([(f['quien'], f['suma']) for f in grupo['filas']], [('Vencido con proveedores', '$ 400,00'), ('Proveedor inventado', '$ 350,00'), ('Otro', '$ 100,00')])
        mover = lambda quien, cuando: dict(que='mover', clave=clave[quien], cuando=cuando)
        self.assertEqual(dias(mover('Proveedor inventado', '15')), [(HOY, [('Vencido con proveedores', -100, '1 comprobante vencido')]), (en(15), [('Proveedor inventado', -300, '1 comprobante vencido')]), (en(20), [('Proveedor inventado', -50, 'factura')])])
        # Todos una semana más tarde, menos uno que no se paga.
        self.assertEqual(dias(mover('Vencido con proveedores', '7'), mover('Proveedor inventado', 'no')), [(en(7), [('Vencido con proveedores', -100, '1 comprobante vencido')])])

    def test_saldo_a_mano_despues_de_un_cheque(self):
        from datos.caja_futura import salidas, sin_repetir
        self.foto(PAGAR, [self.fila(PAGAR, 1, 5, 100)], -2)
        self.foto(PROPIOS, [self.fila(PROPIOS, 1, 20, 40, emision=datetime(HOY.year, HOY.month, HOY.day))], 0)
        for importe, repetida in (('60', True), ('100', True), ('40', False), ('55', False)):
            m.Carga.objects.filter(solapa='Deudas').delete()
            self.deuda(HOY + timedelta(days=5), importe=importe)
            e, = [e for e in sin_repetir(salidas(self.a, HOY), self.a, HOY, HOY + timedelta(days=30)) if e['tipo'] == 'deudas']
            self.assertEqual(e['repetida'], repetida, importe)

    def test_cheque_recibido_despues_de_la_lista_a_cobrar(self):
        self.foto(TERCEROS, [self.fila(TERCEROS, 1, 15, 40)], -2)
        self.foto(COBRAR, [self.fila(COBRAR, 1, 5, 100)], -1)
        self.foto(TERCEROS, [self.fila(TERCEROS, 1, 15, 40), self.fila(TERCEROS, 2, 20, 60)], 0)
        self.assertEqual(self.en_la_caja(), [('Cliente inventado', 'cheque en cartera', 40), ('Cliente inventado', 'cheque en cartera', 60), ('Cliente inventado', 'factura', 40)])

    def test_una_deuda_a_mano_parecida_no_desaparece(self):
        from datos.caja_futura import salidas, sin_repetir
        self.foto(PAGAR, [self.fila(PAGAR, 1, 40, 100), self.fila(PAGAR, 2, 12, 70)])
        hasta = HOY + timedelta(days=30)
        def marcas(dias, importe):
            m.Carga.objects.filter(solapa='Deudas').delete()
            self.deuda(HOY + timedelta(days=dias), importe=importe)
            e, = [e for e in sin_repetir(salidas(self.a, HOY), self.a, HOY, hasta) if e['tipo'] == 'deudas']
            return e['repetida'], e['parecida']
        self.assertEqual(marcas(11, '70'), (True, False))
        self.assertEqual(marcas(5, '70'), (False, True))         # Mismo nombre e importe, pero una semana antes: es otro pago.
        self.assertEqual(marcas(29, '100'), (False, True))
        m.Carga.objects.filter(solapa=PAGAR, datos__numero_interno='1').update(datos=dict(m.Carga.objects.get(solapa=PAGAR, datos__numero_interno='1').datos, vencimiento=str(HOY + timedelta(days=31))))
        self.assertEqual(marcas(29, '100'), (False, True))       # La otra vence después del plazo: sacar esta la haría desaparecer.

    def test_inicio_avisa_lo_vencido_y_los_cheques_que_vienen(self):
        self.assertContains(self.ver(), 'Nada pendiente')
        self.foto(PAGAR, [self.fila(PAGAR, 1, -5, 2_500_000), self.fila(PAGAR, 2, -40, 500_000), self.fila(PAGAR, 3, 0, 9), self.fila(PAGAR, 4, -400, 9)])
        self.foto(PROPIOS, [self.fila(PROPIOS, 1, 2, 700), self.fila(PROPIOS, 2, 8, 900)])
        r = self.ver()
        self.assertEqual([(str(a['titulo']), a['detalle'], a['grave']) for a in r.context['avisos']], [
            ('Vencido con proveedores: <span class="plata">$ 3 M</span>', '2 comprobantes en Tango. El más viejo venció hace 40 días.', True),
            ('Cheques propios por debitar: <span class="plata">$ 700,00</span>', 'En los próximos 7 días. El primero, en 2 días.', False)])
        self.foto(PAGAR, [self.fila(PAGAR, 3, 0, 9)], confirmar=[PAGAR + ' A'])
        self.foto(PROPIOS, [self.fila(PROPIOS, 2, 8, 900)])
        self.assertContains(self.ver(), 'Nada pendiente')

    def test_historial_dice_de_quien_es(self):
        self.assertNotContains(self.ver('historial/'), 'tango')
        self.foto(PAGAR, [self.fila(PAGAR, 1), self.fila(PAGAR, 2)], -1)
        self.foto(PAGAR, [self.fila(PAGAR, 1, pendiente=300)])
        r = self.ver('historial/')
        self.assertContains(r, 'Proveedor inventado · A00000001 · Empresa A')
        self.assertContains(r, 'Se dio de baja')

    def test_conexiones_mira_la_fecha_de_la_foto(self):
        self.foto(COBRAR, [self.fila(COBRAR, 1)])
        fuente = lambda: next(f for f in self.client.get('/estado/').context['panel'][0]['fuentes'] if f.nombre == 'Tango')
        self.assertEqual((fuente().color, fuente().hasta), ('verde', HOY))
        self.foto(PAGAR, [self.fila(PAGAR, 1)], -8)
        self.assertEqual((fuente().color, fuente().hasta), ('amarillo', HOY - timedelta(days=8)))
        self.assertContains(self.ver('cuentas/'), 'Hay listas de un día anterior')
        self.foto(COBRAR, [])
        self.assertEqual(fuente().color, 'rojo')
        self.assertIn('Falló la importación de A cobrar, empresa A', fuente().motivo)
        self.assertContains(self.client.get('/estado/'), 'Se muestra lo último bueno')

    def test_aviso_de_lista_vieja_y_permisos(self):
        self.foto(COBRAR, [self.fila(COBRAR, 1)], -3)
        self.assertContains(self.ver('cuentas/'), 'La última lista de Tango es del 19/12/2026')
        self.usuario.user_permissions.clear()
        self.assertEqual(self.client.get('/c/a/cuentas/').status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get('/c/a/cuentas/').status_code, 302)
