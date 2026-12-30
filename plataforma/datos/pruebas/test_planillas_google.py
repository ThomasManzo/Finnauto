"""Bajar una planilla de Google, con un Google de mentira y una clave creada en el momento."""
import io
import json
import os
from base64 import urlsafe_b64decode
from datetime import datetime, timezone as zona
from io import StringIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs
from zipfile import ZipFile

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import CommandError, call_command
from openpyxl import Workbook

from datos import models as m, planillas_google as g, traer
from datos.pruebas.test_traer import URL, Carpetas

NUMERO = 'planilla-inventada-0001'
CAMBIO = datetime(2026, 12, 20, 15, 30, tzinfo=zona.utc)


def sin_hoja(excel):
    """Un paquete entero al que le falta la hoja que el libro nombra."""
    salida = io.BytesIO()
    with ZipFile(io.BytesIO(excel)) as de, ZipFile(salida, 'w') as a:
        for parte in de.infolist():
            if 'sheet1' not in parte.filename:
                a.writestr(parte, de.read(parte))
    return salida.getvalue()


def roto(excel):
    """Un paquete que abre, con los datos de la hoja arruinados."""
    with ZipFile(io.BytesIO(excel)) as de:
        parte = de.getinfo('xl/worksheets/sheet1.xml')
    desde = parte.header_offset + 30 + len(parte.filename)
    return excel[:desde] + b'\xff' * parte.compress_size + excel[desde + parte.compress_size:]


class Google:
    """Contesta como Google y anota lo que le piden."""
    def __init__(self, clave):
        self.clave, self.pedidos, self.cambio, self.error, self.excel = clave, [], CAMBIO, {}, self.libro(1)
        self.milesimas = '123'

    def libro(self, valor):
        libro, archivo = Workbook(), io.BytesIO()
        libro.active.append([valor])
        libro.save(archivo)
        return archivo.getvalue()

    def open(self, pedido, timeout):
        que = 'pase' if pedido.full_url == g.LLAVES else 'excel' if '/export?' in pedido.full_url else 'hora'
        self.pedidos.append(que)
        if que in self.error:
            raise HTTPError(pedido.full_url, self.error[que], 'x', {}, io.BytesIO(b'detalle privado'))
        if que == 'pase':
            cuerpo, _, firma = parse_qs(pedido.data.decode())['assertion'][0].rpartition('.')
            sacar = lambda t: urlsafe_b64decode(t + '=' * (-len(t) % 4))
            self.clave.public_key().verify(sacar(firma), cuerpo.encode(), padding.PKCS1v15(), hashes.SHA256())
            self.pide = json.loads(sacar(cuerpo.split('.')[1]))
            return io.BytesIO(b'{"access_token": "pase-inventado"}')
        assert pedido.get_header('Authorization') == 'Bearer pase-inventado' and pedido.get_method() == 'GET' and NUMERO in pedido.full_url
        return io.BytesIO(self.excel if que == 'excel' else json.dumps({'modifiedTime': self.cambio.strftime('%Y-%m-%dT%H:%M:%S.') + self.milesimas + 'Z'}).encode())


