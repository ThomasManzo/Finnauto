"""Subir extractos del banco. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
import importlib.util
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from openpyxl import Workbook

from datos import extractos
from datos import models as m
from datos.bancos import acuerdos, cuentas_propias, datos, hasta_donde
from datos.cruce import ultima_lista
from datos.mes_categorias import movimientos
from datos.pruebas import test_bancos, test_inicio
from datos.pruebas.test_bancos import BANCO, SALDOS, fila
from datos.pruebas.test_inicio import HOY

GALICIA = '0001234-5 070-1'
URL = '/c/a/extractos/'


def dia(n):
    return datetime(HOY.year, HOY.month, HOY.day) + timedelta(days=n)


def excel(*filas):
    libro, salida = Workbook(), BytesIO()
    for f in filas:
        libro.active.append(f)
    libro.save(salida)
    return salida.getvalue()


def galicia(movs, saldo=1000):
    """Movimientos (días desde hoy, concepto, importe) después de un saldo."""
    filas = [['Fecha', 'Descripción', 'Origen', 'Débitos', 'Créditos', 'Grupo de Conceptos', 'Número de Comprobante', 'Leyendas Adicionales 1', 'Tipo de Movimiento', 'Saldo']]
    for n, concepto, importe in movs:
        saldo = round(saldo + importe, 2)
        filas.append([dia(n), concepto, '', max(-importe, 0), max(importe, 0), '', '77', '', 'Imputado', saldo])
    return excel(*filas)


def macro(movs, saldo=1000, numero='303300000123451'):
    filas = []
    for n, concepto, importe in movs:
        saldo = round(saldo + importe, 2)
        filas.append([dia(n), '55', '99', concepto, importe, saldo])
    return excel(['Últimos Movimientos'], ['Tipo', None, 'Cuenta Corriente'], ['Número', None, numero], ['Moneda', None, 'PESOS'], ['Fecha', 'Nro. de Referencia', 'Causal', 'Concepto', 'Importe', 'Saldo'], *filas[::-1])


MOVS = [(-3, 'Transferencia de terceros', 500), (-2, 'Pago de servicios', -200.5), (-2, 'Pago de servicios', -200.5), (-1, 'Imp. Deb. Ley 25413', -1.25)]


class ExtractosPrueba(TestCase):
    foto_de, traer, bancos, carga = (getattr(test_bancos.BancosPrueba, n) for n in ('foto_de', 'traer', 'bancos', 'carga'))

    def setUp(self):
        test_inicio.InicioPrueba.setUp(self)
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))

    # --- Lo mismo que hace una persona: subir, mirar y cargar

    def subir(self, contenido, nombre='Movimientos.xlsx', bien=True):
        r = self.client.post(URL, {'archivo': SimpleUploadedFile(nombre, contenido)})
        self.assertEqual(r.status_code, 302 if bien else 400, r.context and r.context.get('error'))
        return m.Extracto.objects.order_by('pk').last() if bien else r.context['error']

    def cargar(self, contenido, cuenta=None, bien=True, **otros):
        x = contenido if isinstance(contenido, m.Extracto) else self.subir(contenido)
        r = self.client.post(f'{URL}{x.pk}/', dict(dict(accion='cargar', cuenta=cuenta or ''), **otros))
        self.assertEqual(r.status_code, 302 if bien else 400, r.context and r.context.get('error'))
        x.refresh_from_db()
        return x if bien else r.context['error']

    def ver(self, x, estado=200):
        r = self.client.get(f'{URL}{x.pk}/')
        self.assertEqual(r.status_code, estado)
        return r

    def saldos(self):
        cuentas, _ = cuentas_propias(self.a, HOY)
        return {c['nombre']: (max(c['saldos']), c['saldos'][max(c['saldos'])]) for c in cuentas}

    def cantidad(self):
        return len(movimientos(self.a, HOY))

    def lista(self, movs=(), saldos=(), **otros):
        """La lista que llega sola, con la cuenta de Galicia."""
        return self.bancos([fila(SALDOS, n, cuenta=GALICIA, saldo=s) for n, s in saldos], [fila(BANCO, n, cuenta=f'GALICIA {GALICIA}', importe=i, categoria=c) for n, i, c in movs], **otros)

    def test_una_cuenta_nueva_entra_en_todos_lados(self):
        x = self.subir(galicia(MOVS))
        self.assertEqual((x.banco, x.cuenta, x.desde, x.hasta, x.saldo, len(x.movimientos)), ('GALICIA', '', dia(-3).date(), dia(-1).date(), Decimal('1097.75'), 4))
        self.assertEqual((self.saldos(), self.cantidad()), ({}, 0))   # Mirarlo no suma nada.
        self.assertContains(self.ver(x), 'Número de cuenta')
        self.assertIn('Falta el número', self.cargar(x, bien=False))
        self.assertEqual(self.cargar(x, GALICIA).agrego, 4)
        self.assertEqual(self.saldos(), {'Galicia': (dia(-1).date(), Decimal('1097.75'))})
        self.assertEqual(self.cantidad(), 4)                          # Dos iguales el mismo día son dos.
        r = self.client.get('/c/a/')
        self.assertEqual([c['valor'] for c in r.context['cajas'][0]['cuentas']], ['$ 1.097,75'])
        r = self.client.get('/c/a/mes/')
        self.assertEqual(sum(d['cantidad'] for d in r.context['categorias']['detalle']), 4)
        self.assertEqual(hasta_donde(self.a), [('Galicia', dia(-1).date())])
        self.assertContains(self.client.get('/estado/'), 'Bancos')

    def test_no_repite_lo_que_ya_esta_ni_lo_pierde_con_la_bajada_siguiente(self):
        previos, saldos = [(-3, 500, 'Cobranza'), (-2, -200.5, 'Servicios')], [(-3, 1500), (-2, 1299.5)]
        self.lista(previos, saldos, dias=-1)
        x = self.subir(galicia(MOVS))
        self.assertEqual((x.cuenta, x.con_numero), (GALICIA, False))  # Los saldos dicen de cuál es, y se puede cambiar.
        self.assertEqual(self.ver(x).context['hay']['estaban'], 2)
        self.assertEqual(self.cargar(x).agrego, 2)
        self.assertEqual(self.cantidad(), 4)
        # El día -2 está en los dos: vale el que vio más movimientos.
        cuenta, = cuentas_propias(self.a, HOY)[0]
        self.assertEqual([cuenta['saldos'][dia(n).date()] for n in (-3, -2, -1)], [1500, 1099, Decimal('1097.75')])
        self.assertEqual({d['categoria'] for d in datos(self.a, BANCO) if d['importe'] == '500'}, {'Cobranza'})
        # Llega la bajada con todo eso y un día más: nada se cuenta dos veces y no pide confirmar bajas.
        c = self.lista([*previos, (-2, -200.5, 'Servicios'), (-1, -1.25, 'Impuestos'), (0, 10, 'Otros')], [(-3, 1500), (-2, 1099), (-1, 1097.75), (0, 1107.75)])
        self.assertEqual((c[BANCO].estado, self.cantidad(), self.saldos()), ('ok', 5, {'Galicia': (HOY, Decimal('1107.75'))}))
        self.assertEqual({d['categoria'] for d in datos(self.a, BANCO)}, {'Cobranza', 'Servicios', 'Impuestos', 'Otros'})

    def test_quitar_vuelve_todo_atras(self):
        self.lista([(-3, 500, 'Cobranza')], [(-3, 1500)])
        antes = self.saldos(), self.cantidad(), ultima_lista(self.a)
        x = self.cargar(galicia(MOVS), GALICIA)
        self.assertNotEqual(ultima_lista(self.a), antes[2])           # El cruce se tiene que rehacer.
        self.assertEqual(self.client.post(f'{URL}{x.pk}/', dict(accion='quitar')).status_code, 302)
        self.assertEqual((self.saldos(), self.cantidad(), ultima_lista(self.a)), antes)
        self.ver(x, 404)
        self.cargar(galicia(MOVS), GALICIA)                           # Y se puede volver a cargar.
        self.assertEqual(self.cantidad(), 4)

    def test_el_mismo_archivo_o_uno_sin_nada_nuevo(self):
        archivo = galicia(MOVS)
        x = self.cargar(archivo, GALICIA)
        self.assertRedirects(self.client.post(URL, {'archivo': SimpleUploadedFile('otro nombre.xlsx', archivo)}), f'{URL}{x.pk}/')
        parte = self.subir(galicia(MOVS[:3]))
        self.assertEqual(parte.cuenta, GALICIA)
        self.assertContains(self.ver(parte), 'Ya estaba todo cargado')
        self.assertIn('Ya estaba', self.cargar(parte, bien=False))
        # Otro que se pisa en parte suma solo lo nuevo, y al quitar el primero queda entero.
        otro = self.cargar(galicia([*MOVS[1:], (0, 'Depósito', 30)], 1500))
        self.assertEqual((otro.agrego, self.cantidad()), (1, 5))
        self.client.post(f'{URL}{x.pk}/', dict(accion='quitar'))
        self.assertEqual((self.cantidad(), self.saldos()['Galicia'][1]), (4, Decimal('1127.75')))

    def test_de_otra_cuenta_no_entra(self):
        self.lista([(-3, 500, 'Cobranza')], [(-3, 9000), (-2, 8000)])
        x = self.subir(galicia(MOVS))
        self.assertEqual(x.cuenta, '')
        self.assertContains(self.ver(x), 'no coinciden')
        self.assertIn('no coinciden', self.cargar(x, GALICIA, bien=False))
        self.assertEqual(self.cargar(x, otra='0009999-1 070-2').cuenta, '0009999-1 070-2')
        self.assertEqual(len(self.saldos()), 2)

    def test_avisa_si_falta_un_tramo(self):
        self.lista([(-9, 500, 'Cobranza')], [(-9, 700)])
        self.assertContains(self.ver(self.subir(galicia(MOVS))), 'Faltan movimientos entre el 13/12/2026 y el 19/12/2026')
        self.lista([(-9, 500, 'Cobranza')], [(-9, 1000)])
        self.assertIsNone(self.ver(self.subir(galicia(MOVS))).context['hueco'])

    def test_un_pase_entre_cuentas_propias_no_es_una_cobranza(self):
        self.bancos([fila(SALDOS, -2, banco='MACRO', cuenta='1')], [fila(BANCO, -2, cuenta='MACRO 1', importe=-300, categoria='Transferencia Interna')])
        x = self.cargar(galicia([(-2, 'Transferencia de terceros', 300), (-2, 'Transferencia de terceros', 45)]), GALICIA)
        self.assertNotIn('Transferencia Interna', {d['categoria'] for d in x.movimientos})
        self.assertEqual({d['categoria'] for d in datos(self.a, BANCO) if d['importe'] in ('-300', '300.00')}, {'Transferencia Interna'})
        self.assertEqual([d['categoria'] == 'Transferencia Interna' for d in datos(self.a, BANCO) if d['importe'] == '45.00'], [False])

    def test_el_numero_de_la_otra_cuenta_en_el_concepto_es_un_pase(self):
        self.bancos([fila(SALDOS, -2, banco='GALICIA', cuenta='0007777-1 070-1')], [fila(BANCO, -2, cuenta='GALICIA 0007777-1 070-1', importe=-300, categoria='Proveedores MP y Logist.')])
        self.cargar(galicia([(-2, 'TRANSFERENCI 77771070 1', 300), (-2, 'Cobro factura 77771070 1', 45)]), otra=GALICIA)
        # Con el mismo número pero sin el pago del otro lado, es una cobranza.
        self.assertEqual({d['importe']: d['categoria'] == 'Transferencia Interna' for d in datos(self.a, BANCO)}, {'-300': True, '300.00': True, '45.00': False})

    def test_cada_pago_de_enfrente_explica_un_solo_pase(self):
        self.bancos([fila(SALDOS, -2, banco='GALICIA', cuenta='0007777-1 070-1')], [fila(BANCO, -2, cuenta='GALICIA 0007777-1 070-1', importe=-300, categoria='Proveedores MP y Logist.')])
        self.cargar(galicia([(-2, 'TRANSFERENCI 77771070 1', 300), (-1, 'TRANSFERENCI 77771070 1', 300)]), otra=GALICIA)
        self.assertEqual(sorted(d['categoria'] == 'Transferencia Interna' for d in datos(self.a, BANCO) if d['importe'] == '300.00'), [False, True])

    def test_el_mismo_cierre_con_otros_movimientos_no_alcanza(self):
        self.lista([(-1, 700, 'Otros')], [(-1, 1000)])
        self.assertIn('no coinciden', self.cargar(self.subir(galicia([(-1, 'x', 45)], 1000)), GALICIA, bien=False))

    def test_un_saldo_que_coincide_de_casualidad_no_alcanza(self):
        x = self.subir(macro([(-3, 'a', 500), (-2, 'b', 8000), (-1, 'c', -1000)], 500))
        self.bancos([fila(SALDOS, n, banco='MACRO', cuenta='3-033-0000012345-1', saldo=s) for n, s in ((-3, 1000), (-2, 2000), (-1, 3000))], [fila(BANCO, -9)])
        self.assertIn('no coinciden', self.cargar(x, bien=False))
        # Dos cuentas que empiezan el día en cero, con movimientos distintos.
        self.bancos([fila(SALDOS, -1, cuenta=GALICIA, saldo=100)], [fila(BANCO, -1, cuenta=f'GALICIA {GALICIA}', importe=100)], confirmar=(SALDOS, BANCO))
        self.assertEqual(self.subir(galicia([(-1, 'x', 500)], 0)).cuenta, '')
        # Un solo día en común, y no es el mismo saldo.
        self.assertIn('no coinciden', self.cargar(self.subir(galicia([(-1, 'c', -1000)], 9000)), GALICIA, bien=False))

    def test_entre_dos_extractos_gana_el_que_vio_mas(self):
        self.cargar(galicia([(-2, 'a', 100), (-2, 'b', 100), (-2, 'c', 100), (-2, 'd', 100), (-2, 'e', 100)]), GALICIA)
        self.cargar(galicia([(-3, 'antes', 50), (-2, 'a', 100), (-2, 'b', 100)], 950))
        self.assertEqual((self.saldos()['Galicia'], self.cantidad()), ((dia(-2).date(), 1500), 6))

    def test_el_banco_se_conecta_mientras_se_mira(self):
        x = self.subir(galicia(MOVS))
        m.Cuenta.objects.create(cliente=self.a, entidad='Galicia', identificador='principal', moneda='ARS')
        self.assertIn('ya está conectado', self.cargar(x, GALICIA, bien=False))

    def test_con_todo_repetido_igual_se_puede_decir_que_es_de_otra(self):
        self.lista([(-2, 500, 'Cobranza')], [(-2, 1500)])
        x = self.subir(galicia([(-2, 'Transferencia', 500)]))
        self.assertContains(self.ver(x), 'Otra cuenta')
        self.assertEqual(self.cargar(x, otra='0009999-1 070-2').agrego, 1)

    def test_macro_dice_su_cuenta_aunque_este_escrita_distinto(self):
        self.bancos([fila(SALDOS, -5, banco='MACRO', cuenta='3-033-0000012345-1', saldo=1000)], [fila(BANCO, -5, cuenta='MACRO 3-033-0000012345-1')])
        x = self.cargar(macro(MOVS))
        self.assertEqual((x.banco, x.cuenta, x.agrego), ('MACRO', '3-033-0000012345-1', 4))
        self.assertEqual(list(self.saldos()), ['Macro'])
        self.assertContains(self.ver(self.subir(macro(MOVS, numero='303300000999991'))), 'Cuenta nueva')

    def test_lo_que_no_sirve_se_dice(self):
        for contenido, nombre, dice in ((b'hola', 'a.pdf', 'PDF o el Excel'), (excel(['Fecha', 'Algo'], ['x', 1]), 'a.xlsx', 'No reconozco'), (b'%PDF-1.4 roto', 'a.pdf', 'No reconozco'), (b'\xd0\xcf\x11\xe0 roto', 'a.xls', 'No se pudo abrir'),
                                        (galicia([(2, 'Futuro', 5)]), 'a.xlsx', 'fecha futura')):
            self.assertIn(dice, self.subir(contenido, nombre, bien=False))
        roto = [list(f) for f in ((-3, 'a', 500), (-2, 'b', -20), (-1, 'c', 7))]
        self.assertIn('No reconozco', self.subir(excel(['Fecha', 'Grupo de Conceptos', 'Débitos', 'Créditos'], *roto), bien=False))
        with mock.patch.object(extractos, 'MEGAS', 0):
            self.assertIn('pesa', self.subir(galicia(MOVS), bien=False))
        with mock.patch.object(extractos, 'SEGUNDOS', 0):
            self.assertIn('No se pudo leer', self.subir(galicia(MOVS), bien=False))
        self.assertEqual(m.Extracto.objects.count(), 0)

    def test_si_falta_un_renglon_no_entra(self):
        encabezado = ['Fecha', 'Descripción', 'Débitos', 'Créditos', 'Grupo de Conceptos', 'Saldo']
        error = self.subir(excel(encabezado, [dia(-3), 'a', 0, 500, '', 1500], [dia(-2), 'b', 20, 0, '', 1230]), bien=False)
        self.assertIn('entre el 19/12/2026 y el 20/12/2026 hay una diferencia de $ 250,00', error)

    def test_un_banco_conectado_no_se_carga_dos_veces(self):
        m.Cuenta.objects.create(cliente=self.a, entidad='Galicia', identificador='principal', moneda='ARS')
        self.assertIn('ya está conectado', self.subir(galicia(MOVS), bien=False))

    def test_permisos_y_vistas_previas(self):
        x = self.subir(galicia(MOVS))
        crear = get_user_model().objects.create_user
        socio, operativo, ajeno = (crear(n, password='x') for n in ('socio', 'operativo', 'ajeno'))
        m.Membresia.objects.create(usuario=socio, cliente=self.a, rol='dueno')
        m.Membresia.objects.create(usuario=operativo, cliente=self.a, rol='operativo')
        for quien, lista, detalle in ((socio, 200, 404), (operativo, 404, 404), (ajeno, 404, 404)):
            otro = self.client_class()
            otro.force_login(quien)
            self.assertEqual([otro.get(u).status_code for u in (URL, f'{URL}{x.pk}/', f'{URL}{x.pk}/archivo/')], [lista, detalle, detalle], quien)
            self.assertEqual(otro.post(f'{URL}{x.pk}/', dict(accion='cargar', cuenta=GALICIA)).status_code, 404)
        self.cargar(x, GALICIA)
        otro = self.client_class()
        otro.force_login(socio)
        r = otro.get(f'{URL}{x.pk}/archivo/')
        self.assertEqual((r.status_code, r.content, r['Content-Disposition'][:10]), (200, bytes(x.contenido), 'attachment'))
        self.assertEqual(self.client.get(f'/c/b/extractos/{x.pk}/').status_code, 404)

    def test_dos_toques_y_borradores_viejos(self):
        x = self.subir(galicia(MOVS))
        self.assertNotEqual(self.subir(galicia(MOVS)).pk, x.pk)       # Subirlo de nuevo reemplaza la vista previa.
        self.assertEqual(m.Extracto.objects.count(), 1)
        x = m.Extracto.objects.get()
        self.cargar(x, GALICIA)
        self.cargar(x, GALICIA)
        self.assertEqual((m.Extracto.objects.count(), self.cantidad()), (1, 4))

    def con(self, importe, dias):
        self.client.post(URL, dict(archivo=SimpleUploadedFile('g.xlsx', galicia(MOVS))))
        x = m.Extracto.objects.latest('pk')
        m.Extracto.objects.filter(pk=x.pk).update(acuerdo=dict(importe=importe, vence=str(HOY + timedelta(days=dias))), cuenta=GALICIA, con_numero=True)
        self.assertContains(self.client.get(f'{URL}{x.pk}/'), 'Descubierto acordado')
        self.client.post(f'{URL}{x.pk}/', dict(accion='cargar'))
        self.assertTrue(m.Extracto.objects.get(pk=x.pk).cargado_en)
        return [a['vence'] and (a['vence'] - HOY).days for a in acuerdos(self.a)]

    def test_se_anota_solo_si_es_el_mismo_y_no_vencio(self):
        for importe, dias, queda in (('1000.00', 20, 20), ('900.00', 20, None), ('1000.00', -5, None)):
            with self.subTest(importe=importe, dias=dias):
                m.Extracto.objects.all().delete()
                m.Vencimiento.objects.all().delete()
                m.Carga.todos.filter(cliente=self.a, solapa='Descubiertos').delete()
                self.carga('Descubiertos', cuenta='GALICIA', linea='Descubierto', importe='1000')
                self.assertEqual(self.con(importe, dias), [queda])

    def test_si_los_movimientos_ya_estaban_se_guarda_solo_el_vencimiento(self):
        self.carga('Descubiertos', cuenta='GALICIA', linea='Descubierto', importe='1000')
        self.con('900.00', 20)
        self.client.post(URL, dict(archivo=SimpleUploadedFile('g.xlsx', galicia(MOVS[:3]))))
        x = m.Extracto.objects.latest('pk')
        m.Extracto.objects.filter(pk=x.pk).update(acuerdo=dict(importe='1000.00', vence=str(HOY + timedelta(days=20))), cuenta=GALICIA, con_numero=True)
        self.assertContains(self.client.get(f'{URL}{x.pk}/'), 'Guardar vencimiento')
        self.assertRedirects(self.client.post(f'{URL}{x.pk}/', dict(accion='vencimiento')), '/c/a/descubiertos/')
        self.assertEqual([a['vence'] for a in acuerdos(self.a)], [HOY + timedelta(days=20)])
        self.assertNotContains(self.client.get(f'{URL}{x.pk}/'), 'Guardar vencimiento')

    def test_con_dos_cuentas_en_el_banco_no_se_adivina_de_cual_es_el_acuerdo(self):
        self.carga('Descubiertos', cuenta='GALICIA', linea='Descubierto', importe='1000')
        self.carga('Banco_saldos', fecha=str(HOY), banco='GALICIA', cuenta='0009999-9 070-9', saldo='1')
        self.assertEqual(self.con('1000.00', 20), [None])


class LectorPrueba(SimpleTestCase):
    """Los PDF, con textos inventados que tienen la forma de los de verdad."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        antes = list(sys.path)
        ficha = importlib.util.spec_from_file_location('extracto_en_prueba', Path(extractos.__file__).parent / 'conectores' / 'extracto.py')
        cls.x = importlib.util.module_from_spec(ficha)
        ficha.loader.exec_module(cls.x)
        sys.path[:] = antes

    def test_movimientos_galicia_en_pdf(self):
        leido = self.x.movimientos_galicia('Office Banking\nMovimientos de CC $ 0001234-5 070-1\nCBU: 1\n01/12/2026 COMPRA $ -1.500,00- $ 500,00\nCOMERCIO INVENTADO\n02/12/2026 DEPOSITO $ 500,00+ $ 2.000,00\n')
        self.assertEqual((leido['cuenta'], [(x['fecha'], x['concepto'], x['importe'], x['saldo']) for x in leido['movimientos']]),
                         ('0001234-5 070-1', [(date(2026, 12, 1), 'COMPRA COMERCIO INVENTADO', -500, -1500), (date(2026, 12, 2), 'DEPOSITO', 2000, 500)]))

    def test_el_acuerdo_que_trae_el_resumen_de_galicia(self):
        uno = 'Tasa Extraordinaria: 59,00% T.N.A.\nAcuerdo Vigente Importe Tasa Nominal Anual Alta Vencimiento\nSujeto a condiciones convenidas $1.234.000,00 %47,00 14-08-2026 {}\n  Saldos Deudores\n'
        self.assertEqual(self.x.acuerdo_galicia(uno.format('14-09-2026')), dict(importe='1234000.00', vence='2026-09-14'))
        for texto in ('Tasa Extraordinaria: 55,00% T.N.A.\n  Saldos Deudores\n', uno.format('31-02-2026'), uno.format('14-09-2026') + uno.format('14-10-2026')):
            self.assertIsNone(self.x.acuerdo_galicia(texto))

    def test_un_pdf_con_dos_cuentas_no_entra(self):
        texto = 'Office Banking\nMovimientos de CC $ 0001234-5 070-1\n01/12/2026 A $ 1.100,00+ $ 100,00\nMovimientos de CC $ 0009999-5 070-1\n01/12/2026 B $ 1.300,00+ $ 200,00\n'
        with mock.patch.object(self.x.lector, '_texto_pdf', return_value=texto), mock.patch('pypdf.PdfReader', return_value=mock.Mock(pages=[1])), self.assertRaisesMessage(self.x.Problema, 'más de una cuenta'):
            self.x.leer_pdf(Path('a.pdf'))

    def test_el_ano_de_bbva_sale_de_adentro(self):
        def ano(texto):
            ruta = mock.Mock()
            self.x.ano_bbva(texto, ruta)
            return ruta.with_name.call_args[0][0]
        self.assertEqual(ano('PERIODO 31/12/2025\ninformación al: 04/01/2026\n28/12 IVA 1,00 2,00\n'), '25-12.pdf')
        self.assertEqual(ano('información al: 03/02/2026\n30/01 IVA 1,00 2,00\n'), '26-01.pdf')
        with self.assertRaises(self.x.Problema):
            ano('28/12 IVA 1,00 2,00\n')

    def cerrar(self, *movs, informados=None):
        return self.x.cerrar([dict(fecha=date(2026, 12, d), importe=i, saldo=s) for d, i, s in movs], informados or {})

    def test_el_orden_y_el_signo_los_dice_el_saldo(self):
        # Todo del mismo día y del más nuevo al más viejo: los signos están bien y no se tocan.
        movs, saldos = self.cerrar((9, -7, 79), (9, -7, 86), (9, -7, 93))
        self.assertEqual(([x['importe'] for x in movs], movs[-1]['saldo'], saldos), ([-7, -7, -7], 79, {date(2026, 12, 9): 79}))
        movs, _ = self.cerrar((8, 10, 110), (9, 5, 112), (9, -3, 107))
        self.assertEqual([x['importe'] for x in movs], [10, 5, -3])
        self.assertEqual([x['importe'] for x in self.cerrar((8, 10, 110), (9, -.03, 110.03))[0]], [10, .03])
        for mal in (((8, 10, 110), (9, 3, 107)), ((8, 10, 110), (9, 3, 108)), ((8, 10, 110), (8, 4, 120), (9, 1, 121)), ((8, 10, None), (9, 3, None))):
            with self.assertRaises(self.x.Problema):
                self.cerrar(*mal)
        self.assertEqual(self.cerrar((8, 10, None), (9, 3, None), informados={date(2026, 12, 8): 110, date(2026, 12, 9): 113})[1][date(2026, 12, 9)], 113)
