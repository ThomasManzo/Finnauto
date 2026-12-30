"""Leer solos los datos de una factura. Todo inventado, con los códigos QR armados acá."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from datos import lectura
from datos import models as m
from datos.conectores import comprobante as lector
from datos.cuentas import PAGAR
from datos.gestion import COBRO, COMPROBANTE
from datos.pruebas import test_gestion
from datos.pruebas.facturas import NUESTRO, OTRO, VENDEDOR, foto, pdf
from datos.pruebas.test_inicio import HOY

COMUN = 'Razón Social: VENDEDOR INVENTADO SRL\nSeñores: COMPRA DE EJEMPLO SA\nFecha de Vto. para el pago: 24/12/2026\nCAE N°: 86000000000001\nFecha de Vto. de CAE: 20/12/2026\nImporte Total: $ 1185800,50'
# Como la hacen los programas que dibujan el código cortado: primero los números y después los títulos.
CORTADA = '''826.446,90
0,00
826.446,90
173.553,85
0,00
1.000.000,75
Sub Total:
Descuento:
Neto gravado al 21%:
Iva 21%:
No Gravado:
Total:
CAE: 86000000000001
Vencimiento CAE: 28/12/2026
Vencimiento: 02/01/2027
Moneda: Pesos Argentinos
SR/ES: COMPRADOR INVENTADO : 30-33333333-9 - C.U.I.T.
FACTURA
Nº 00003 - 00000407
Fecha: 18-12-2026
C.U.I.T.: 30-22222222-9
A
001'''


class LectorPrueba(SimpleTestCase):
    def leer(self, contenido, extension='.pdf', propio='Nuestra Inventada'):
        with TemporaryDirectory() as carpeta:
            carpeta = Path(carpeta)
            (carpeta / f'archivo{extension}').write_bytes(contenido)
            (carpeta / 'pedido.json').write_text(json.dumps(dict(propio=propio)))
            return lector.leer(carpeta)

    def test_un_pdf_comun(self):
        self.assertEqual(self.leer(pdf(COMUN)), dict(emisor=VENDEDOR, tipo=1, punto=3, numero=237, receptor=NUESTRO, importe='1185800.50', moneda='ARS', fecha='2026-12-10', vence='2026-12-24', nombre_emisor='VENDEDOR INVENTADO SRL', nombre_receptor='COMPRA DE EJEMPLO SA'))

    def test_una_foto_y_una_foto_movida(self):
        for contenido, extension in ((foto(), '.png'), (foto(movida=True, tipo='JPEG'), '.jpg')):
            r = self.leer(contenido, extension)
            self.assertEqual((r['emisor'], r['numero'], r['importe'], r['fecha'], 'vence' in r), (VENDEDOR, 237, '1185800.50', '2026-12-10', False))

    def test_el_importe_del_codigo(self):
        for texto, vale in (('1185800.5', '1185800.50'), ('1185800', '1185800.00'), ('1185800.05', '1185800.05'), ('1.185.800,50', '1185800.50'), ('1185800,50', '1185800.50'), ('1.185', None), ('1185.800', None), ('-5', None), ('', None), ('1e9', None)):
            self.assertEqual(lector.importe_qr(texto), vale and Decimal(vale), texto)

    def test_codigo_cortado(self):
        r = self.leer(pdf(CORTADA, [dict(cortado=56, fecha='2026-12-18', cuit=int(NUESTRO))]))
        self.assertEqual(r, dict(emisor=NUESTRO, tipo=1, punto=3, numero=407, receptor=OTRO, importe='1000000.75', moneda='ARS', fecha='2026-12-18', vence='2027-01-02', nombre_receptor='COMPRADOR INVENTADO'))

    def test_si_el_importe_no_esta_escrito_no_va(self):
        self.assertNotIn('importe', self.leer(pdf(COMUN.replace('1185800,50', '118580,05'))))
        self.assertNotIn('importe', self.leer(pdf(COMUN.replace('1185800,50', '1434818,61') + '\nSubtotal: 1185800,50')))  # El código dice el neto y el papel, otro total.

    def test_la_moneda_si_el_codigo_no_la_dice(self):
        def plata(renglon, **codigo):
            r = self.leer(pdf(CORTADA.replace('Moneda: Pesos Argentinos', renglon), [codigo or dict(cortado=56)]))
            return r.get('importe'), r.get('moneda')
        self.assertEqual((plata('Moneda: Dólares'), plata('Son U$S'), plata('Condición: contado')), (('1000000.75', 'USD'), (None, None), ('1000000.75', 'ARS')))
        self.assertEqual((plata('Moneda: EUR'), plata('Moneda: BRL')), ((None, None), (None, None)))
        self.assertEqual(plata('', moneda='060'), (None, None))  # Euros.

    def test_el_numero_de_un_remito_no_es_el_de_la_factura(self):
        self.assertNotIn('numero', self.leer(pdf(CORTADA.replace('FACTURA\nNº', 'Remito Nº'), [dict(cortado=56)])))
        self.assertEqual(lector.numero_en('FACTURA\nOriginal\nNº 00003 - 00000407\nObservaciones\nVarios\nOtros\nRemito Nº 0009-00000001'), ('00003', '00000407'))

    def test_vencimientos(self):
        def vence(texto):
            r = lector.vencimiento(texto, date(2026, 12, 10))
            return r and str(r)
        self.assertEqual(vence('Vencimiento CAE: 20/12/2026\nVto. CAE: 20/12/2026\nCAE Vencimiento: 20/12/2026\nFecha de Vto. de CAE: 20/12/2026'), None)
        self.assertEqual((vence('CAE: 86000000000001\nVencimiento: 20/12/2026'), vence('Vencimiento: 20/12/2026\nCAE: 1')), (None, None))
        self.assertEqual(vence('CAE 12345678901234 Vencimiento: 20/12/2026'), None)
        self.assertEqual(vence('Vencimiento: 30/12/2026\nVencimiento: 31/12/2026'), None)      # Dos distintos: no se elige.
        self.assertEqual(vence('Vencimiento: 30/12/2025'), None)                                # Antes de la factura.
        self.assertEqual(vence('Condición de venta: Contado'), '2026-12-10')
        self.assertEqual(vence('Condición de venta: Cuenta corriente'), None)
        self.assertEqual(vence('Fecha de Vto. para el pago:\n01/12/2026 31/12/2026 05/01/2027'), '2027-01-05')

    def test_de_que_lado_esta_el_cliente(self):
        propio = lambda texto, nombre: lector.del_texto(texto, {}, nombre).get('propio')
        venta, compra = 'EJEMPLO S.A.\nSR/ES: COMPRADOR INVENTADO : 1', 'VENDEDOR SRL\nSeñores: EJEMPLO SA'
        self.assertEqual((propio(venta, 'Ejemplo'), propio(compra, 'Ejemplo'), propio('EJEMPLO S.A.', 'Ejemplo')), ('emisor', 'receptor', None))
        self.assertEqual((propio(venta, 'Ejemp'), propio(venta, '')), (None, None))

    def test_varias_facturas_o_copias_de_la_misma(self):
        self.assertEqual(self.leer(pdf(COMUN, [None, None, None]))['numero'], 237)
        self.assertEqual(self.leer(pdf(COMUN, [None, dict(nroCmp=238)])), dict(varias=True))

    def test_lo_que_no_es_una_factura(self):
        self.assertEqual(self.leer(pdf('Presupuesto\nTotal: 100,00', [False])), {})
        self.assertEqual(self.leer(foto(sitio='https://otro.example/fe/qr/'), '.png'), {})
        self.assertEqual(self.leer(foto(sitio='https://afip.gob.ar.otro.example/fe/qr/'), '.png'), {})
        r = self.leer(foto(cuit=30111111110, tipoCmp=999, moneda='060', fecha='2026-13-40'), '.png')
        self.assertFalse({'emisor', 'tipo', 'importe', 'moneda', 'fecha'} & set(r))

    def test_el_nombre_propio_no_es_el_del_proveedor(self):
        self.assertNotIn('nombre_emisor', self.leer(pdf('Razón Social: NUESTRA INVENTADA SA\nCAE: 1')))
        self.assertNotIn('nombre_emisor', self.leer(pdf('Razón Social: COMPRADOR SA\nCAE: 1')))  # No dice que es el que compra.


class CargarLeyendoPrueba(TestCase):
    cuenta, saldo, venta, carga, deuda, setUp, corrida, tango, archivo = (getattr(test_gestion.GestionPrueba, n) for n in ('cuenta', 'saldo', 'venta', 'carga', 'deuda', 'setUp', 'corrida', 'tango', 'archivo'))

    def elegir(self, contenido=None, nombre='factura.pdf', lado='pagos', **puesto):
        """Lo que pasa al elegir un archivo: la página se manda sola y vuelve completada."""
        base = dict(quien='', concepto='', importe='', moneda='ARS', fecha=str(HOY), vence='', leer='1')
        r = self.client.post(f'/c/a/{lado}/cargar/', dict(base, archivo=SimpleUploadedFile(nombre, contenido or pdf(COMUN)), **puesto))
        self.assertEqual((r.status_code, m.Comprobante.objects.count()), (200, self.cargados))
        return r

    cargados = 0

    def confirmar(self, r, lado='pagos', estado=302, **cambios):
        datos = {k: v for k, v in r.context['puesto'].items() if k in ('quien', 'concepto', 'importe', 'moneda', 'fecha', 'vence', 'pagado', 'dia', 'cuenta')}
        r = self.client.post(f'/c/a/{lado}/cargar/', dict(datos, borrador=r.context['borrador'].pk, **cambios))
        self.assertEqual(r.status_code, estado, r.context and r.context['error'])
        self.cargados = m.Comprobante.objects.count()
        return r

    def ver(self, r, *campos):
        return tuple(r.context['puesto'].get(c, '') for c in campos or ('quien', 'concepto', 'importe', 'moneda', 'fecha', 'vence'))

    def test_se_completa_y_se_carga_al_confirmar(self):
        r = self.elegir()
        self.assertEqual(self.ver(r), ('VENDEDOR INVENTADO SRL', 'Factura A 0003-00000237', '1.185.800,50', 'ARS', '2026-12-10', '2026-12-24'))
        self.assertContains(r, 'Revisá los datos y cargalo')
        self.confirmar(r)
        c, a = m.Comprobante.objects.get(), m.Adjunto.objects.get()
        self.assertEqual((c.quien, c.importe, str(c.vence), a.origen, a.clave), ('VENDEDOR INVENTADO SRL', Decimal('1185800.50'), '2026-12-24', COMPROBANTE, str(c.pk)))

    def test_lo_escrito_a_mano_queda(self):
        self.assertEqual(self.ver(self.elegir(quien='El flete', concepto='viaje'), 'quien', 'concepto', 'importe'), ('El flete', 'viaje', '1.185.800,50'))

    def test_otro_archivo_no_deja_datos_del_anterior(self):
        r = self.cambiar(self.elegir(), foto(cuit=int(OTRO), nroCmp=9, importe=50), 'otra.png')
        self.assertEqual(self.ver(r), ('', 'Factura A 0003-00000009', '50,00', 'ARS', '2026-12-10', ''))
        r = self.cambiar(r, b'%PDF-1.4 roto', 'roto.pdf')
        self.assertEqual(self.ver(r), ('', '', '', 'ARS', str(HOY), ''))

    def test_lo_pagado_de_la_anterior_no_pasa_a_la_nueva(self):
        r = self.cambiar(self.elegir(), foto(nroCmp=9), 'otra.png', pagado='1', cuenta='otra', dia='2026-12-01', pesos='5')
        self.assertEqual(self.ver(r, 'pagado', 'cuenta', 'dia', 'pesos'), ('', '', str(HOY), ''))
        self.assertEqual(self.ver(self.elegir(pagado='1', cuenta='otra'), 'pagado', 'cuenta'), ('1', 'otra'))

    def cambiar(self, r, contenido, nombre, **otros):
        datos = dict(zip(('quien', 'concepto', 'importe', 'moneda', 'fecha', 'vence'), self.ver(r)))
        return self.client.post('/c/a/pagos/cargar/', dict(datos, leer='1', borrador=r.context['borrador'].pk, **otros, archivo=SimpleUploadedFile(nombre, contenido)))

    def test_si_no_se_lee_sigue_a_mano(self):
        r = self.elegir(b'%PDF-1.4 inventado')
        self.assertContains(r, 'Completalo a mano')
        self.a_mano(r)
        self.assertEqual(m.Adjunto.objects.get().origen, COMPROBANTE)

    def a_mano(self, r):
        r = self.client.post('/c/a/pagos/cargar/', dict(quien='Alguien', importe='10', moneda='ARS', fecha=str(HOY), vence='2026-12-30', borrador=r.context['borrador'].pk))
        self.assertEqual(r.status_code, 302)

    def test_el_nombre_como_se_cargo_la_ultima_vez(self):
        r = self.elegir()
        r.context['puesto']['quien'] = 'Bolsas Pérez'
        self.confirmar(r)
        self.assertEqual(self.ver(self.elegir(foto(nroCmp=300), 'f.png'), 'quien'), ('Bolsas Pérez',))
        self.assertEqual(lectura.conocido(self.b, VENDEDOR, False), '')

    def test_el_nombre_de_tango(self):
        self.carga('Tango_tesoreria', proveedor='VENDEDOR EN TANGO', cuit_proveedor='30-11111111-8')
        self.assertEqual(self.ver(self.elegir(foto(), 'f.png'), 'quien'), ('VENDEDOR EN TANGO',))

    def test_la_misma_factura_en_otro_archivo(self):
        self.confirmar(self.elegir())
        r = self.elegir(foto(), 'foto.png')
        r = self.client.post('/c/a/pagos/cargar/', dict(quien='Otro nombre', importe='7', moneda='ARS', fecha=str(HOY), vence='2026-12-30', borrador=r.context['borrador'].pk))
        self.assertContains(r, 'Este comprobante ya está cargado')
        self.assertEqual(m.Comprobante.objects.count(), 1)

    def test_ya_esta_en_tango_con_otro_nombre(self):
        self.tango(1, 5, pendiente='1185800.50', proveedor='Nombre muy distinto', comprobante='A0000300000237')
        self.assertContains(self.confirmar(self.elegir(), estado=200), 'Parece que ya está en la lista')
        # Una nota de débito con el mismo número no es la factura.
        self.assertNotEqual(lectura.numero_de('Nota de débito A 0003-00000237'), lectura.numero_de('FAC A0000300000237'))
        self.assertEqual(lectura.numero_de('N/D A0000300000237'), lectura.numero_de('Nota de débito A 0003-00000237'))
        # El mismo número con otro importe y otro nombre es de otro proveedor.
        m.Carga.objects.filter(solapa=PAGAR).delete()
        self.tango(2, 5, pendiente='40', proveedor='Nombre muy distinto', comprobante='A0000300000237')
        self.confirmar(self.elegir())

    def test_nota_de_credito_y_varias(self):
        for contenido, aviso in ((foto(tipoCmp=3), 'nota de crédito'), (pdf(COMUN, [None, dict(nroCmp=238)]), 'más de una factura')):
            r = self.elegir(contenido, 'f.png' if contenido[:4] != b'%PDF' else 'f.pdf')
            self.assertContains(r, aviso)
            self.assertEqual(self.ver(r, 'quien', 'concepto', 'importe', 'vence'), ('', '', '', ''))

    def test_del_otro_lado(self):
        with patch.object(lectura, 'cuit_propio', return_value=NUESTRO):
            r = self.elegir(foto(cuit=int(NUESTRO), nroDocRec=int(OTRO)), 'f.png')
            self.assertContains(r, 'Pasarla a Por cobrar')
            self.assertContains(self.elegir(foto(cuit=int(NUESTRO), nroDocRec=int(OTRO)), 'f.png', concepto='Venta feria'), 'autocomplete="off" value="Venta feria"')
            # Con un botón pasa al otro lado, sin subirla de nuevo.
            r = self.client.post('/c/a/cobros/cargar/', dict(leer='pasar', moneda='ARS', fecha=str(HOY), borrador=r.context['borrador'].pk))
            self.assertEqual(self.ver(r, 'concepto', 'importe', 'fecha'), ('Factura A 0003-00000237', '1.185.800,50', '2026-12-10'))
            # Lo que ya se corrigió viaja con ella; que estuviera pagada, no.
            r = self.client.post('/c/a/cobros/cargar/', dict(leer='pasar', moneda='ARS', importe='900', fecha='2026-12-09', pagado='1', borrador=r.context['borrador'].pk))
            self.assertEqual(self.ver(r, 'importe', 'fecha', 'pagado'), ('900', '2026-12-09', ''))
            r = self.elegir(foto(cuit=int(NUESTRO), nroDocRec=int(OTRO)), 'f.png')
            self.assertEqual(self.ver(r, 'importe'), ('',))
            self.assertContains(self.elegir(foto(), 'f.png', lado='cobros'), 'Pasarla a Por pagar')
            r = self.elegir(foto(nroDocRec=int(OTRO)), 'f.png')
            self.assertContains(r, 'otro CUIT: 30-33333333-9')
            self.assertEqual(self.ver(r, 'importe'), ('1.185.800,50',))

    def test_en_por_cobrar(self):
        r = self.elegir(pdf(CORTADA, [dict(cortado=56, fecha='2026-12-18', cuit=int(NUESTRO))]), lado='cobros')
        self.assertEqual(self.ver(r), ('COMPRADOR INVENTADO', 'Factura A 0003-00000407', '1.000.000,75', 'ARS', '2026-12-18', '2027-01-02'))
        self.confirmar(r, lado='cobros')
        self.assertEqual(m.Adjunto.objects.get().origen, COBRO)

    def test_un_recibo_viene_pagado(self):
        r = self.elegir(foto(tipoCmp=4), 'f.png')
        self.assertEqual(self.ver(r, 'pagado', 'concepto'), ('1', 'Recibo A 0003-00000237'))

    def test_el_cuit_propio_sale_de_lo_cargado(self):
        self.assertEqual(lectura.cuit_propio(self.a), '')
        for n in (1, 2):
            m.Adjunto.objects.create(cliente=self.a, origen=COMPROBANTE, clave=str(n), nombre='x', tipo='image/png', sha256=str(n), contenido=b'', leido=dict(receptor=NUESTRO, emisor=VENDEDOR))
        self.assertEqual(lectura.cuit_propio(self.a), NUESTRO)
        self.assertEqual(lectura.cuit_propio(self.b), '')
        m.Adjunto.objects.create(cliente=self.b, origen=COBRO, clave='1', nombre='x', tipo='image/png', sha256='1', contenido=b'', leido=dict(receptor=OTRO, emisor=VENDEDOR, propio='emisor'))
        self.assertEqual(lectura.cuit_propio(self.b), VENDEDOR)

    def test_si_hay_muchos_leyendo_no_espera_para_siempre(self):
        with patch.object(lectura, 'SEGUNDOS', 0.05), patch.object(lectura, 'TURNO') as turno:
            turno.acquire.return_value = False
            self.assertContains(self.elegir(), 'Completalo a mano')
        turno.release.assert_not_called()

    def test_si_tarda_o_se_rompe_no_frena(self):
        with patch.object(lectura, 'SEGUNDOS', 0.001):
            self.assertContains(self.elegir(), 'Completalo a mano')

    def test_quien_no_puede_cargar_no_lee(self):
        self.usuario.user_permissions.clear()
        m.Membresia.objects.filter(usuario=self.usuario).update(rol='operativo')
        with patch('datos.gestion.leer_comprobante') as leer:
            self.assertIn(self.client.post('/c/a/pagos/cargar/', dict(leer='1', archivo=SimpleUploadedFile('f.pdf', pdf(COMUN)))).status_code, (403, 404))
        leer.assert_not_called()
