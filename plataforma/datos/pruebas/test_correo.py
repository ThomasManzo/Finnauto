"""Las facturas que llegan por mail. Direcciones, remitentes y facturas inventados."""
from datetime import timedelta
from email.message import EmailMessage
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from datos import correo, models as m
from datos.gestion import COBRO, COMPROBANTE
from datos.pruebas import test_gestion
from datos.pruebas.facturas import OTRO, foto, pdf
from datos.pruebas.test_inicio import HOY
from datos.tanda import correr_tanda

CODIGO, LOGO = 'abcdefghjkmn', b'\x89PNG\r\n\x1a\n' + b'x' * 2000


@override_settings(FINAUTO_MAIL_FACTURAS='facturas@ejemplo.test')
class CorreoPrueba(TestCase):
    for nombre in ('cuenta', 'saldo', 'venta', 'carga', 'deuda'):
        locals()[nombre] = getattr(test_gestion.GestionPrueba, nombre)

    def setUp(self):
        test_gestion.GestionPrueba.setUp(self)
        achicar = patch('datos.correo.IMAGEN_MINIMA', 5000)  # Las fotos inventadas pesan menos que una de verdad.
        achicar.start()
        self.addCleanup(achicar.stop)
        self.buzon = m.Buzon.objects.create(cliente=self.a, codigo=CODIGO)
        self.b = m.Cliente.objects.exclude(pk=self.a.pk).first() or m.Cliente.objects.create(codigo='otro', nombre='Otro')

    def mail(self, *archivos, asunto='Factura de diciembre', de='Ventas <ventas@proveedor.test>'):
        x = EmailMessage()
        x['From'], x['To'], x['Subject'] = de, 'facturas@ejemplo.test', asunto
        x.set_content('Va la factura.')
        for n, a in enumerate(archivos):
            contenido, nombre = a if isinstance(a, tuple) else (a, f'factura {n}.pdf')
            x.add_attachment(contenido, maintype='application', subtype='octet-stream', filename=nombre)
        return x

    def mandar(self, mensaje, codigo=CODIGO, para=None):
        crudo = mensaje if isinstance(mensaje, bytes) else mensaje.as_bytes()
        return Client().post('/recibir-mail/', crudo, content_type='message/rfc822', headers={'X-Finauto-Para': para or f'facturas+{codigo}@ejemplo.test'})

    def una(self, **otros):
        return m.Recibida.objects.get(cliente=self.a, **otros)

    # --- Lo que llega

    def test_llega_espera_y_no_toca_ningun_numero(self):
        r = self.mandar(self.mail(pdf()))
        self.assertEqual((r.status_code, r.json()), (200, {'nuevas': 1}))
        x = self.una()
        self.assertEqual((x.estado, x.nombre, x.tipo, x.de, x.asunto), ('espera', 'factura 0.pdf', 'application/pdf', 'Ventas <ventas@proveedor.test>', 'Factura de diciembre'))
        self.assertFalse(m.Comprobante.objects.exists() or m.Adjunto.objects.exists())
        self.assertNotContains(self.client.get('/c/a/pagos/'), 'VENDEDOR')

    def test_la_direccion_decide_de_quien_es(self):
        for para in ('facturas@ejemplo.test', 'facturas+zzzzzzzzzzzz@ejemplo.test', f'facturas+{CODIGO}@otro.test', f'x+{CODIGO}@ejemplo.test', f'facturas+{CODIGO}@ejemplo.test, otro@ejemplo.test', f"facturas+{CODIGO}'--@ejemplo.test"):
            r = self.mandar(self.mail(pdf()), para=para)
            self.assertEqual((r.status_code, r.json()['motivo']), (404, 'Esa dirección no existe.'), para)
        self.assertEqual(self.mandar(self.mail(pdf()), para=f'Facturas+{CODIGO.upper()}@Ejemplo.test').status_code, 200)
        self.assertEqual(set(m.Recibida.objects.values_list('cliente', flat=True)), {self.a.pk})
        m.Buzon.objects.update(activo=False)
        self.assertEqual(self.mandar(self.mail(foto())).status_code, 404)
        m.Buzon.objects.update(activo=True)
        m.Cliente.objects.filter(pk=self.a.pk).update(activo=False)
        self.assertEqual(self.mandar(self.mail(foto())).status_code, 404)

    @override_settings(FINAUTO_MAIL_FACTURAS='')
    def test_sin_configurar_no_existe(self):
        self.assertEqual(self.mandar(self.mail(pdf())).status_code, 404)
        self.assertEqual(self.client.get('/c/a/pagos/por-mail/').status_code, 404)
        self.assertNotContains(self.client.get('/c/a/pagos/'), 'Por mail')

    def test_lo_que_no_es_una_factura_vuelve_con_el_motivo(self):
        for mensaje, motivo in ((self.mail(), 'no trae ninguna factura'), (self.mail((b'MZ programa', 'factura.pdf')), 'no trae ninguna factura'), (self.mail((LOGO, 'logo.png')), 'no trae ninguna factura'),
                                (b'', 'no trae ninguna factura'), (b'\x00\xff sin forma', 'no trae ninguna factura'), (self.mail((b'%PDF-' + b'x' * (10 * 2**20), 'grande.pdf')), 'pesa más'),
                                (self.mail(*(b'%PDF-' + str(n).encode() for n in range(21))), 'más de 20')):
            r = self.mandar(mensaje)
            self.assertEqual(r.status_code, 400)
            self.assertIn(motivo, r.json()['motivo'])
        self.assertFalse(m.Recibida.objects.exists())

    def test_hecho_de_pedacitos_no_se_abre(self):
        for cuerpo in (b'\n--a' * 30_000, b'a:b\n' * 1_300_000, b'a:b\r' * 1_300_000):
            with patch('datos.correo.email.message_from_bytes') as abrir:
                self.assertEqual(self.mandar(cuerpo).status_code, 400)
                abrir.assert_not_called()

    def test_si_una_no_entra_vuelve_el_mail_entero(self):
        r = self.mandar(self.mail(pdf(), (b'%PDF-' + b'x' * (10 * 2**20), 'grande.pdf')))
        self.assertEqual(r.status_code, 400)
        self.assertFalse(m.Recibida.objects.exists())

    def test_la_apagan_mientras_llega(self):
        buzon = m.Buzon.objects.get()
        m.Buzon.objects.update(activo=False)
        with patch('datos.correo.m.Buzon.objects.filter') as buscar:
            buscar.return_value.first.return_value, buscar.return_value.exists.return_value = buzon, False
            self.assertEqual(self.mandar(self.mail(pdf())).status_code, 404)
        self.assertFalse(m.Recibida.objects.exists())

    def test_con_logo_reenviado_y_nombres_raros(self):
        adentro, afuera = self.mail((pdf(), '../../e"tc<b>.pdf'), (LOGO, 'logo.png')), EmailMessage()
        afuera['From'], afuera['Subject'] = 'a\u202eb <x@y.test>', 'Fwd: ' + 'largo ' * 100
        afuera.set_content('Te la paso')
        afuera.add_attachment(adentro)
        self.assertEqual(self.mandar(afuera).json(), {'nuevas': 1})
        x = self.una()
        self.assertEqual(x.nombre, 'etcb.pdf')
        self.assertLessEqual(len(x.asunto), 200)
        self.assertNotIn('\u202e', x.de)

    def test_la_misma_dos_veces_es_una(self):
        factura = pdf()
        self.mandar(self.mail(factura, (factura, 'copia.pdf')))
        self.assertEqual(self.mandar(self.mail(factura)).json(), {'nuevas': 0})
        x = self.una()
        # Descartada y mandada de nuevo, vuelve.
        self.client.post('/c/a/pagos/por-mail/', dict(accion='descartar', recibida=x.pk))
        self.assertEqual(self.una().estado, 'descartada')
        self.assertEqual(self.mandar(self.mail(factura)).json(), {'nuevas': 1})
        self.assertEqual((self.una().estado, self.una().resuelto_en), ('espera', None))

    def test_topes_y_fallas_se_reintentan(self):
        with patch('datos.correo.EN_ESPERA', 1):
            self.assertEqual(self.mandar(self.mail(pdf(), foto())).status_code, 429)
        with patch('datos.correo.POR_DIA', 0):
            self.assertEqual(self.mandar(self.mail(pdf())).status_code, 429)
        with patch('datos.correo.guardar', side_effect=ValueError('dato del cliente')), self.assertLogs('datos.correo') as visto:
            self.assertEqual(self.mandar(self.mail(pdf())).status_code, 503)
        self.assertNotIn('dato del cliente', ''.join(visto.output))
        with patch('datos.correo.MAXIMO', 100):
            self.assertEqual(self.mandar(self.mail(pdf())).status_code, 400)
        self.assertEqual(Client().get('/recibir-mail/').status_code, 405)

    def test_el_codigo_de_gmail(self):
        aviso = self.mail(asunto='(#123456789) Confirmación de reenvío', de='Gmail Team <forwarding-noreply@google.com>')
        self.assertEqual(self.mandar(aviso).json(), {'nuevas': 0})
        self.assertContains(self.client.get('/c/a/pagos/por-mail/'), '123456789')
        m.Buzon.objects.update(codigo_llego=timezone.now() - timedelta(days=3))
        self.assertNotContains(self.client.get('/c/a/pagos/por-mail/'), '123456789')
        self.assertEqual(self.mandar(self.mail(asunto='(#987654321) Hola', de='otro@x.test')).status_code, 400)

    def test_las_descartadas_viejas_se_van(self):
        self.mandar(self.mail(pdf()))
        m.Recibida.objects.update(estado='descartada', resuelto_en=timezone.now() - timedelta(days=61))
        self.mandar(self.mail(foto()))
        self.assertEqual(self.una().tipo, 'image/png')

    # --- Lo que hace una persona

    def test_de_la_bandeja_a_por_pagar(self):
        self.mandar(self.mail(pdf('Fecha de Vto. para el pago: 24/12/2026')))
        self.assertEqual(correo.leer_pendientes(), 1)
        self.assertEqual(correo.leer_pendientes(), 0)
        x = self.una()
        pantalla = self.client.get('/c/a/pagos/por-mail/')
        self.assertContains(pantalla, '1.185.800,50')
        self.assertContains(pantalla, f'facturas+{CODIGO}@ejemplo.test')
        self.assertContains(pantalla, f'/c/a/pagos/cargar/?mail={x.pk}')
        self.assertContains(self.client.get('/c/a/'), 'por mail para cargar')
        self.assertEqual(self.client.get(f'/c/a/pagos/por-mail/{x.pk}/')['Content-Type'], 'application/pdf')
        r = self.client.get(f'/c/a/pagos/cargar/?mail={x.pk}')
        puesto = r.context['puesto']
        self.assertEqual((puesto['importe'], puesto['vence'], puesto['concepto']), ('1.185.800,50', '2026-12-24', 'Factura A 0003-00000237'))
        self.assertFalse(m.Adjunto.objects.exists())  # Mirar no guarda nada.
        datos = dict(mail=x.pk, envio=puesto['envio'], quien='Proveedor inventado', concepto=puesto['concepto'], importe=puesto['importe'], moneda='ARS', fecha=puesto['fecha'], vence='')
        r = self.client.post('/c/a/pagos/cargar/', datos)  # Falta un dato: el formulario vuelve con el archivo y sigue en la bandeja.
        self.assertEqual((r.status_code, self.una().estado), (400, 'espera'))
        datos = dict(datos, vence='2026-12-24', borrador=r.context['borrador'].pk, mail=r.context['mail'].pk)
        self.assertRedirects(self.client.post('/c/a/pagos/cargar/', datos), '/c/a/pagos/')
        c, a, x = m.Comprobante.objects.get(), m.Adjunto.objects.get(), self.una()
        self.assertEqual((a.origen, a.clave, bytes(a.contenido)[:5]), (COMPROBANTE, str(c.pk), b'%PDF-'))
        self.assertEqual((x.estado, bytes(x.contenido), x.resuelto_por), ('cargada', b'', self.usuario))
        self.assertEqual(self.client.get(f'/c/a/pagos/por-mail/{x.pk}/').status_code, 404)
        # El mismo formulario otra vez no carga otro; la misma factura por mail, tampoco vuelve.
        self.assertRedirects(self.client.post('/c/a/pagos/cargar/', datos), '/c/a/pagos/')
        self.assertEqual(m.Comprobante.objects.count(), 1)
        self.assertEqual(self.mandar(self.mail(pdf('Fecha de Vto. para el pago: 24/12/2026'))).json(), {'nuevas': 0})
        # La misma factura en otro archivo entra, con el aviso.
        self.mandar(self.mail(foto()))
        correo.leer_pendientes()
        self.assertContains(self.client.get('/c/a/pagos/por-mail/'), 'Ya está cargada')
        # Si quitan el comprobante, el mismo archivo puede volver a entrar, entero.
        self.client.post(f'/c/a/pagos/{COMPROBANTE}/{c.pk}/', dict(accion='quitar'))
        self.assertEqual(self.mandar(self.mail(pdf('Fecha de Vto. para el pago: 24/12/2026'))).json(), {'nuevas': 1})
        self.assertEqual(bytes(self.una(tipo='application/pdf').contenido)[:5], b'%PDF-')

    def test_si_ya_estaba_se_adjunta_y_sale_de_la_bandeja(self):
        c = m.Comprobante.objects.create(cliente=self.a, tipo='pagar', quien='Proveedor inventado', concepto='Factura A 0003-00000237', importe='1185800.50', moneda='ARS', fecha=HOY, vence=HOY + timedelta(days=5))
        self.mandar(self.mail(pdf()))
        x = self.una()
        datos = dict(mail=x.pk, quien='Proveedor inventado', concepto=c.concepto, importe='1185800,50', moneda='ARS', fecha=str(HOY), vence=str(HOY + timedelta(days=5)))
        r = self.client.post('/c/a/pagos/cargar/', datos)
        self.assertEqual((len(r.context['iguales']), self.una().estado), (1, 'espera'))
        self.client.post('/c/a/pagos/cargar/', dict(datos, borrador=r.context['borrador'].pk, es=f'{COMPROBANTE}/{c.pk}'))
        self.assertEqual((self.una().estado, m.Adjunto.objects.get().clave, m.Comprobante.objects.count()), ('cargada', str(c.pk), 1))

    def test_una_para_cobrar_va_a_cobros(self):
        m.ParametroCliente.objects.filter(cliente=self.a).delete()
        with patch('datos.lectura.cuit_propio', return_value='30111111118'):
            self.mandar(self.mail(pdf()))
            correo.leer_pendientes()
            x = self.una()
            self.assertContains(self.client.get('/c/a/pagos/por-mail/'), f'/c/a/cobros/cargar/?mail={x.pk}')
            self.client.post('/c/a/cobros/cargar/', dict(mail=x.pk, quien='Comprador', importe='10', moneda='ARS', fecha=str(HOY), vence=str(HOY)))
        self.assertEqual((self.una().estado, m.Adjunto.objects.get().origen), ('cargada', COBRO))

    def test_con_otro_archivo_la_del_mail_queda(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.mandar(self.mail(pdf()))
        r = self.client.post('/c/a/pagos/cargar/', dict(mail=self.una().pk, leer='1', moneda='ARS', archivo=SimpleUploadedFile('otra.pdf', pdf(hojas=(dict(nroCmp=900),)))))
        self.assertIsNone(r.context['mail'])
        self.assertEqual(self.una().estado, 'espera')

    def test_descartar_recuperar_y_dos_personas(self):
        self.mandar(self.mail(pdf()))
        x = self.una()
        hacer = lambda accion: self.client.post('/c/a/pagos/por-mail/', dict(accion=accion, recibida=x.pk)).status_code
        self.assertEqual([hacer('descartar'), hacer('descartar')], [302, 400])
        self.assertRedirects(self.client.get(f'/c/a/pagos/cargar/?mail={x.pk}'), '/c/a/pagos/por-mail/')
        self.assertEqual(hacer('recuperar'), 302)
        self.assertEqual(self.una().estado, 'espera')
        self.assertEqual(hacer('cualquiera'), 400)

    def test_crear_cambiar_y_apagar_la_direccion(self):
        self.client.post('/c/a/pagos/por-mail/', dict(accion='crear'))
        nuevo = m.Buzon.objects.get(activo=True)
        self.assertNotEqual(nuevo.codigo, CODIGO)
        self.assertEqual(self.mandar(self.mail(pdf())).status_code, 404)
        self.assertEqual(self.mandar(self.mail(pdf()), codigo=nuevo.codigo).status_code, 200)
        self.client.post('/c/a/pagos/por-mail/', dict(accion='apagar'))
        self.assertFalse(m.Buzon.objects.filter(activo=True).exists())
        self.assertContains(self.client.get('/c/a/pagos/por-mail/'), 'Crear la dirección')

    def test_cada_uno_ve_lo_suyo(self):
        self.mandar(self.mail(pdf()))
        x, personas = self.una(), get_user_model().objects
        for rol, ve, carga, cambia in (('dueno', 200, 302, 302), ('admin', 200, 302, 403), ('operativo', 404, 404, 404)):
            persona, navegador = personas.create_user(rol), Client()
            m.Membresia.objects.create(usuario=persona, cliente=self.a, rol=rol)
            navegador.force_login(persona)
            self.assertEqual(navegador.get('/c/a/pagos/por-mail/').status_code, ve, rol)
            self.assertEqual(navegador.get(f'/c/a/pagos/por-mail/{x.pk}/').status_code, ve, rol)
            self.assertEqual(navegador.post('/c/a/pagos/por-mail/', dict(accion='descartar', recibida=x.pk)).status_code, carga, rol)
            m.Recibida.objects.update(estado='espera', resuelto_en=None, resuelto_por=None)
            self.assertEqual(navegador.post('/c/a/pagos/por-mail/', dict(accion='crear')).status_code, cambia, rol)
        ajeno, navegador = personas.create_user('ajeno'), Client()
        m.Membresia.objects.create(usuario=ajeno, cliente=self.b, rol='dueno')
        navegador.force_login(ajeno)
        codigo = self.b.codigo
        self.assertEqual(navegador.get(f'/c/{codigo}/pagos/por-mail/{x.pk}/').status_code, 404)
        self.assertEqual(navegador.post(f'/c/{codigo}/pagos/por-mail/', dict(accion='descartar', recibida=x.pk)).status_code, 400)
        self.assertEqual(navegador.get(f'/c/{codigo}/pagos/cargar/?mail={x.pk}').status_code, 302)
        self.assertEqual(self.una().estado, 'espera')

    def test_la_tanda_las_lee_y_una_falla_no_la_frena(self):
        self.mandar(self.mail(pdf()))
        with patch('datos.tanda.afuera.diario', return_value=''), patch('datos.correo.leer_comprobante', side_effect=ValueError), patch('datos.tanda.close_old_connections'), self.assertLogs('datos.tanda'):
            correr_tanda(lambda _: None)
        self.assertIsNone(self.una().leido_en)
        with patch('datos.tanda.afuera.diario', return_value=''):
            correr_tanda(lambda _: None)
        self.assertEqual(self.una().leido['numero'], 237)