class PlanillasGoogle(Carpetas):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clave = rsa.generate_private_key(65537, 2048)
        pem = cls.clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        cls.permiso = json.dumps({'type': 'service_account', 'client_email': 'lector@inventado.iam.gserviceaccount.com', 'private_key': pem, 'token_uri': 'https://otro.ejemplo/'})

    def setUp(self):
        super().setUp()
        self.google, self.archivo = Google(self.clave), self.base / 'copia.xlsx'
        for parche in (patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=Fernet.generate_key().decode()), patch.object(g.urllib.request, 'build_opener', lambda *a: self.google)):
            parche.start()
            self.addCleanup(parche.stop)
        self.lista.write_text(json.dumps({'clientes': [{'codigo': 'ejemplo', 'pasos': [], 'google': [{'planilla': NUMERO, 'archivo': str(self.archivo)}]}]}))

    def guardar(self, texto=None):
        salida = StringIO()
        with patch('sys.stdin', StringIO(texto or self.permiso)):
            call_command('planilla_google', stdout=salida)
        self.google.pedidos.clear()
        return salida.getvalue()

    def test_una_planilla_vacia_no_reemplaza_a_la_buena(self):
        self.guardar()
        self.pasada()
        buena = self.archivo.read_bytes()
        self.google.excel, self.google.milesimas = self.google.libro(None), '124'
        self.assertFalse(self.pasada(forzar=True)[0])
        self.assertEqual(self.archivo.read_bytes(), buena)

    def test_guarda_el_permiso_cifrado_y_solo_si_google_lo_acepta(self):
        self.google.error = {'pase': 401}
        for malo in (self.permiso, '{}', 'x', '[]', self.permiso.replace('service_account', 'authorized_user'), self.permiso.replace('gserviceaccount', 'ejemplo')):
            with self.assertRaises(CommandError) as error:
                self.guardar(malo)
            self.assertNotIn('PRIVATE', str(error.exception))
        self.assertFalse(g.hay_permiso())
        self.google.error = {}
        dicho = self.guardar()
        self.assertIn('lector@inventado', dicho)
        self.assertNotIn('PRIVATE', dicho + str(m.RegistroAcceso.objects.values_list('detalle', flat=True)))
        self.assertNotIn(b'PRIVATE', bytes(m.Secreto.objects.get().valor_cifrado))
        self.assertEqual((self.google.pide['scope'], self.google.pide['aud']), (g.PERMISO, g.LLAVES))

    def test_una_lista_mal_anotada_no_frena_lo_demas(self):
        self.guardar()
        self.lista.write_text(json.dumps({'clientes': [{'codigo': 'ejemplo', 'google': [{'planilla': NUMERO}], 'pasos': [['importar_csv', str(self.datos)]]}]}))
        bien, dicho = self.pasada()
        self.assertEqual((bien, dicho[-1], self.corridas()), (False, 'ejemplo · importar_csv: Al día.', 1))
        self.assertEqual(traer.problemas(self.cliente), [('Planilla de Google', 'No se pudo leer la lista de planillas de los clientes.')])

    def test_baja_solo_si_cambio(self):
        self.assertEqual((self.pasada(), self.google.pedidos), ((True, []), []))  # Sin permiso no hace nada.
        self.guardar()
        self.assertEqual((self.pasada(), self.google.pedidos), ((True, []), ['pase', 'hora', 'excel']))
        self.assertEqual((self.archivo.read_bytes(), int(self.archivo.stat().st_mtime)), (self.google.excel, int(CAMBIO.timestamp())))
        self.google.pedidos.clear()
        self.pasada()
        self.assertEqual(self.google.pedidos, [])          # Espera su rato.
        self.pasada(forzar=True)
        self.assertEqual(self.google.pedidos, ['pase', 'hora'])
        self.google.milesimas, self.google.excel = '124', self.google.libro(2)  # Otro cambio en el mismo segundo.
        self.hace(hours=4)
        self.pasada()
        self.assertEqual(self.archivo.read_bytes(), self.google.excel)

    def test_si_falla_queda_la_copia_buena_y_se_ve(self):
        self.guardar()
        self.pasada()
        buena, self.google.cambio = self.archivo.read_bytes(), CAMBIO.replace(hour=18)
        for error, excel, dice in (({'hora': 404}, buena, 'no está compartida'), ({'excel': 403}, buena, 'no dejó leer'), ({'pase': 400}, buena, 'no aceptó'), ({}, b'<html>', 'un Excel'), ({}, buena[:-900], 'un Excel'), ({}, sin_hoja(buena), 'un Excel'), ({}, roto(buena), 'un Excel')):
            self.google.error, self.google.excel = error, excel
            bien, dicho = self.pasada(forzar=True)
            self.assertFalse(bien)
            self.assertIn(dice, dicho[0])
            self.assertNotIn('privado', dicho[0])
            self.assertEqual((self.archivo.read_bytes(), [a.name for a in self.base.glob('.bajando*')]), (buena, []))
            self.assertEqual([de for de, _ in traer.problemas(self.cliente)], ['Planilla de Google'])
        equipo = get_user_model().objects.create_user('equipo', password='inventada-larga-1')
        equipo.user_permissions.add(Permission.objects.get(codename='ver_todos_los_clientes'))
        self.client.force_login(equipo)
        self.assertContains(self.client.get(URL), 'Planilla de Google')
        with patch.object(g, 'MAXIMO', 10):
            self.assertIn('demasiado grande', self.pasada(forzar=True)[1][0])
        self.google.error, self.google.excel = {}, buena
        self.assertEqual((self.pasada(forzar=True)[0], traer.problemas(self.cliente)), (True, []))
