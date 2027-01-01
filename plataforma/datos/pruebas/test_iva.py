"""«IVA»: los archivos de ARCA, la cuenta del mes y el control de facturas. Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from openpyxl import Workbook

from datos import iva as calculo
from datos import models as m
from datos.conectores import libro_arca
from datos.pruebas import test_inicio

URL = '/c/a/iva/'
PROPIO, PROVEEDOR, OTRO = '30711111118', '20111111112', '27222222228'  # Inventados.
TITULOS = ('Fecha de Emisión;Tipo de Comprobante;Punto de Venta;Número Desde;Número Hasta;Cód. Autorización;Tipo Doc. Receptor;Nro. Doc. Receptor;Denominación Receptor;Tipo Cambio;Moneda;'
           'Imp. Neto Gravado Total;Imp. Neto No Gravado;Imp. Op. Exentas;Otros Tributos;Total IVA;Imp. Total')
RECIBIDOS = ['Fecha', 'Tipo', 'Punto de Venta', 'Número Desde', 'Número Hasta', 'Cód. Autorización', 'Tipo Doc. Emisor', 'Nro. Doc. Emisor', 'Denominación Emisor', 'Tipo Cambio', 'Moneda',
             'Neto Gravado Total', 'Neto No Gravado', 'Op. Exentas', 'Otros Tributos', 'Total IVA', 'Imp. Total']


def coma(v):
    return f'{Decimal(v):.2f}'.replace('.', ',')


def emitidos(*filas):
    """(día, número, neto) o (día, número, neto, tipo, documento). El IVA es el 21 %."""
    renglones = [TITULOS]
    for f in filas:
        cuando, numero, neto, tipo, doc = (*f, *(6, '11111111')[len(f) - 3:])
        iva = Decimal(neto) * 21 / 100
        renglones.append(';'.join((cuando, str(tipo), '3', str(numero), str(numero), '7', '96', doc, 'Persona Inventada', '1,00', '$', coma(neto), '0,00', '0,00', '0,00', coma(iva), coma(Decimal(neto) + iva))))
    return ('\ufeff' + '\n'.join(renglones)).encode()


def recibidos(*filas, cuit=PROPIO, cambio=1, moneda='$'):
    """(día, número, neto) o (día, número, neto, tipo, documento)."""
    libro, salida = Workbook(), BytesIO()
    libro.active.append([f'Mis Comprobantes Recibidos - CUIT {cuit}'])
    libro.active.append(RECIBIDOS)
    for f in filas:
        cuando, numero, neto, tipo, doc = (*f, *('1 - Factura A', PROVEEDOR)[len(f) - 3:])
        libro.active.append([cuando, tipo, 5, numero, None, '7', 'CUIT', int(doc), 'Proveedor Inventado', cambio, moneda, neto, 0, 0, 0, neto * .21, neto * 1.21])
    libro.save(salida)
    return salida.getvalue()


def texto_dj(debito, credito, tecnico_anterior='0,00', arca='0,00', tecnico='0,00', libre_anterior='0,00', a_cuenta='0,00', mes='202611'):
    return (f'Impuesto al Valor Agregado F.2051\nCUIT\n30-71111111-8\nPeríodo\n{mes}\nTotal del débito fiscal del período $ {debito}\nTotal del crédito fiscal del período $ {credito}\n'
            f'Saldo técnico a favor del contribuyente del período anterior $ {tecnico_anterior}\nSaldo técnico a favor de ARCA $ {arca}\nSaldo técnico a favor del contribuyente $ {tecnico}\n'
            f'Saldo a favor de libre disponibilidad del período anterior neto de usos $ {libre_anterior}\nTotal de retenciones, percepciones y pagos a cuenta neto de restituciones $ {a_cuenta}\n'
            f'Saldo técnico a favor del contribuyente $ {tecnico}')


class LectorPrueba(SimpleTestCase):
    def leer(self, contenido):
        return libro_arca.comprobantes(libro_arca.filas_csv(contenido))

    def test_el_csv_de_ventas(self):
        x = self.leer(emitidos(('2026-11-03', 10, 1000), ('2026-11-04', 1, 100, 8)))
        self.assertEqual((x['lado'], x['cuit'], len(x['datos'])), ('ventas', '', 2))
        self.assertEqual({k: x['datos'][0][k] for k in ('fecha', 'tipo', 'punto', 'numero', 'neto', 'iva', 'otros', 'total')},
                         dict(fecha='2026-11-03', tipo=6, punto=3, numero=10, neto='1000.00', iva='210.00', otros='0.00', total='1210.00'))

    def test_lo_que_no_cierra_se_rechaza_entero(self):
        with self.assertRaisesMessage(libro_arca.Problema, 'El renglón 2 no cierra'):
            self.leer(emitidos(('2026-11-03', 10, 1000)).replace(b'1210,00', b'1310,00'))
        with self.assertRaisesMessage(libro_arca.Problema, 'No reconozco'):
            self.leer(b'uno;dos\n' * 12)
        with self.assertRaisesMessage(libro_arca.Problema, 'no tiene comprobantes'):
            self.leer(emitidos())
        for mal in (('ayer', 10, 1000), ('2026-11-03', '12X', 1000), ('2026-11-03', 10, 1000, 'A'), ('2026-11-03', 0, 1000), ('2026-11-03', 10, 1000, 6, 'ABC')):
            with self.assertRaisesMessage(libro_arca.Problema, 'No pude leer el renglón 2'):
                self.leer(emitidos(mal))
        sin_detalle = lambda tipo: emitidos(('2026-11-03', 10, 1000, tipo)).replace(b'1000,00', b'').replace(b'210,00;1210,00', b';1210,00')
        with self.assertRaisesMessage(libro_arca.Problema, 'no cierra'):  # Una factura A sin el IVA aparte.
            self.leer(sin_detalle(1))
        self.assertEqual(self.leer(sin_detalle(6))['datos'][0]['total'], '1210.00')
        with self.assertRaisesMessage(libro_arca.Problema, 'negativo'):
            self.leer(emitidos(('2026-11-03', 10, -1000)))

    def test_signos_y_monedas(self):
        self.assertEqual(self.leer(emitidos(('2026-11-03', 10, -100, 3)))['datos'][0]['iva'], '21.00')  # La nota de crédito ya resta sola.
        self.assertEqual(self.leer(emitidos(('2026-11-03', 10, 100)).replace(b';1,00;$', b';1500,00;$'))['datos'][0]['iva'], '21.00')
        self.assertEqual(self.leer(emitidos(('2026-11-03', 10, 100)).replace(b';1,00;$', b';0,25;PYG'))['datos'][0]['iva'], '5.25')
        for cambio in (b'', b'1,00', b'0'):
            with self.assertRaisesMessage(libro_arca.Problema, 'tipo de cambio'):
                self.leer(emitidos(('2026-11-03', 10, 100)).replace(b';1,00;$', b';' + cambio + b';USD'))

    def test_la_declaracion(self):
        x = libro_arca.declaracion(texto_dj('1.000,00', '1.300,00', '200,00', tecnico='500,00', libre_anterior='40,00', a_cuenta='2,50'))
        self.assertEqual((x['mes'], x['cuit']), ('2026-11-01', PROPIO))
        self.assertEqual({k: Decimal(v) for k, v in x['datos'].items() if k in ('tecnico', 'pagar', 'libre')}, dict(tecnico=500, pagar=0, libre=Decimal('42.5')))
        with self.assertRaisesMessage(libro_arca.Problema, 'no cierran'):
            libro_arca.declaracion(texto_dj('1.000,00', '1.300,00', tecnico='500,00'))
        with self.assertRaisesMessage(libro_arca.Problema, 'No reconozco'):
            libro_arca.declaracion('Ingresos Brutos CM03')


class IvaPrueba(TestCase):
    venta = test_inicio.InicioPrueba.venta

    def setUp(self):
        test_inicio.InicioPrueba.setUp(self)
        self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))

    def subir(self, *archivos, estado=302, url=URL):
        con_nombre = [a if isinstance(a, tuple) else (a, 'compras.xlsx' if a.startswith(b'PK') else 'ventas.csv') for a in archivos]
        r = self.client.post(url, {'archivo': [SimpleUploadedFile(nombre, contenido) for contenido, nombre in con_nombre]})
        self.assertEqual(r.status_code, estado, r.context and r.context.get('errores'))
        return r

    def declarar(self, texto):
        """El PDF se lee en otro proceso: acá alcanza con el texto."""
        with mock.patch.object(calculo, 'leer_aparte', return_value=libro_arca.declaracion(texto)):
            return self.subir((b'%PDF-1.4 ' + texto.encode(), 'dj.pdf'))

    def ver(self, mes='2026-11', estado=200):
        r = self.client.get(f'{URL}?mes={mes}')
        self.assertEqual(r.status_code, estado)
        return r.context

    def cuenta(self, mes='2026-11'):
        return self.ver(mes)['c']

    def test_la_cuenta_de_un_mes(self):
        self.subir(emitidos(('2026-11-03', 10, 1000), ('2026-11-09', 1, 100, 8)), recibidos(('05/11/2026', 7, 400), ('06/11/2026', 8, 300, '6 - Factura B'), ('07/11/2026', 9, 50, '3 - Nota de Crédito A')))
        c = self.cuenta()
        # La factura B recibida no da IVA. Una nota de crédito pasa para el otro lado.
        self.assertEqual((c['debito'], c['credito'], c['pagar']), (Decimal('220.50'), Decimal('105.00'), Decimal('115.50')))
        r = self.client.get(URL)
        self.assertContains(r, 'Provisorio')          # Falta saber qué venía de antes.
        self.assertContains(r, 'A pagar')

    def test_aduana_y_retenciones(self):
        self.subir(emitidos(('2026-11-03', 10, 1000)))
        self.assertEqual(self.client.post(f'{URL}?mes=2026-11', dict(accion='anotar', importacion='150,50', a_cuenta='100')).status_code, 302)
        c = self.cuenta()
        self.assertEqual((c['credito'], c['pagar'], c['tecnico'], c['libre']), (Decimal('150.50'), 0, 0, Decimal('40.50')))
        self.client.post(f'{URL}?mes=2026-11', dict(accion='anotar', importacion='', a_cuenta='0'))
        self.assertEqual((self.cuenta()['pagar'], m.IvaMes.objects.count()), (Decimal('210.00'), 1))
        r = self.client.post(f'{URL}?mes=2026-11', dict(accion='anotar', importacion='mucho'))
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f'{URL}?mes=2026-10', dict(accion='anotar', importacion='1'))
        self.assertEqual((r.status_code, m.IvaMes.objects.get().importacion), (400, 0))  # Un mes que no está no cae en otro.

    def test_lo_presentado_manda_y_pasa_al_mes_siguiente(self):
        self.subir(emitidos(('2026-11-03', 10, 1000), ('2026-12-02', 11, 2000)), recibidos(('05/11/2026', 7, 400), ('06/12/2026', 8, 100)))
        self.assertIsNone(self.cuenta('2026-12')['tecnico_anterior'])
        self.declarar(texto_dj('210,00', '63,00', '200,00', tecnico='53,00', a_cuenta='7,00'))
        x = self.ver()
        self.assertEqual((x['c']['credito'], x['resultado']['exacto'], x['presentado']), (Decimal('84.00'), '$ 60,00', '$ 60,00'))
        self.assertEqual([(f['nombre'], f['difiere']) for f in x['cuenta'] if f['difiere']], [('IVA de compras', '$ 21,00'), ('Retenciones y percepciones', '-$ 7,00')])
        c = self.cuenta('2026-12')
        self.assertEqual((c['tecnico_anterior'], c['libre_anterior'], c['pagar']), (53, 7, Decimal('339.00')))  # 420 − 21 − 53 − 7
        self.assertNotContains(self.client.get(f'{URL}?mes=2026-12'), 'Provisorio')

    def test_un_mes_con_compras_que_no_dan_iva_esta_completo(self):
        self.declarar(texto_dj('0,00', '500,00', tecnico='500,00', mes='202610'))
        self.subir(emitidos(('2026-11-03', 10, 1000), ('2026-12-02', 11, 100)), recibidos(('06/11/2026', 8, 300, '6 - Factura B')))
        self.assertEqual(self.cuenta('2026-12')['tecnico_anterior'], Decimal('290.00'))

    def test_si_falta_un_mes_no_se_arrastra(self):
        self.declarar(texto_dj('0,00', '500,00', tecnico='500,00', mes='202609'))
        self.subir(emitidos(('2026-11-03', 10, 1000)))
        self.assertIsNone(self.cuenta()['tecnico_anterior'])

    def test_un_comprobante_cuenta_una_vez(self):
        uno, los_dos = emitidos(('2026-11-03', 10, 1000)), emitidos(('2026-11-03', 10, 1000), ('2026-11-04', 11, 1000))
        self.subir(uno)
        self.subir(uno)
        self.assertEqual(m.LibroArca.objects.count(), 1)
        self.subir(los_dos)
        self.assertEqual(self.cuenta()['debito'], Decimal('420.00'))
        # Dos proveedores pueden tener el mismo número.
        self.subir(recibidos(('05/11/2026', 7, 100), ('05/11/2026', 7, 100, '1 - Factura A', OTRO)))
        self.assertEqual(self.cuenta()['credito'], Decimal('42.00'))

    def test_quitar_y_bajar(self):
        self.subir(emitidos(('2026-11-03', 10, 1000)))
        libro = m.LibroArca.objects.get()
        r = self.client.get(f'{URL}{libro.pk}/archivo/')
        self.assertEqual((r.status_code, r.content, r['Content-Type']), (200, bytes(libro.contenido), 'text/csv; charset=utf-8'))
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(self.client.post(URL, dict(accion='quitar', libro=libro.pk)).status_code, 302)
        self.assertEqual((self.client.get(URL).context['hay'], self.client.get(f'{URL}{libro.pk}/archivo/').status_code), (False, 404))
        self.assertEqual(self.client.post(URL, dict(accion='quitar', libro='x')).status_code, 302)

    def test_no_entra_lo_de_otra_empresa(self):
        self.subir(recibidos(('05/11/2026', 7, 100)))
        self.assertContains(self.subir(recibidos(('05/11/2026', 8, 100), cuit='30722222223'), estado=400), 'otra empresa', status_code=400)
        self.subir(emitidos(('2026-11-03', 10, 1000)))
        self.assertContains(self.subir(emitidos(('2026-11-03', 10, 5000)), estado=400), 'otra empresa', status_code=400)
        self.assertEqual(m.LibroArca.objects.count(), 2)
        # Los emitidos no dicen el CUIT: se nota porque la numeración no sigue.
        self.assertContains(self.subir(emitidos(('2026-12-03', 2, 1000)), estado=400), 'otra empresa', status_code=400)
        self.subir(emitidos(('2026-12-03', 11, 1000)))

    def test_muchas_facturas_que_no_coinciden_con_ninguna_venta(self):
        for n in range(20):
            self.venta(date(2026, 11, 3), 5000 + n)
        ajenas = emitidos(*(('2026-11-03', n, 100 + n) for n in range(1, 21)))
        self.assertContains(self.subir(ajenas, estado=400), 'otra empresa', status_code=400)
        self.venta(date(2026, 11, 3), 121 + Decimal('1.21'))
        self.subir(ajenas)

    def test_uno_malo_no_frena_a_los_otros(self):
        r = self.subir(emitidos(('2026-11-03', 10, 1000)), (b'hola', 'notas.docx'), estado=400)
        self.assertEqual((len(r.context['errores']), r.context['c']['debito']), (1, Decimal('210.00')))
        self.assertContains(self.subir(emitidos(('2027-01-03', 10, 1000)), estado=400), 'fechas que no pueden ser', status_code=400)
        self.assertEqual(self.client.post(URL).status_code, 400)

    def test_en_dolares_va_en_pesos(self):
        self.subir(recibidos(('05/11/2026', 7, 100), cambio=1500, moneda='USD'))
        self.assertEqual(self.cuenta()['credito'], Decimal('31500.00'))

    # --- El control

    def test_facturas_y_ventas_que_no_cierran(self):
        self.venta(date(2026, 11, 3), 1210)
        self.venta(date(2026, 11, 4), 600)
        self.venta(date(2026, 11, 4), 610)                               # Las dos en una factura.
        self.venta(date(2026, 11, 5), 3630, estado='cancelada')
        self.venta(date(2026, 11, 6), 777)                               # Sin factura.
        self.venta(date(2026, 11, 29), 888)                              # Todavía puede venir.
        self.subir(emitidos(('2026-11-03', 10, 1000), ('2026-11-04', 11, 1000), ('2026-11-05', 12, 3000), ('2026-11-20', 13, 2000, 6, '222'), ('2026-11-20', 14, 2000, 6, '222'),
                            ('2026-11-21', 15, 500, 6, '333'), ('2026-11-30', 1, 500, 8, '333'), ('2026-11-30', 17, 10)))
        self.venta(date(2026, 11, 19), 2420)
        x = self.ver()
        self.assertEqual([(f['texto'], f['cantidad'], f['iguales'], f['anuladas']) for f in x['sin_venta']], [('$ 3.630,00', 1, 1, 1), ('$ 2.420,00', 1, 2, 0), ('$ 12,10', 1, 1, 0)])
        self.assertEqual([v['texto'] for v in x['sin_factura']], ['$ 777,00'])
        self.assertEqual([(s['desde'], s['hasta']) for s in x['salteados']], [(16, 16)])
        self.assertContains(self.client.get(f'{URL}?mes=2026-11'), 'Puede estar repetida')

    def test_primero_la_venta_del_mismo_importe(self):
        venta = lambda n: dict(dia=date(2026, 11, 3), bruto=Decimal(n), importes={Decimal(n)}, anulada=False)
        factura = lambda numero, total: dict(fecha=date(2026, 11, 3), numero=numero, total=Decimal(total), doc='', tipo=6)
        self.assertEqual(calculo.emparejar([factura(1, 101), factura(2, 99)], [venta(100), venta(101)]), ([], []))
        # Sin documento no se dice de quién es la que sobra.
        a, b = factura(1, 50), factura(2, 50)
        self.assertEqual(calculo.juntar_iguales([b], [a, b], [])[0]['facturas'], [])

    def test_sin_ventas_cargadas_no_se_compara(self):
        self.subir(emitidos(('2026-11-03', 10, 1000)))
        x = self.ver()
        self.assertEqual((x['sin_venta'], x['sin_factura']), ([], []))

    def test_compras_pagadas_y_pagos_sin_factura(self):
        movimientos = [dict(dia=date(2026, 11, 6), detalle=f'Transferencia {PROVEEDOR}', importe=Decimal('-484'), moneda='ARS', contra='A clasificar'),
                       dict(dia=date(2026, 11, 7), detalle=f'Transferencia {OTRO} ALGUIEN', importe=Decimal('-90'), moneda='ARS', contra='A clasificar'),
                       dict(dia=date(2026, 11, 8), detalle=f'Transferencia {PROVEEDOR}', importe=Decimal('-484'), moneda='ARS', contra='A clasificar'),
                       dict(dia=date(2026, 11, 7), detalle=f'Transferencia {PROPIO}', importe=Decimal('-70'), moneda='ARS', contra='A clasificar')]
        self.subir(recibidos(('05/11/2026', 7, 400), ('20/11/2026', 8, 10), ('01/09/2026', 1, 1), ('20/10/2026', 6, 400), ('01/01/2025', 3, 5, '1 - Factura A', OTRO)))
        with mock.patch.object(calculo, 'reunir', return_value=movimientos):
            x = self.ver()
        self.assertEqual([(f['texto'], f['pagada']) for f in x['recibidas']], [('$ 484,00', date(2026, 11, 8)), ('$ 12,10', None)])
        self.assertEqual([p['texto'] for p in x['pagos']], ['$ 90,00'])      # Una factura de hace dos años no lo tapa.
        m.LibroArca.objects.all().delete()
        self.subir(recibidos(('05/11/2026', 7, 400), ('20/11/2026', 8, 10)))   # Sin lo de antes no se puede decir que falte.
        with mock.patch.object(calculo, 'reunir', return_value=movimientos):
            self.assertEqual(self.ver()['pagos'], [])

    # --- Quién puede

    def test_permisos(self):
        self.subir(emitidos(('2026-11-03', 10, 1000)))
        libro = m.LibroArca.objects.get()
        self.assertEqual(self.client.get(f'/c/b/iva/{libro.pk}/archivo/').status_code, 404)
        self.client.post('/c/b/iva/', dict(accion='quitar', libro=libro.pk))
        libro.refresh_from_db()
        self.assertIsNone(libro.borrado_en)
        solo_mira = get_user_model().objects.create_user(username='mira')
        solo_mira.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        self.client.force_login(solo_mira)
        self.assertNotContains(self.client.get(URL), 'type="file"')
        for datos in (dict(accion='quitar', libro=libro.pk), dict(accion='anotar', importacion='1'), {}):
            self.assertEqual(self.client.post(URL, datos).status_code, 403)
        for rol, estado in (('operativo', 404), ('dueno', 200)):
            persona = get_user_model().objects.create_user(username=rol)
            m.Membresia.objects.create(usuario=persona, cliente=self.a, rol=rol)
            self.client.force_login(persona)
            self.assertEqual(self.client.get(URL).status_code, estado, rol)
            self.assertEqual(self.client.get('/c/b/iva/').status_code, 404)
