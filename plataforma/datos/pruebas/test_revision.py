"""Lo que encontró la revisión completa del 02/01/2027, un caso por arreglo. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
import re
import time
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from openpyxl import Workbook

from datos import cruce, memoria, models as m, resumen_mail
from datos.acceso import para_usuario
from datos.adaptadores.cargas_excel import abrir_excel
from datos.adaptadores.csv_ecommerce import FilaInvalida, importar_control
from datos.adaptadores.planilla_excel import descubiertos
from datos.caja_futura import gastos_fijos
from datos.cierre import hasta_que_dia
from datos.clasificar import SIN_NOMBRE, clave
from datos.cobranza import pagadas
from datos.comprar import que_comprar
from datos.conectores import comprobante, extracto, libro_arca, proforma
from datos.deuda import en_dolares, prestamos
from datos.extractos import Cargador
from datos.gestion import COBRO, buscar, cuentas_de_pago, visto
from datos.impuestos_fechas import familia
from datos.integridad import ArchivoMemoria
from datos.pruebas.test_cobranza import Base
from datos.pruebas.test_inicio import HOY, ZONA
from datos.pruebas.test_iva import TITULOS, emitidos
from datos.vistas_facturas import por_unidad

dia = lambda n: HOY + timedelta(days=n)


class LectoresPrueba(SimpleTestCase):
    def excel(self, *filas):
        libro, salida = Workbook(), BytesIO()
        for f in filas:
            libro.active.append(f)
        libro.save(salida)
        return salida.getvalue()

    def test_un_excel_que_dice_ser_enorme(self):
        bueno = self.excel(['a'])
        abrir_excel(bueno).close()
        salida = BytesIO()
        with zipfile.ZipFile(BytesIO(bueno)) as z, zipfile.ZipFile(salida, 'w') as otro:
            for x in z.infolist():
                otro.writestr(x.filename, re.sub(rb'<dimension ref="[^"]*"', b'<dimension ref="A1:XFD1048576"', z.read(x)))
        with self.assertRaises(FilaInvalida):
            abrir_excel(salida.getvalue())

    def test_libro_de_arca(self):
        leer = lambda texto: libro_arca.comprobantes(libro_arca.filas_csv(texto.encode()))
        entero = emitidos(('2026-11-05', 1, 100)).decode()
        self.assertEqual(leer(entero)['datos'][0]['total'], '121.00')
        with self.assertRaises(libro_arca.Problema):  # Sin las columnas del final.
            leer(TITULOS + '\n' + ';'.join(entero.split('\n')[1].split(';')[:11]))
        with self.assertRaisesMessage(libro_arca.Problema, 'moneda'):
            leer(entero.replace(';1,00;$;', ';1200,00;;'))

    def test_extracto_que_termina_en_otro_saldo(self):
        d = HOY
        movs = lambda: [dict(fecha=d, importe=10, saldo=110, orden=0), dict(fecha=d, importe=5, saldo=115, orden=1)]
        self.assertEqual(extracto.cerrar(movs(), {d: 115})[1], {d: 115})
        with self.assertRaises(extracto.Problema):
            extracto.cerrar(movs(), {d: 900})

    def test_descubierto_con_la_fecha_mal_escrita(self):
        leer = lambda vence: descubiertos([(2, dict(cuenta='GALICIA', linea='Descubierto', importe=100, vence=vence))])[0][0][1]
        for malo in ('15/01/27', '#REF!', 46000):
            self.assertEqual(leer(malo)['importe'], 'No se entiende', malo)
        self.assertEqual(leer('a confirmar')['importe'], '100')
        self.assertEqual(leer(datetime(2027, 1, 15))['vence'], datetime(2027, 1, 15).date())

    def test_proforma_cortada(self):
        with TemporaryDirectory() as carpeta, patch.object(proforma, 'FILAS', 3):
            ruta = Path(carpeta) / 'archivo.xlsx'
            ruta.write_bytes(self.excel(*[['x']] * 3))
            self.assertEqual(len(list(proforma.filas(ruta))), 3)
            ruta.write_bytes(self.excel(*[['x']] * 4))
            with self.assertRaises(ValueError):
                list(proforma.filas(ruta))

    def test_dos_codigos_que_no_coinciden(self):
        uno = dict(emisor='1', tipo=1, punto=1, numero=1, importe='10', moneda='ARS')
        with patch.object(comprobante, 'codigos', return_value=[0, 1]), patch.object(comprobante, 'del_qr', side_effect=[uno, dict(uno, importe='99')]), patch.object(comprobante, 'texto_de', return_value=''):
            with TemporaryDirectory() as carpeta:
                (Path(carpeta) / 'pedido.json').write_text('{}')
                (Path(carpeta) / 'archivo.pdf').write_bytes(b'')
                r = comprobante.leer(Path(carpeta))
        self.assertEqual((r.get('importe'), r['numero']), (None, 1))

    def test_un_concepto_raro_no_cuelga(self):
        empezo = time.monotonic()
        for texto in ('*' * 60 + 'X', 'TRANSF' * 30 + '?X', '- ' * 60 + 'X'):
            self.assertIsNone(SIN_NOMBRE.fullmatch(texto))
        self.assertLess(time.monotonic() - empezo, 1)
        self.assertTrue(SIN_NOMBRE.fullmatch('TRANSF INMEDIATA *** DE TERCEROS'))

    def test_el_cuit_de_arca_no_dice_que_se_pago(self):
        de = lambda texto, importe: clave(texto, HOY, 'Banco', importe)
        self.assertNotEqual(de('PAGO 33693450239', 100), de('PAGO 33693450239', 200))
        self.assertEqual(de('PAGO 20111111112', 100), de('PAGO 20111111112', 200))

    def test_precio_por_unidad(self):
        self.assertEqual([por_unidad(Decimal(a), Decimal(b), 'ARS') for a, b in (('100', '3'), ('100', '4'), ('200', '3'))], ['$ 33,3333', '$ 25,00', '$ 66,6667'])

    def test_retenciones_de_iva_no_es_el_iva(self):
        self.assertEqual([familia(x) for x in ('IVA', 'Retenciones IVA', 'Sicore Ganancias')], ['iva', 'retenciones', 'retenciones'])


class RevisionPrueba(Base):
    def setUp(self):
        super().setUp()
        self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))

    def test_control_de_bajadas_con_una_fecha_rota(self):
        control = '{"corrida":"2026-12-22T08:00:00","fuentes":{"mercadopago_saldo":{"ok":true,"filas":1,"saldos_corregidos":["ayer"]}}}'
        totales, _ = importar_control(self.a, ArchivoMemoria('control.json', control.encode()))
        self.assertEqual((totales['rechazadas'], m.Corrida.objects.filter(es_control=True).count()), (1, 0))

    def test_dolares_que_ya_salieron(self):
        self.saldo(self.cuenta('Mercado Pago', moneda='USD'), dia(-1), 120)
        self.deuda(dia(5), importe='30', moneda='USD')
        m.Marca.objects.create(cliente=self.a, origen='Deudas', clave='otra', tipo='pago', dia=HOY, importe=50, figuraba=50, quedaba=50, cuenta='USD Mercado Pago 1', quien='X', moneda='USD')
        nombre = next(k for k in cuentas_de_pago(self.a, HOY) if k.startswith('USD'))
        m.Marca.objects.update(cuenta=nombre)
        self.assertEqual(en_dolares(self.a, HOY)['hay'], 70)

    def test_lo_que_se_cobra_despues_no_paga_lo_de_hoy(self):
        self.saldo(self.galicia, HOY, 100)
        m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='oficial', fecha=HOY, compra=10, venta=10, fuente='Inventada')
        m.Comprobante.objects.create(cliente=self.a, tipo='cobrar', quien='Cliente', concepto='', importe=900, moneda='ARS', fecha=HOY, vence=HOY, envio=uuid4())
        r = que_comprar(self.a, HOY, [dict(pedir=1, costo=Decimal(1), costo_estimado=False, sku='P', nombre='P', dias=1, dias_total=1, por_dia=1, camino=0)])
        self.assertEqual((r['libre']['exacto'], r['es_hoy']), ('$ 100,00', True))

    def test_un_extracto_de_otro_cliente(self):
        otra = m.Cliente.objects.create(codigo='otra', nombre='Otra empresa')
        x = m.Extracto.objects.create(cliente=otra, banco='X', nombre='x.pdf', contenido=b'x', desde=HOY, hasta=HOY, saldo=1, movimientos=[], saldos=[])
        cargador = Cargador(para_usuario(self.usuario), self.a)
        cargador.quitar(x)
        x.refresh_from_db()
        self.assertIsNone(x.borrado_en)
        with self.assertRaises(ValidationError):
            cargador.cargar(x)

    def test_gasto_fijo_en_dolares_y_deuda_en_pesos(self):
        self.carga('Gastos_fijos', concepto='Alquiler', proveedor='Dueño', moneda='USD', importe_mensual='100', desde='2026-01-01', hasta=None)
        cuantos = lambda: len(gastos_fijos(self.a, HOY, dia(25)))
        antes = cuantos()
        self.carga('Deudas', fecha='2026-12-03', acreedor='Dueño', concepto='Expensas', importe='5', moneda='ARS', vencimiento='2027-01-10', pagada=False)
        self.assertEqual(cuantos(), antes)
        self.carga('Deudas', fecha='2026-12-03', acreedor='Dueño', concepto='Alquiler', importe='100', moneda='USD', vencimiento='2027-01-10', pagada=False)
        self.assertEqual(cuantos(), antes - 1)

    def test_cuota_pagada_en_parte(self):
        m.Carga.objects.create(cliente=self.a, solapa='Cuotas_prestamos', clave='c1', fecha=dia(5), datos=dict(banco='BANCO', empresa='A', linea='L', cuota='1', vencimiento=str(dia(5)), capital='900', interes='100', estado='Pendiente'))
        m.Marca.objects.create(cliente=self.a, origen='Cuotas_prestamos', clave='c1', tipo='pago', dia=HOY, importe=600, figuraba=1000, quedaba=1000, cuenta='otra', quien='BANCO', moneda='ARS')
        p, = prestamos(self.a, HOY)
        self.assertEqual((p['total'], p['capital'], p['interes']), (400, None, None))

    def test_una_factura_cobrada_en_partes_es_una(self):
        c = m.Comprobante.objects.create(cliente=self.a, tipo='cobrar', quien='Cliente Uno', concepto='', importe=100, moneda='ARS', fecha=dia(-60), vence=dia(-30), envio=uuid4())
        for n, queda in ((-20, 100), (-10, 60), (0, 20)):
            m.Marca.objects.create(cliente=self.a, origen=COBRO, clave=str(c.pk), tipo='pago', dia=dia(n), importe=40 if queda > 20 else 20, figuraba=100, quedaba=queda, cuenta='otra', quien='Cliente Uno', moneda='ARS', vencia=dia(-30))
        self.assertEqual(list(pagadas(self.a).values()), [[30]])

    def test_el_comprobante_cambio_mientras_se_miraba(self):
        d = self.deuda(dia(3), importe='100')
        fila = buscar(self.a, HOY, 'Deudas', d.clave)
        r = self.client.post(f'/c/a/pagos/Deudas/{d.clave}/', dict(accion='pagar', queda='100', visto='ARS Otra persona', dia=str(HOY), importe='100', cuenta='otra'))
        self.assertEqual((r.status_code, m.Marca.objects.count()), (400, 0))
        self.assertContains(self.client.get(f'/c/a/pagos/Deudas/{d.clave}/'), f'name="visto" value="{visto(fila)}"')

    def test_el_aviso_de_ayer_no_vale_hoy(self):
        memoria.guardar_propio(self.a, 'cruce', 'aviso.json', dict(lista=cruce.ultima_lista(self.a), dia=str(HOY), falta=None))
        self.assertIsNone(cruce.aviso_guardado(self.a))
        memoria.guardar_propio(self.a, 'cruce', 'aviso.json', dict(lista=cruce.ultima_lista(self.a), dia=str(dia(-1)), falta=None))
        self.assertIs(cruce.aviso_guardado(self.a), False)

    def test_una_cuenta_atrasada_no_se_tapa_con_otra(self):
        for numero, n in (('1111', -1), ('2222', -12), ('3333', -200)):
            self.saldo(m.Cuenta.objects.create(cliente=self.a, identificador=numero, clase='banco', entidad='Inventado', moneda='ARS'), dia(n), 1)
        suyos = {k: v for k, v in hasta_que_dia(self.a).items() if k.startswith('Inventado')}
        self.assertEqual(suyos, {'Inventado': dia(-1), 'Inventado ARS 2222': dia(-12)})

    def test_el_aviso_queda_en_su_empresa(self):
        otra = m.Cliente.objects.create(codigo='otra', nombre='Otra empresa')
        self.client.post('/c/a/gastos/', dict(accion='guardar', tipo='gasto', concepto='Secreto', importe='100', moneda='ARS', dia=str(HOY), cuenta='otra', envio=uuid4()))
        self.assertTrue(m.Gasto.objects.exists())
        self.assertNotContains(self.client.get(f'/c/{otra.codigo}/gastos/'), 'Secreto')
        self.assertContains(self.client.get('/c/a/gastos/'), 'Secreto: ')
        self.assertNotContains(self.client.get('/c/a/gastos/'), 'Secreto: ')

    def test_el_ticket_no_se_pierde_al_confirmar(self):
        datos = lambda **x: dict(dict(accion='guardar', tipo='gasto', concepto='Nafta', importe='100', moneda='ARS', dia=str(HOY), cuenta='otra', envio=uuid4()), **x)
        self.client.post('/c/a/gastos/', datos())
        r = self.client.post('/c/a/gastos/', datos(ticket=SimpleUploadedFile('t.pdf', b'%PDF-1.4 x')))
        self.assertContains(r, 'Parece que ya está')
        self.client.post('/c/a/gastos/', datos(igual='si', borrador=r.context['puesto']['borrador']))
        self.assertEqual(m.Adjunto.objects.get().clave, str(m.Gasto.objects.order_by('pk').last().pk))

    def test_quien_ve_cada_archivo(self):
        ve = {}
        for origen in ('Compra', 'Gasto', 'Deudas'):
            m.Adjunto.objects.create(cliente=self.a, origen=origen, clave='1', nombre='a.pdf', tipo='application/pdf', contenido=b'x', sha256=origen)
        persona = get_user_model().objects.create_user('operativo')
        m.Membresia.objects.create(usuario=persona, cliente=self.a, rol='operativo')
        self.client.force_login(persona)
        for a in m.Adjunto.objects.all():
            ve[a.origen] = self.client.get(f'/c/a/pagos/archivo/{a.pk}/').status_code
        self.assertEqual(ve, {'Compra': 200, 'Gasto': 404, 'Deudas': 404})

    def test_un_renglon_cortado(self):
        r = self.client.post('/c/a/compras/cargar/', dict(sku=['A', 'B'], cantidad=['1']))
        self.assertEqual(r.status_code, 400)

    def test_sin_el_mes_no_se_guarda(self):
        for url in ('/c/a/mes/presupuesto/', '/c/a/mes/cierre/'):
            self.assertEqual(self.client.post(url, dict(categoria='FLETES', importe='1', paso='sueldos', accion='hecho')).status_code, 302)
        self.assertFalse(m.Presupuesto.objects.exists() or m.Revisado.objects.exists())

    def test_la_flecha_del_mes_en_iva(self):
        for mes, nombre in (('11', 'a.csv'), ('10', 'b.csv')):
            self.client.post('/c/a/iva/', {'archivo': SimpleUploadedFile(nombre, emitidos((f'2026-{mes}-05', int(mes), 100)))})
        r = self.client.get('/c/a/iva/?mes=2026-11')
        self.assertEqual(r.context['anterior'], '2026-10')
        self.assertContains(r, '?mes=2026-10')
        self.assertTrue(r.context['provisorio'])

    def test_el_resumen_se_arma_antes_de_anotarlo(self):
        ahora = datetime(2026, 12, 22, 8, tzinfo=ZONA)
        with self.settings(FINAUTO_RESUMEN_PARA=['x@ejemplo.test'], EMAIL_HOST='correo.test'):
            with patch.object(resumen_mail, 'de_una', side_effect=RuntimeError), self.assertRaises(RuntimeError):
                resumen_mail.mandar(ahora)
            self.assertFalse(m.RegistroAcceso.objects.filter(accion=resumen_mail.ENVIADO).exists())
            with patch.object(resumen_mail, 'intentar', return_value=True) as manda:
                resumen_mail.mandar(ahora)
                resumen_mail.mandar(ahora)
            self.assertEqual(manda.call_count, 1)
