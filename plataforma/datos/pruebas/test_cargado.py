"""Llevar lo cargado a mano de una plataforma a otra. Datos inventados."""
import base64
import json
from datetime import date, datetime
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from datos import cargado, cobranza, iva, memoria, models as m
from datos.pruebas.test_iva import OTRO, recibidos


class CargadoPrueba(TestCase):
    def setUp(self):
        self.cliente = m.Cliente.objects.create(codigo='a', nombre='Comercio A')
        self.otro = m.Cliente.objects.create(codigo='b', nombre='Comercio B')
        m.ParametroCliente.objects.create(cliente=self.cliente, nombre='factor_costo', valor=Decimal('1.4'))
        m.Vencimiento.objects.create(cliente=self.cliente, cuenta='Banco 1', linea='x', dia=date(2026, 5, 1))
        m.Clasificacion.objects.create(cliente=self.cliente, clave='PROVEEDOR', entra=False, texto='Proveedor inventado', cuenta='Marketing')
        m.IvaMes.objects.create(cliente=self.cliente, mes=date(2026, 5, 1), importacion=Decimal('10.50'))
        memoria.guardar_propio(self.cliente, 'bancos', 'descubierto.json', dict(visto=5, cuentas={'GALICIA 123': {'2026-05-01': '100.00'}}))
        corrida = m.Corrida.objects.create(cliente=self.cliente, fuente='Tango_a_cobrar A', inicio=timezone.now(), fin=timezone.now(), estado='ok')
        for n in range(3):
            m.Carga.todos.create(cliente=self.cliente, solapa='Tango_a_cobrar', clave=str(n), datos=dict(cliente='Deudor inventado', vencimiento='2026-05-01'), corrida_alta=corrida, corrida_baja=corrida, baja_en=timezone.make_aware(datetime(2026, 5, 11, 12)))
        self.subir(self.cliente, recibidos(('10/05/2026', 1, 100)))

    def subir(self, cliente, contenido):
        _, leido = iva.leer(ContentFile(contenido, name='recibidos.xlsx'))
        desde, hasta = iva.periodo(leido, date(2026, 12, 31))
        return m.LibroArca.objects.create(cliente=cliente, lado=leido['lado'], nombre='recibidos.xlsx', sha256=f'{desde}', contenido=contenido, cuit=leido['cuit'], desde=desde, hasta=hasta, datos=leido['datos'])

    def sacar(self):
        """Como si del otro lado el cliente fuera nuevo."""
        texto, quedan = cargado.juntar(self.cliente)
        self.assertEqual(quedan, [])
        return texto.replace('"cliente": "a"', '"cliente": "b"')

    def test_llega_todo_igual_y_dos_veces_no_duplica(self):
        texto = self.sacar()
        self.assertEqual(cargado.sumar(self.otro, texto), dict(parametros=1, vencimientos=1, clasificaciones=1, iva=1, libros=1, lecturas=1, pagadas=3))
        self.assertEqual(set(cargado.sumar(self.otro, texto).values()), {0})
        for modelo, campos, _ in cargado.LISTAS.values():
            self.assertEqual(*[list(modelo.objects.filter(cliente=c).values(*campos)) for c in (self.cliente, self.otro)])
        uno, dos = (m.LibroArca.objects.get(cliente=c) for c in (self.cliente, self.otro))
        self.assertEqual([(x.lado, x.desde, x.hasta, x.datos, x.cuit, bytes(x.contenido)) for x in (uno,)], [(x.lado, x.desde, x.hasta, x.datos, x.cuit, bytes(x.contenido)) for x in (dos,)])
        self.assertEqual(memoria.leer_propio(self.otro, 'bancos', 'descubierto.json')['cuentas'], {'GALICIA 123': {'2026-05-01': '100.00'}})
        self.assertEqual(cobranza.demoras(self.otro), {'DEUDOR INVENTADO': 10})
        self.assertEqual(cobranza.demoras(self.otro), cobranza.demoras(self.cliente))

    def test_traer_de_nuevo_no_cuenta_dos_veces_un_cobro(self):
        cargado.sumar(self.otro, self.sacar())
        corrida = m.Corrida.objects.create(cliente=self.otro, fuente='Tango_a_cobrar A', inicio=timezone.now(), fin=timezone.now(), estado='ok')
        for n, (cliente, suya) in enumerate(((self.cliente, m.Corrida.objects.get(cliente=self.cliente)), (self.otro, corrida))):
            m.Carga.todos.create(cliente=cliente, solapa='Tango_a_cobrar', clave='nueva', datos=dict(cliente='Deudor inventado', vencimiento='2026-05-01'), corrida_alta=suya, corrida_baja=suya, baja_en=timezone.now())
        self.assertEqual(len(cobranza.pagadas(self.otro)['DEUDOR INVENTADO']), 4)
        cargado.sumar(self.otro, self.sacar())
        self.assertEqual(len(cobranza.pagadas(self.otro)['DEUDOR INVENTADO']), 4)

    def test_todo_lo_que_se_carga_a_mano_viaja_o_se_avisa(self):
        suyos = {x for x in apps.get_app_config('datos').get_models() if issubclass(x, m.HechoAca)}
        self.assertEqual(suyos - {f[0] for f in cargado.LISTAS.values()} - {m.LibroArca} - set(cargado.NO_VIAJAN), set())

    def test_no_pisa_lo_que_ya_estaba(self):
        m.Clasificacion.objects.create(cliente=self.otro, clave='PROVEEDOR', entra=False, texto='x', cuenta='Otra cosa')
        m.ParametroCliente.objects.create(cliente=self.otro, nombre='factor_costo', valor=2)
        cargado.sumar(self.otro, self.sacar())
        self.assertEqual(m.Clasificacion.objects.get(cliente=self.otro).cuenta, 'Otra cosa')
        self.assertEqual(m.ParametroCliente.objects.get(cliente=self.otro).valor, 2)

    def test_lo_que_no_sirve_no_deja_nada_a_medias(self):
        bueno = json.loads(self.sacar())
        malos = [b'', b'[]', '{"formato": 1}', json.dumps(bueno | {'cliente': 'a'}), json.dumps(bueno | {'formato': 9}), *(json.dumps(bueno | {'pagadas': x}) for x in ([1], {}, dict(bueno['pagadas'], dias={'X': ['1']}), dict(bueno['pagadas'], hasta='2099-01-01T00:00:00+00:00'))),
                 json.dumps(bueno | {'lecturas': [1]}), json.dumps(bueno | {'libros': [dict(bueno['libros'][0], contenido=base64.b64encode(recibidos(('10/05/2014', 1, 100))).decode())]}), json.dumps(bueno | {'lecturas': {'cuentas': {'../x': {}}}}),
                 json.dumps(bueno | {'iva': [dict(bueno['iva'][0], cliente_id=self.cliente.pk)]}), json.dumps(bueno | {'libros': [dict(bueno['libros'][0], contenido='QUJD')]}),
                 json.dumps(bueno | {'clasificaciones': [dict(bueno['clasificaciones'][0], clave='')]})]
        for malo in malos:
            with self.assertRaises(ValidationError, msg=str(malo)[:80]):
                cargado.sumar(self.otro, malo)
            self.assertFalse(m.ParametroCliente.objects.filter(cliente=self.otro).exists())

    def test_los_archivos_de_arca_de_otra_empresa_no_entran(self):
        self.subir(self.otro, recibidos(('11/05/2026', 2, 50), cuit=OTRO))
        with self.assertRaisesMessage(ValidationError, 'de otra empresa'):
            cargado.sumar(self.otro, self.sacar())

    def test_avisa_lo_que_no_viaja(self):
        m.Comprobante.objects.create(cliente=self.cliente, quien='X', importe=1, moneda='ARS', fecha=date(2026, 5, 1), vence=date(2026, 5, 1))
        with TemporaryDirectory() as carpeta:
            salida, ruta = StringIO(), Path(carpeta, 'cargado.json')
            call_command('cargado_a_mano', cliente='a', sacar=str(ruta), stdout=salida)
            self.assertIn('no viaja: comprobante', salida.getvalue())
            self.assertEqual(ruta.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                call_command('cargado_a_mano', cliente='a', sacar=str(ruta), stdout=salida)
            salida = StringIO()
            call_command('cargado_a_mano', cliente='a', archivo=str(ruta), stdout=salida)
            self.assertIn('[ok]', salida.getvalue())
