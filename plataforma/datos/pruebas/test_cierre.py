"""«Presupuesto», «Para revisar» y «Cierre». Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
import io
import zipfile
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from datos import fugas, models as m
from datos.pruebas.test_cobranza import Base
from datos.pruebas.test_inicio import HOY


class MesPrueba(Base):
    def banco(self, fecha, importe, concepto='PAGO', categoria='PROVEEDORES', cuenta='NACION'):
        return m.Carga.objects.create(cliente=self.a, solapa='Banco_movimientos', clave=f'b{m.Carga.todos.count()}', fecha=fecha,
                                      datos=dict(fecha=fecha, cuenta=cuenta, categoria=categoria, concepto=concepto, importe=str(importe)))

    def post(self, url, estado=302, **datos):
        r = self.client.post(url, datos)
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    # --- Presupuesto

    def test_presupuesto(self):
        URL = '/c/a/mes/presupuesto/'
        for fecha, importe in (('2026-10-05', -300), ('2026-11-05', -500), ('2026-12-05', -450)):
            self.banco(fecha, importe, categoria='FLETES')
        self.banco('2026-12-06', 9000, categoria='COBRANZA')
        self.banco('2026-12-06', -10, categoria='TRANSFERENCIA INTERNA')
        f, = self.client.get(URL).context['filas']
        self.assertEqual((f['nombre'], f['real'], f['promedio'], f['puesto']), ('FLETES', 450, 400, None))
        self.post(URL + '?mes=2026-11', categoria='FLETES', importe='400')
        f, = self.client.get(URL).context['filas']
        self.assertEqual((f['puesto'], f['por_ciento'], f['tono'], f['queda']), (400, 112, 'rojo', -50))
        self.post(URL + '?mes=2026-12', categoria='FLETES', importe='600')
        self.assertEqual(self.client.get(URL).context['filas'][0]['tono'], 'verde')
        self.assertEqual(self.client.get(URL + '?mes=2026-11').context['filas'][0]['puesto'], 400)
        self.post(URL + '?mes=2026-12', categoria='FLETES', importe='')
        self.assertIsNone(self.client.get(URL).context['filas'][0]['puesto'])
        self.banco('2026-12-07', 800, categoria='FLETES')  # Volvió más de lo que se gastó.
        self.post(URL + '?mes=2026-12', categoria='FLETES', importe='600')
        f, = self.client.get(URL).context['filas']
        self.assertEqual((f['real'], f['queda'], f['por_ciento']), (0, 600, 0))
        self.post(URL + '?mes=2026-12', 400, categoria='FLETES', importe='mucho')
        self.post(URL + '?mes=2026-12', 400, categoria='OTRA', importe='1')

    # --- Para revisar

    def tipos(self):
        return [(x['tipo'], x['importe']) for x in fugas.buscar(self.a, HOY)]

    def test_pago_repetido(self):
        self.banco('2026-12-10', -50000, 'TRANSF COMERCIO INVENTADO')
        self.banco('2026-12-12', -50000, 'TRANSF COMERCIO INVENTADO')
        self.banco('2026-12-10', -50000, 'TRANSF OTRO COMERCIO')
        self.assertEqual(self.tipos(), [('repetido', 50000)])
        cual = fugas.buscar(self.a, HOY)[0]['clave']
        self.assertContains(self.client.get('/c/a/mes/revisar/'), 'Dos salidas iguales')
        self.post('/c/a/mes/revisar/', cual=cual)
        self.assertEqual(self.tipos(), [])

    def test_uno_que_volvio_o_una_costumbre_no_se_avisa(self):
        for dia in (10, 11):
            self.banco(f'2026-12-{dia}', -50000, 'TRANSF COMERCIO INVENTADO')
        self.banco('2026-12-12', 50000, 'TRANSF COMERCIO INVENTADO')
        for dia in (1, 3, 5, 7, 9):
            self.banco(f'2026-12-0{dia}', -20000, 'PEAJE INVENTADO')
        self.assertEqual(self.tipos(), [])

    def test_lo_que_saltó(self):
        for fecha, importe in (('2026-09-10', 100000), ('2026-10-10', 102000), ('2026-11-10', 105000), ('2026-12-10', 160000)):
            self.banco(fecha, -importe, 'ABONO SISTEMA INVENTADO')
            self.banco(fecha, -importe * (3 if fecha[6] == '1' else 1), 'COMPRA INVENTADA')
        self.assertEqual(self.tipos(), [('aumento', 58000)])

    def test_cobro_nuevo_del_banco(self):
        for mes in ('08', '09', '10', '11', '12'):
            self.banco(f'2026-{mes}-27' if mes == '08' else f'2026-{mes}-05', -5000, 'COMISION MANTENIMIENTO', 'GASTOS BANCARIOS')
        self.banco('2026-12-15', -8000, 'COMISION PAQUETE PREMIUM', 'GASTOS BANCARIOS')
        self.assertEqual(self.tipos(), [('banco', 8000)])

    def test_factura_dos_veces(self):
        for clave in ('1', '2'):
            f = self.tango(7, 5, '90000')
            f.datos['numero_interno'] = clave
            f.save()
        self.tango(8, 5, '90000')
        self.assertEqual(self.tipos(), [('factura', 90000)])

    # --- Cierre

    def test_cierre(self):
        URL = '/c/a/mes/cierre/'
        self.banco('2026-11-10', -100, 'ALGO RARO', 'OTROS')
        r = self.client.get(URL)
        self.assertEqual(r.context['mes'], '2026-11')
        estado = {p['clave']: p['listo'] for p in r.context['pasos']}
        self.assertEqual((estado['clasificar'], estado['bancos'], estado['pagos'], estado['sueldos']), (False, True, True, False))
        self.post(URL + '?mes=2026-11', 400, paso='mes', accion='hecho')
        for paso, listo in estado.items():
            if not listo:
                self.post(URL + '?mes=2026-11', paso=paso, accion='hecho')
        self.post(URL + '?mes=2026-11', paso='mes', accion='hecho')
        self.assertContains(self.client.get(URL), 'Cerrado')
        self.post(URL + '?mes=2026-11', paso='mes', accion='abrir')
        self.post(URL + '?mes=2026-11', paso='sueldos', accion='abrir')
        r = self.client.get(URL)
        self.assertEqual((r.context['cerrado'], r.context['faltan']), (None, 1))
        self.post(URL + '?mes=2026-12', 400, paso='mes', accion='hecho')

    def test_carpeta(self):
        URL = '/c/a/mes/cierre/?mes=2026-11&carpeta'
        self.assertContains(self.client.get(URL), "todavía no tiene nada")  # Avisa, sin dar error.
        self.banco('2026-11-10', -100)
        c = m.Comprobante.objects.create(cliente=self.a, quien='Comercio/../inventado', importe=1, moneda='ARS', fecha='2026-11-03', vence='2026-12-01')
        for n in (1, 2):
            m.Adjunto.objects.create(cliente=self.a, origen='Comprobante', clave=str(c.pk), nombre='factura.pdf', tipo='application/pdf', sha256=str(n), contenido=b'%PDF-')
        m.LibroArca.objects.create(cliente=self.a, lado='ventas', nombre='ventas.csv', sha256='0', contenido=b'x', desde='2026-11-01', hasta='2026-11-30', datos=[])
        r = self.client.get(URL)
        self.assertEqual(r['Content-Type'], 'application/zip')
        nombres = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
        self.assertEqual(sorted(nombres), ['ARCA/ventas.csv', 'Asientos 2026-11.xlsx', 'Comprobantes/03-11 Comercio-..-inventado factura (2).pdf', 'Comprobantes/03-11 Comercio-..-inventado factura.pdf'])

    def test_el_operativo_no_entra(self):
        persona = get_user_model().objects.create_user(username='operativo')
        m.Membresia.objects.create(cliente=self.a, usuario=persona, rol='admin')
        self.client.force_login(persona)
        for url in ('mes/presupuesto', 'mes/revisar', 'mes/cierre', 'conexiones', 'iva', 'impuestos/fechas'):
            self.assertEqual(self.client.get(f'/c/a/{url}/').status_code, 404, url)
        for url in ('pagos', 'cobros', 'gastos'):
            self.assertEqual(self.client.get(f'/c/a/{url}/').status_code, 200, url)
