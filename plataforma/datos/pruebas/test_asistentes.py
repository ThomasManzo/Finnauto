"""Preguntar desde Claude o ChatGPT. Personas, llaves y números inventados."""
import base64
import hashlib
import json
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from datos import asistentes, models as m
from datos.acceso import para_usuario
from datos.pruebas import test_gestion
from datos.pruebas.test_inicio import HOY
from datos.respuestas import responder

CLAUDE, CHATGPT = asistentes.PROGRAMAS
SECRETO = 'v' * 50
DESAFIO = base64.urlsafe_b64encode(hashlib.sha256(SECRETO.encode()).digest()).decode().rstrip('=')
YO = 'http://testserver/conector/a'


@override_settings(FINAUTO_ASISTENTES=True)
class AsistentesPrueba(TestCase):
    for nombre in ('cuenta', 'saldo', 'venta', 'carga', 'deuda', 'tango', 'corrida'):
        locals()[nombre] = getattr(test_gestion.GestionPrueba, nombre)

    def setUp(self):
        test_gestion.GestionPrueba.setUp(self)
        self.afuera = Client(enforce_csrf_checks=True)

    def pedir(self, navegador=None, metodo='get', codigo='a', accion='permitir', **cambios):
        datos = dict(response_type='code', client_id=CLAUDE, redirect_uri=asistentes.PROGRAMAS[CLAUDE][1], code_challenge=DESAFIO, code_challenge_method='S256', state='xyz', resource=f'http://testserver/conector/{codigo}')
        datos = {k: v for k, v in dict(datos, **cambios).items() if v is not None}
        direccion = f'/conector/{codigo}/permiso?' + urlencode(datos)
        navegador = navegador or self.client
        return navegador.get(direccion) if metodo == 'get' else navegador.post(direccion, dict(accion=accion))

    def vuelta(self, r):
        self.assertEqual(r.status_code, 302)
        partes = urlsplit(r['Location'])
        return f'{partes.scheme}://{partes.netloc}{partes.path}', {k: v[0] for k, v in parse_qs(partes.query).items()}

    def canjear(self, bien=True, codigo='a', **cambios):
        datos = {k: v for k, v in dict(dict(grant_type='authorization_code', client_id=CLAUDE, redirect_uri=asistentes.PROGRAMAS[CLAUDE][1], code_verifier=SECRETO, resource=f'http://testserver/conector/{codigo}'), **cambios).items() if v is not None}
        r = self.afuera.post(f'/conector/{codigo}/llave', datos)
        self.assertEqual(r.status_code, 200 if bien else 400, r.content)
        self.assertIn('no-store', r['Cache-Control'])
        return r.json()

    def conectar(self, navegador=None):
        return self.canjear(code=self.vuelta(self.pedir(navegador, 'post'))[1]['code'])

    def renovar(self, llaves, bien=True, **otros):
        return self.canjear(bien, grant_type='refresh_token', refresh_token=llaves['refresh_token'], code_verifier=None, redirect_uri=None, **otros)

    def llamar(self, llave, metodo='tools/list', codigo='a', encabezados=None, pk=1, **params):
        cuerpo = dict(jsonrpc='2.0', method=metodo, params=params, **({'id': pk} if pk is not None else {}))
        return self.afuera.post(f'/conector/{codigo}', json.dumps(cuerpo), content_type='application/json', headers={**({'Authorization': f'Bearer {llave}'} if llave else {}), **(encabezados or {})})

    def usar(self, llave, nombre, **argumentos):
        r = self.llamar(llave, 'tools/call', name=nombre, arguments=argumentos).json()['result']
        return r['content'][0]['text'], r['isError']

    # --- Entrar

    def test_lo_que_lee_el_programa_antes_de_entrar(self):
        r = self.llamar(None)
        self.assertEqual(r.status_code, 401)
        donde = r['WWW-Authenticate'].split('"')[1]
        self.assertEqual(donde, 'http://testserver/.well-known/oauth-protected-resource/conector/a')
        recurso = self.afuera.get(urlsplit(donde).path).json()
        self.assertEqual((recurso['resource'], recurso['authorization_servers']), (YO, [YO]))
        servidor = self.afuera.get('/.well-known/oauth-authorization-server/conector/a').json()
        self.assertEqual((servidor['issuer'], servidor['code_challenge_methods_supported'], servidor['token_endpoint_auth_methods_supported'], servidor['client_id_metadata_document_supported']), (YO, ['S256'], ['none'], True))
        # Un cliente que no existe se ve igual: no sirve para averiguar quiénes son.
        self.assertEqual(self.afuera.get('/.well-known/oauth-authorization-server/conector/nadie').status_code, 200)
        self.assertEqual(self.llamar(None, codigo='nadie').status_code, 401)

    def test_entrar_de_punta_a_punta(self):
        self.assertEqual(self.pedir(Client()).status_code, 302)  # Sin sesión, primero ingresa.
        r = self.pedir()
        self.assertContains(r, 'Claude quiere consultar los números de Comercio A')
        self.assertIn("form-action 'self' https://claude.ai;", r['Content-Security-Policy'])
        self.assertFalse(m.Asistente.objects.exists())
        donde, datos = self.vuelta(self.pedir(metodo='post'))
        self.assertEqual((donde, datos['state'], datos['iss']), ('https://claude.ai/api/mcp/auth_callback', 'xyz', YO))
        llaves = self.canjear(code=datos['code'])
        self.assertEqual((llaves['token_type'], llaves['expires_in']), ('Bearer', 3600))
        self.assertEqual([t['name'] for t in self.llamar(llaves['access_token']).json()['result']['tools']][-2:], ['para_resolver', 'vencimientos'])
        # En la base queda la huella, nunca la llave.
        guardado = repr(m.Asistente.objects.values().get()) + repr(list(m.RegistroAcceso.objects.values_list('detalle', flat=True)))
        for secreto in (datos['code'], llaves['access_token'], llaves['refresh_token']):
            self.assertNotIn(secreto, guardado)
        self.assertNotIn('form-action \'self\' https', self.client.get('/c/a/conexiones/')['Content-Security-Policy'])

    def test_chatgpt_vuelve_a_lo_suyo(self):
        donde, _ = self.vuelta(self.pedir(metodo='post', client_id=CHATGPT, redirect_uri=asistentes.PROGRAMAS[CHATGPT][1]))
        self.assertEqual(donde, 'https://chatgpt.com/connector_platform_oauth_redirect')

    def test_nadie_mas_se_puede_presentar(self):
        for cambios in (dict(client_id='https://malo.test/cliente.json'), dict(client_id=None), dict(redirect_uri='https://malo.test/'), dict(redirect_uri=asistentes.PROGRAMAS[CHATGPT][1]), dict(redirect_uri=asistentes.PROGRAMAS[CLAUDE][1] + '/x'), dict(codigo='nadie')):
            for metodo in ('get', 'post'):
                r = self.pedir(metodo=metodo, **cambios)
                self.assertEqual(r.status_code, 400, cambios)  # No se manda a nadie a ningún lado.
        for cambios, error in ((dict(response_type='token'), 'unsupported_response_type'), (dict(code_challenge_method='plain'), 'invalid_request'), (dict(code_challenge='corto'), 'invalid_request'), (dict(code_challenge=None), 'invalid_request'), (dict(resource='http://testserver/conector/b'), 'invalid_target')):
            self.assertEqual(self.vuelta(self.pedir(metodo='post', **cambios))[1]['error'], error)
        self.assertEqual(self.vuelta(self.pedir(metodo='post', accion='no'))[1]['error'], 'access_denied')
        self.assertFalse(m.Asistente.objects.exists())

    def test_el_codigo_vale_una_vez_y_solo_para_quien_lo_pidio(self):
        nuevo = lambda: self.vuelta(self.pedir(metodo='post'))[1]['code']
        for cambios in (dict(code_verifier='otro' * 15), dict(redirect_uri='https://malo.test/'), dict(client_id=CHATGPT), dict(code_verifier=None), dict(codigo='b')):
            self.assertEqual(self.canjear(False, code=nuevo(), **cambios)['error'], 'invalid_grant')
        self.assertEqual(self.canjear(False, code='x', client_id='https://malo.test')['error'], 'invalid_client')
        self.assertEqual(self.canjear(False, code=nuevo(), grant_type='password')['error'], 'unsupported_grant_type')
        self.assertEqual(self.canjear(False, code=nuevo(), resource='http://otro.test')['error'], 'invalid_target')
        self.assertEqual(self.canjear(False, code='', grant_type='refresh_token')['error'], 'invalid_grant')
        viejo = nuevo()
        m.Asistente.objects.update(renueva_vence=timezone.now() - timedelta(seconds=1))
        self.canjear(False, code=viejo)
        # Repetido: se corta también lo que ya se había entregado.
        codigo = nuevo()
        llaves = self.canjear(code=codigo)
        self.canjear(False, code=codigo)
        self.assertEqual(self.llamar(llaves['access_token']).status_code, 401)

    def test_renovar(self):
        primera = self.conectar()
        m.Asistente.objects.update(llave_vence=timezone.now())
        self.assertEqual(self.llamar(primera['access_token']).status_code, 401)
        segunda = self.renovar(primera)
        self.assertEqual(self.llamar(segunda['access_token']).status_code, 200)
        tercera = self.renovar(primera)  # Se perdió la respuesta y probó otra vez, enseguida.
        self.assertEqual(self.llamar(tercera['access_token']).status_code, 200)
        cuando = m.Asistente.objects.get().renovado_en
        tercera = self.renovar(primera)
        self.assertEqual(m.Asistente.objects.get().renovado_en, cuando)  # Repetirla no estira el minuto.
        m.Asistente.objects.update(renovado_en=timezone.now() - timedelta(minutes=5))
        self.assertEqual(self.renovar(primera, False)['error'], 'invalid_grant')  # Una vieja, más tarde: se corta todo.
        self.assertEqual(self.llamar(tercera['access_token']).status_code, 401)
        self.renovar(tercera, False)
        otra = self.conectar()
        m.Asistente.objects.update(renueva_vence=timezone.now())
        self.renovar(otra, False)

    def test_deja_de_andar_en_el_momento(self):
        duena = get_user_model().objects.create_user('duena', password='una frase inventada')
        rol, navegador = m.Membresia.objects.create(usuario=duena, cliente=self.a, rol='dueno'), Client()
        navegador.force_login(duena)
        anda = lambda llaves: self.llamar(llaves['access_token']).status_code == 200
        llaves = self.conectar(navegador)
        self.assertTrue(anda(llaves))
        self.assertEqual(self.llamar(llaves['access_token'], codigo='b').status_code, 401)  # Solo para ese cliente.
        for modelo, campo, mal, bien in ((m.Membresia, 'rol', 'operativo', 'dueno'), (get_user_model(), 'is_active', False, True), (m.Cliente, 'activo', False, True)):
            cual = modelo.objects.filter(pk={m.Membresia: rol.pk, get_user_model(): duena.pk, m.Cliente: self.a.pk}[modelo])
            cual.update(**{campo: mal})
            self.assertFalse(anda(llaves), campo)
            cual.update(**{campo: bien})
            self.assertTrue(anda(llaves), campo)
        with self.settings(FINAUTO_ASISTENTES=False):
            self.assertEqual(self.llamar(llaves['access_token']).status_code, 404)
        duena.set_password('otra frase inventada')
        duena.save()
        self.assertFalse(anda(llaves))
        self.renovar(llaves, False)

    def test_quien_puede_y_desconectar(self):
        for rol in ('admin', 'operativo'):
            persona, navegador = get_user_model().objects.create_user(rol), Client()
            m.Membresia.objects.create(usuario=persona, cliente=self.a, rol=rol)
            navegador.force_login(persona)
            self.assertEqual(self.pedir(navegador).status_code, 400)
            self.assertEqual(navegador.get('/c/a/conexiones/preguntar/').status_code, 404)
        llaves = self.conectar()
        pantalla = self.client.get('/c/a/conexiones/preguntar/')
        self.assertContains(pantalla, YO)
        self.assertContains(pantalla, 'Desconectar')
        pk = m.Asistente.objects.get().pk
        self.client.post('/c/b/conexiones/preguntar/', dict(asistente=pk))
        self.assertEqual(self.llamar(llaves['access_token']).status_code, 200)
        self.client.post('/c/a/conexiones/preguntar/', dict(asistente=pk))
        self.assertEqual(self.llamar(llaves['access_token']).status_code, 401)
        # Conectar de nuevo reemplaza lo anterior de esa persona.
        una, otra = self.conectar(), self.conectar()
        self.assertEqual([self.llamar(x['access_token']).status_code for x in (una, otra)], [401, 200])

    @override_settings(FINAUTO_ASISTENTES=False)
    def test_apagado_no_existe(self):
        for direccion in ('/conector/a/permiso', '/.well-known/oauth-protected-resource/conector/a', '/.well-known/oauth-authorization-server/conector/a', '/c/a/conexiones/preguntar/'):
            self.assertEqual(self.client.get(direccion).status_code, 404)
        self.assertEqual(self.afuera.post('/conector/a/llave').status_code, 404)
        self.assertNotContains(self.client.get('/c/a/conexiones/'), 'ChatGPT')

    # --- El protocolo

    def test_los_dos_protocolos(self):
        llave = self.conectar()['access_token']
        r = self.llamar(llave, 'initialize', protocolVersion='2025-06-18', capabilities={}, clientInfo={}).json()['result']
        self.assertEqual((r['protocolVersion'], list(r['capabilities']), r['serverInfo']['name']), ('2025-06-18', ['tools'], 'finauto'))
        self.assertEqual(self.llamar(llave, 'initialize', protocolVersion='1999-01-01').json()['result']['protocolVersion'], '2025-11-25')
        r = self.llamar(llave, 'notifications/initialized', pk=None)
        self.assertEqual((r.status_code, r.content), (202, b''))
        self.assertEqual(self.llamar(llave, 'ping').json()['result'], {})
        self.assertEqual(self.llamar(llave, 'nada').json()['error']['code'], -32601)
        nueva = lambda metodo, encabezados=(), version='2026-07-28', **p: self.llamar(llave, metodo, encabezados={'MCP-Protocol-Version': version, 'Mcp-Method': metodo, **dict(encabezados)}, _meta={'io.modelcontextprotocol/protocolVersion': version}, **p)
        r = nueva('server/discover').json()['result']
        self.assertEqual((r['resultType'], r['supportedVersions'][0], r['cacheScope']), ('complete', '2026-07-28', 'private'))
        r = nueva('tools/list').json()['result']
        self.assertEqual((r['resultType'], r['cacheScope']), ('complete', 'private'))
        for t in r['tools']:
            self.assertTrue(t['annotations']['readOnlyHint'] and t['title'] and t['inputSchema']['type'] == 'object')
        self.assertEqual(nueva('tools/call', {'Mcp-Name': 'vencimientos'}, name='vencimientos', arguments=dict(lado='pagar')).json()['result']['isError'], False)
        for r, estado, codigo in ((nueva('tools/call', {'Mcp-Name': 'otra'}, name='vencimientos'), 400, -32020), (nueva('tools/list', {'Mcp-Method': 'x'}), 400, -32020), (nueva('tools/list', version='2030-01-01'), 400, -32022), (nueva('nada'), 404, -32601),
                                  (self.llamar(llave, encabezados={'MCP-Protocol-Version': '2020-01-01'}), 400, -32022), (self.llamar(llave, 'tools/call', name='borrar'), 200, -32602), (self.llamar(llave, 'tools/call', name='vencimientos', arguments=[1]), 200, -32602)):
            self.assertEqual((r.status_code, r.json()['error']['code']), (estado, codigo))

    def test_pedidos_rotos_y_de_otro_sitio(self):
        llave = self.conectar()['access_token']
        manda = lambda cuerpo, **h: self.afuera.post('/conector/a', cuerpo, content_type='application/json', headers={'Authorization': f'Bearer {llave}', **h}).status_code
        for cuerpo in (b'', b'{', b'[]', b'[{"method":"ping"}]', b'{"method":1}', b'{"method":"ping","params":[]}', b'{"method":"ping","id":{}}', b'[' * 50000, b'"' + b'x' * 70000 + b'"', b'\xff'):
            self.assertEqual(manda(cuerpo), 400, cuerpo[:30])
        self.assertEqual(manda(b'{"method":"ping","id":1}', Origin='https://malo.test'), 403)
        self.assertEqual(manda(b'{"method":"ping","id":1}', Origin='https://claude.ai'), 200)
        self.assertEqual(self.afuera.get('/conector/a', headers={'Authorization': f'Bearer {llave}'}).status_code, 405)
        self.assertEqual(self.afuera.post(f'/conector/a?access_token={llave}', '{}', content_type='application/json').status_code, 401)

    # --- Lo que contesta

    def test_contesta_lo_mismo_que_las_pantallas(self):
        self.tango(1, dias=5, pendiente='100.50')
        self.tango(2, dias=-3, pendiente='200')
        self.tango(3, dias=60, pendiente='900', proveedor='Otro & Cía')
        llave = self.conectar()['access_token']
        with patch('django.utils.timezone.localdate', return_value=HOY):
            texto, mal = self.usar(llave, 'vencimientos', lado='pagar')
            self.assertEqual((texto.split('\n')[0], mal), ('Para pagar en Comercio A, vencido y hasta el 21/01/2027: vencido, 1 por $ 200,00; por vencer, 1 por $ 100,50.', False))
            self.assertIn('- 27/12/2026: Proveedor inventado, $ 100,50. ', texto)
            self.assertIn('Otro & Cía, $ 900,00', self.usar(llave, 'vencimientos', lado='pagar', dias=90, vencidos=False)[0])
            self.assertNotIn('$ 200,00', self.usar(llave, 'vencimientos', lado='pagar', dias=90, vencidos=False)[0])
            self.assertIn('nada', self.usar(llave, 'vencimientos', lado='cobrar')[0])
            with patch('datos.asistentes.RENGLONES', 1):
                self.assertIn('Hay 1 más', self.usar(llave, 'vencimientos', lado='pagar')[0])
            texto, mal = self.usar(llave, 'consultar', medida='por_pagar')
            self.assertEqual(texto.split('\n')[0], responder(para_usuario(self.usuario), 'a', dict(medida='por_pagar'))['frase'])  # El mismo motor de siempre.
            texto, mal = self.usar(llave, 'para_resolver')
            self.assertFalse(mal)
            self.assertNotRegex(texto, r'<|&\w+;')
        for argumentos in (dict(), dict(lado='todo'), dict(lado='pagar', dias=91), dict(lado='pagar', dias=True), dict(lado='pagar', dias='5'), dict(lado='pagar', vencidos=1), dict(lado='pagar', borrar=1)):
            self.assertTrue(self.usar(llave, 'vencimientos', **argumentos)[1], argumentos)
        self.assertTrue(self.usar(llave, 'para_resolver', algo=1)[1])
        self.assertTrue(self.usar(llave, 'consultar', medida='borrar todo')[1])
        anotadas = m.RegistroAcceso.objects.filter(accion='respuesta_asistente')
        self.assertEqual(set(anotadas.values_list('usuario', 'cliente')), {(self.usuario.pk, self.a.pk)})

    def test_tope_por_minuto(self):
        llave = self.conectar()['access_token']
        with patch('datos.asistentes.POR_MINUTO', 2):
            self.assertEqual([self.usar(llave, 'vencimientos', lado='pagar')[1] for _ in range(3)], [False, False, True])
