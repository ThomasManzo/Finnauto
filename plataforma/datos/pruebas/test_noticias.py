"""Las noticias de la cinta. Nada sale a internet: el medio es de mentira."""
from datetime import timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import threading
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from xml.sax.saxutils import escape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from datos import models as m, noticias as n

SITIO = 'https://www.ambito.com/economia/'


def canal(*notas):
    ahora = timezone.now()
    return ('<?xml version="1.0" encoding="utf-8"?><rss><channel><title>Canal</title>' + ''.join(
        f'<item><title>{escape(titulo)}</title><link>{escape(link)}</link><pubDate>{format_datetime(ahora - timedelta(hours=horas))}</pubDate>'
        '<description>texto de la nota</description></item>' for titulo, link, horas in notas) + '</channel></rss>').encode()


@override_settings(FINAUTO_NOTICIAS=True)
class NoticiasPrueba(TestCase):
    def guardar(self, notas, cual='economia'):
        m.Titulares.objects.update_or_create(canal=cual, defaults=dict(titulares=n.leer(canal(*notas))))

    def titulos(self):
        return [x['titulo'] for x in n.para_la_cinta(timezone.now())]

    def test_lee_solo_titulo_link_y_fecha(self):
        nota, = n.leer(canal(('El BCRA &amp;  bajó\n la tasa &quot;x&quot;', SITIO + 'a', 1)))
        self.assertEqual((nota['titulo'], nota['link'], set(nota)), ('El BCRA & bajó la tasa "x"', SITIO + 'a', {'titulo', 'link', 'fecha'}))

    def test_lo_raro_no_entra(self):
        bien = ('IVA: cambios', SITIO + 'bien', 1)
        malas = [('IVA', link, 1) for link in ('javascript:alert(1)', 'http://www.ambito.com/a', 'https://otro.test/a', 'https://www.ambito.com.otro.test/a',
                                               'https://x@www.ambito.com/a', 'https://www.ambito.com:99/a', 'https://[roto', '', SITIO + 'x' * 500)]
        malas += [('', SITIO + 'b', 1), ('IVA ' * 60, SITIO + 'c', 1), ('IVA \u202e al revés', SITIO + 'd', 1)]
        sin_fecha = canal(bien, *malas).replace(b'</channel>', f'<item><title>IVA</title><link>{SITIO}e</link><pubDate>ayer</pubDate></item></channel>'.encode())
        self.assertEqual([x['titulo'] for x in n.leer(sin_fecha)], ['IVA: cambios'])
        for contenido in (b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>', b'<rss>', b'\xff\xfe<\x00', b'pagina de error'):
            with self.assertRaises((ValueError, n.ElementTree.ParseError)):
                n.leer(contenido)

    def test_elige_lo_que_sirve_y_no_lo_viejo(self):
        self.guardar([('Sube la tasa de los créditos', SITIO + '1', 2), ('Un hotel con pileta', SITIO + '2', 1), ('Dólar hoy: a cuánto cotiza', SITIO + '3', 1),
                      ('Nuevos sueldos de comercio', SITIO + '4', 50), ('La inflación que viene', SITIO + '5', -3)])
        self.guardar([('Novedades de Convenio Multilateral', SITIO + '6', 100), ('Moratoria', SITIO + '7', 200)], 'novedades-fiscales')
        self.assertEqual(self.titulos(), ['Sube la tasa de los créditos', 'Novedades de Convenio Multilateral'])

    def test_hasta_seis_con_lugar_para_lo_fiscal_y_sin_repetir(self):
        self.guardar([(f'Impuestos {i}', f'{SITIO}{i}', i) for i in range(9)])
        self.guardar([('Impuestos 0', SITIO + 'otra', 1)], 'finanzas')
        self.guardar([(f'Fallo {i}', f'{SITIO}f{i}', 30 + i) for i in range(4)], 'novedades-fiscales')
        self.assertEqual(self.titulos(), ['Impuestos 0', 'Impuestos 1', 'Impuestos 2', 'Impuestos 3', 'Fallo 0', 'Fallo 1'])

    def test_se_buscan_una_vez_por_hora_y_si_falla_queda_lo_anterior(self):
        ahora = timezone.now()
        with patch.object(n, 'bajar', return_value=canal(('IVA', SITIO + 'a', 1))) as bajar:
            n.actualizar(ahora)
            n.actualizar(ahora + timedelta(minutes=59))
            self.assertEqual(bajar.call_count, len(n.CANALES))
            for error in (URLError('x'), TimeoutError(), ValueError('x')):
                ahora += timedelta(hours=2)
                bajar.side_effect = error
                n.actualizar(ahora)
        self.assertEqual(self.titulos(), ['IVA'])

    def test_un_canal_roto_no_frena_a_los_demas(self):
        imposible = canal(('IVA', SITIO + 'a', 1)).replace(b'</channel>', f'<item><title>IVA</title><link>{SITIO}x</link><pubDate>Fri, 31 Dec 9999 23:59:59 -0300</pubDate></item></channel>'.encode())
        self.assertEqual(len(n.leer(imposible)), 1)
        self.guardar([('Dólar', SITIO + 'd', 1)], 'finanzas')
        respuestas = {'economia': RecursionError('x'), 'finanzas': b'<html><body>Error</body></html>', 'novedades-fiscales': canal(('Fallo', SITIO + 'f', 1))}
        def bajar(cual):
            if isinstance(respuestas[cual], Exception):
                raise respuestas[cual]
            return respuestas[cual]
        with patch.object(n, 'bajar', bajar):
            n.actualizar(timezone.now())
        self.assertEqual(sorted(self.titulos()), ['Dólar', 'Fallo'])

    def test_no_sigue_a_otro_sitio_ni_espera_de_mas(self):
        """Contra un servidor de verdad, en esta misma computadora."""
        pedidos, soltar = [], threading.Event()
        class Medio(BaseHTTPRequestHandler):
            def do_GET(self):
                pedidos.append(self.path)
                if 'economia' in self.path:
                    self.send_response(302)
                    self.send_header('Location', '/otro-sitio')
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    while not soltar.wait(.05):       # De a un byte, para siempre.
                        self.wfile.write(b' ')
                        self.wfile.flush()
            def log_message(self, *a):
                pass
        servidor = ThreadingHTTPServer(('127.0.0.1', 0), Medio)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        self.addCleanup(soltar.set)
        pedir = n.urllib.request.Request
        local = lambda url, **k: pedir(url.replace(f'https://{n.SITIO}', f'http://127.0.0.1:{servidor.server_port}'), **k)
        with patch.object(n.urllib.request, 'Request', local), patch.object(n, 'PLAZO', .4):
            with self.assertRaises(HTTPError):
                n.bajar('economia')
            with self.assertRaises(TimeoutError):
                n.bajar('finanzas')
        self.assertEqual(pedidos, ['/rss/pages/economia.xml', '/rss/pages/finanzas.xml'])

    def test_apagadas_no_piden_nada(self):
        with override_settings(FINAUTO_NOTICIAS=False), patch.object(n, 'bajar') as bajar:
            n.actualizar(timezone.now())
        bajar.assert_not_called()

    def test_un_error_no_frena_la_tanda_ni_abre_un_aviso(self):
        with patch.object(n, 'actualizar', side_effect=RuntimeError('texto')), patch('datos.afuera.diario', return_value='respaldo hecho'), \
                patch('datos.afuera.problema', return_value=None), patch('datos.tanda.close_old_connections'):  # Cerrarla cortaría la prueba.
            salida = StringIO()
            call_command('tanda', stdout=salida)
        self.assertIn('respaldo hecho', salida.getvalue())
        self.assertFalse(m.Aviso.objects.exists())

    def test_en_pantalla_va_escapada_y_sin_avisarle_al_medio_de_donde_viene(self):
        self.guardar([('IVA <script>alert(1)</script>', SITIO + 'a?b=1&c="2', 1)])
        cliente = m.Cliente.objects.create(codigo='ejemplo', nombre='Ejemplo')
        usuario = get_user_model().objects.create_user(username='lectura')
        usuario.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        self.client.force_login(usuario)
        html = self.client.get(f'/c/{cliente.codigo}/').content.decode()
        self.assertNotIn('<script>alert', html)
        self.assertEqual(html.count('IVA &lt;script&gt;'), 2)
        self.assertEqual(html.count('target="_blank" rel="noopener noreferrer"'), 2)
        self.assertEqual(html.count('rel="noopener noreferrer" tabindex="-1"'), 1)
        self.assertNotIn('texto de la nota', html)
