"""«Para el contador», con movimientos inventados. Hoy es martes 22 de diciembre de 2026: el último mes terminado es noviembre."""
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from django.contrib.auth.models import Permission
from openpyxl import load_workbook

from datos import models as m
from datos.asientos import DIFERENCIA, PASES, PROVEEDORES, SIN_CLASIFICAR, del_banco, renglones, reunir, sumas
from datos.clasificar import clave
from datos.pruebas.test_inicio import ZONA
from datos.pruebas import test_bancos, test_mes_categorias

URL = '/c/a/mes/contador/'
NOVIEMBRE = date(2026, 11, 1), date(2026, 12, 1)


class Asientos(test_bancos.Base):
    mov = test_mes_categorias.MesCategoriasPrueba.mov

    def setUp(self):
        super().setUp()
        self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))
        self.cliente = m.Cliente.objects.get(codigo='a')

    def gasto(self, dia, importe, cuenta='ARS efectivo', tipo='gasto', categoria='Comida', **otros):
        return m.Gasto.objects.create(cliente=self.cliente, dia=dia, importe=importe, cuenta=cuenta, tipo=tipo, categoria=categoria, concepto='x', moneda='ARS', envio=uuid4(), **otros)

    def sumas(self, moneda='ARS'):
        libro = renglones(reunir(self.cliente, *NOVIEMBRE))
        self.assertEqual(sum(r['debe'] or 0 for r in libro), sum(r['haber'] or 0 for r in libro))
        return {c: (debe, haber) for c, debe, haber in sumas(libro).get(moneda, [])}

    def conectados(self):
        """Un banco y una billetera conectados, con un pase entre ellos."""
        ahora = datetime(2026, 11, 5, 12, tzinfo=ZONA)
        corrida = m.Corrida.objects.create(cliente=self.cliente, fuente='galicia_movimientos.csv', estado='ok', inicio=ahora, fin=ahora)
        g, mp = (m.Cuenta.objects.create(cliente=self.cliente, entidad=e, identificador=e, clase=c, moneda='ARS') for e, c in (('Galicia', 'banco'), ('Mercado Pago', 'billetera')))
        for n, (dia, monto, texto) in enumerate((('2026-11-05', 1000, 'CREDITO TRANSFERENCIA COELSA'), ('2026-11-06', -30, 'IMP. DEB. LEY 25413 GRAL.'), ('2026-11-06', -200, 'TRF INMED PROVEED VIVANCO'), ('2026-12-01', -5, 'IVA'))):
            m.Movimiento.objects.create(cliente=self.cliente, cuenta=g, fuente='galicia_movimientos.csv', fecha=dia, moneda='ARS', clave=str(n), descripcion=texto, monto=monto, tipo='impuesto', corrida=corrida, corrida_alta=corrida, corrida_cambio=corrida)
        for n, (entra, sale, que) in enumerate(((700, 0, 'payment'), (800, 0, 'payment'), (0, 90, 'payment'), (0, 1000, 'payout'), (0, 40, 'refund'), (0, 7, 'algo_nuevo'))):
            m.Liberacion.objects.create(cliente=self.cliente, cuenta=mp, fuente='mp_liberaciones.csv', fecha='2026-11-05', moneda='ARS', clave=str(n), id_externo=str(n), instante=ahora, descripcion=que, credito=entra, debito=sale, saldo=0,
                                        corrida_alta=corrida, corrida_cambio=corrida)

    def test_una_palabra_del_banco_no_es_un_apellido(self):
        for texto, cuenta in (('IMP. CRE. LEY 25413', 'Impuesto al cheque'), ('Imp. Deb. Ley 25413 Gral.', 'Impuesto al cheque'), ('ING. BRUTOS S/ CRED', 'Ingresos brutos'), ('Iva', 'IVA'), ('Percepcion Rg 2408', 'Percepciones'),
                              ('Comision mantenimiento', 'Gastos bancarios'), ('TRF INMED PROVEED VIVANCO', SIN_CLASIFICAR), ('Transferencia De Terceros OLIVA', SIN_CLASIFICAR), ('Importadora SA', SIN_CLASIFICAR)):
            self.assertEqual(del_banco(texto), cuenta, texto)

    def test_banco_y_mercado_pago(self):
        self.conectados()
        self.assertEqual(self.sumas(), {'Galicia': (1000, 230), 'Mercado Pago': (1500, 1137), PASES: (1000, 1000), 'Impuesto al cheque': (30, 0), SIN_CLASIFICAR: (207, 0), 'Cobros de Mercado Pago': (0, 1500),
                                        'Pagos con Mercado Pago': (90, 0), 'Devoluciones a compradores': (40, 0)})

    def test_la_misma_cuenta_por_dos_caminos_entra_una_vez(self):
        self.conectados()
        g = m.Cuenta.objects.get(cliente=self.cliente, entidad='Galicia')
        for dia in ('2026-11-05', '2026-11-06'):
            m.SaldoDiario.objects.create(cliente=self.cliente, cuenta=g, moneda='ARS', fuente='galicia_saldo.csv', fecha=dia, saldo=770)
            self.carga('Banco_saldos', fecha=dia, banco='GALICIA', cuenta='1', saldo='770')
        self.mov('2026-11-06', -200, 'Proveedores')
        self.mov('2026-11-02', -50, 'Proveedores')  # De antes de conectarla: solo está acá.
        r = self.sumas()
        self.assertEqual((r['Galicia'], r['Proveedores'], 'GALICIA 1' in r), ((1000, 280), (50, 0), False))
        self.mov('2026-11-20', -60, 'Proveedores')  # Un día del medio que la conexión no trajo.
        self.mov('2026-11-07', -200, 'Proveedores')  # El mismo del 6, anotado un día después.
        self.assertEqual(self.sumas()['Galicia'], (1000, 340))

    def test_lo_que_llega_clasificado(self):
        for dia, importe, categoria, concepto in (('2026-11-02', 500, 'Cobranza', 'x'), ('2026-11-03', -100, 'Impuestos', 'x'), ('2026-11-04', -40, 'IMPUESTOS', 'x'), ('2026-11-05', -60, 'Impuestos', 'x'), ('2026-11-05', -9, 'Otros', 'IMP. DEB. LEY 25413'),
                                                  ('2026-11-06', 50, 'Transferencia Interna', 'x'), ('2026-10-31', 1, 'Cobranza', 'x'), ('2026-12-01', 1, 'Cobranza', 'x')):
            self.mov(dia, importe, categoria, concepto=concepto)
        self.assertEqual(self.sumas(), {'GALICIA 1': (550, 209), 'Cobranza': (0, 500), 'Impuestos': (200, 0), 'Impuesto al cheque': (9, 0), PASES: (0, 50)})

    def test_lo_cargado_a_mano_no_se_cuenta_dos_veces(self):
        self.mov('2026-11-05', -300, 'Sueldos')
        self.gasto('2026-11-01', 1000, tipo='conteo')
        self.gasto('2026-11-05', 80)
        self.gasto('2026-11-05', 300, cuenta='ARS banco:GALICIA 1')  # Ya está en el banco.
        self.gasto('2026-11-06', 20, categoria='Otros')
        self.gasto('2026-11-07', 15, cuenta='otra')
        self.gasto('2026-11-08', 200, tipo='pase', hacia='ARS banco:GALICIA 1', categoria='')
        self.gasto('2026-11-08', 999, borrado_en=datetime(2026, 11, 9, tzinfo=ZONA))
        pago = dict(cliente=self.cliente, origen='Comprobante', tipo='pago', dia='2026-11-09', cuenta='ARS efectivo', figuraba=1, quedaba=1, quien='Uno', moneda='ARS')
        m.Marca.objects.create(**pago, clave='1', importe=50)
        m.Marca.objects.create(**pago, clave='2', importe=50, repetida=True)
        m.Marca.objects.create(**dict(pago, cuenta='ARS banco:GALICIA 1'), clave='3', importe=50)
        # Los conteos usan también cuándo se cargó cada cosa: acá, en el mismo orden que los días.
        for n, x in enumerate([*m.Gasto.objects.order_by('dia', 'pk'), *m.Marca.objects.all()]):
            type(x).objects.filter(pk=x.pk).update(creado=datetime.combine(date.fromisoformat(str(x.dia)), datetime.min.time(), ZONA).replace(hour=n + 1))
        c = self.gasto('2026-11-20', 640, tipo='conteo')
        m.Gasto.objects.filter(pk=c.pk).update(creado=datetime(2026, 11, 20, tzinfo=ZONA))
        self.assertEqual(self.sumas(), {'GALICIA 1': (0, 300), 'Sueldos': (300, 0), 'Caja en efectivo': (0, 360), 'Comida': (95, 0), SIN_CLASIFICAR: (20, 0), PASES: (200, 0), PROVEEDORES: (50, 0), 'Otras cuentas': (0, 15), DIFERENCIA: (10, 0)})

    def test_codigos_y_excel(self):
        self.mov('2026-11-05', -300, 'Sueldos', concepto='=1+1')
        self.mov('2026-12-05', -1, 'SUELDOS')
        r = self.client.get(URL)
        self.assertEqual(r.context['mes'], '2026-11')
        self.assertContains(r, 'Descargar Excel')
        for _ in range(2):
            self.assertEqual(self.client.post(URL + '?mes=2026-11', dict(cuenta=['Sueldos', 'GALICIA 1'], codigo=[' 5.1.01 ', ''])).status_code, 302)
        self.assertEqual(list(m.CuentaContable.objects.values_list('nombre', 'codigo')), [('Sueldos', '5.1.01')])
        self.assertContains(self.client.get(URL + '?mes=2026-12'), '5.1.01')  # Otro mes la trae en mayúsculas.
        libro = load_workbook(BytesIO(self.client.get(URL + '?mes=2026-11&excel=1').content))
        filas = list(libro['Asientos'].values)
        self.assertEqual(filas[1:], [(1, datetime(2026, 11, 5), '5.1.01', 'Sueldos', 300, None, 'ARS', '=1+1'), (1, datetime(2026, 11, 5), None, 'GALICIA 1', None, 300, 'ARS', '=1+1')])
        self.assertEqual(libro['Asientos']['H2'].data_type, 's')
        self.assertEqual(sum(f[2] for f in list(libro['Sumas'].values)[1:]), 300)
        self.assertEqual(self.client.post(URL, dict(cuenta=['Sueldos'], codigo=['9' * 41])).status_code, 400)
        self.client.post(URL, dict(cuenta=['Sueldos'], codigo=['']))
        self.assertNotContains(self.client.get(URL), '5.1.01')

    def test_una_cuenta_en_dos_monedas_pide_un_solo_codigo(self):
        for moneda in ('ARS', 'USD'):
            g = self.gasto('2026-11-05', 10, cuenta=f'{moneda} efectivo')
            m.Gasto.objects.filter(pk=g.pk).update(moneda=moneda)
        self.assertContains(self.client.get(URL), 'name="cuenta" value="Caja en efectivo"', count=1)

    def test_sin_datos_y_sin_permiso(self):
        self.assertContains(self.client.get(URL + '?mes=zzz'), 'No hay movimientos')
        self.assertNotIn('attachment', self.client.get(URL + '?excel=1').headers.get('Content-Disposition', ''))
        self.usuario.user_permissions.remove(Permission.objects.get(codename='administrar_todos_los_clientes'))
        self.assertEqual(self.client.post(URL, dict(cuenta=['a'], codigo=['1'])).status_code, 403)

    def test_clasificar_queda_recordado(self):
        url = '/c/a/mes/clasificar/'
        for dia, importe, categoria, concepto in (('2026-11-02', -100, 'Otros', 'TRF INMED PROVEED JUANA PEREZ 20111111112'), ('2026-11-03', -50, 'Otros', 'Credito Transf. J. Perez 20111111112'), ('2026-11-04', 30, 'Otros', 'DEVOLUCION 20111111112'),
                                                  ('2026-11-05', -7, 'Otros', 'TRANSFERENCIA DE TERCEROS'), ('2026-11-06', -8, 'Otros', 'Transferencia de terceros'), ('2026-11-07', -9, 'Otros', 'PAGO REMIS 123'), ('2026-12-07', -9, 'Otros', 'Pago remis 987654'), ('2026-12-08', -7, 'Otros', 'TRANSFERENCIA DE TERCEROS')):
            self.mov(dia, importe, categoria, concepto=concepto)
        r = self.client.get(url + '?mes=2026-11')
        faltan = r.context['faltan']
        self.assertEqual([(x['cantidad'], x['importe'], x['entra']) for x in faltan], [(2, '-$ 150,00', False), (1, '$ 30,00', True), (1, '-$ 9,00', False), (1, '-$ 8,00', False), (1, '-$ 7,00', False)])
        self.assertContains(self.client.get(URL + '?mes=2026-11'), 'Clasificar 6')
        mandar = lambda **que: self.client.post(url + '?mes=2026-11', {k: [f(x) for x in faltan] for k, f in dict(clave=lambda x: x['clave'], entra=lambda x: '1' if x['entra'] else '', decia=lambda x: '', **que).items()})
        self.assertEqual(mandar(cuenta=lambda x: 'a' * 81).status_code, 400)
        self.assertEqual(m.Clasificacion.objects.count(), 0)
        por_importe = {'-$ 150,00': 'proveedores', '-$ 9,00': ' Viajes ', '-$ 7,00': 'Comida'}
        for _ in range(2):
            self.assertRedirects(mandar(cuenta=lambda x: por_importe.get(x['importe'], '')), url + '?mes=2026-11')
        self.assertEqual(m.Clasificacion.objects.count(), 3)
        r = self.sumas()
        self.assertEqual((r['Proveedores'], r['Viajes'], r['Comida'], r[SIN_CLASIFICAR]), ((150, 0), (9, 0), (7, 0), (8, 30)))
        # En diciembre: el remis se recuerda aunque cambie el número; la transferencia sin nombre, no.
        quedan = self.client.get(url + '?mes=2026-12').context['faltan']
        self.assertEqual([x['importe'] for x in quedan], ['-$ 7,00'])
        # Otra persona tenía la pantalla abierta de antes: lo que no tocó no se borra, y si cambia lo mismo se le avisa.
        otra = lambda decia, cuenta: self.client.post(url, dict(clave=['PAGO REMIS'], entra=[''], decia=[decia], cuenta=[cuenta]))
        self.assertEqual(otra('', '').status_code, 302)
        self.assertContains(otra('', 'Sueldos'), 'Otra persona ya cambió', status_code=400)
        self.assertEqual(self.sumas()['Viajes'], (9, 0))
        self.client.post(url, dict(clave=['PAGO REMIS', 'INVENTADA'], entra=['', ''], decia=['Viajes', ''], cuenta=['', 'x']))
        self.assertEqual(sorted(m.Clasificacion.objects.values_list('clave', 'cuenta'))[-1], ('TRANSFERENCIA DE TERCEROS|2026-11-05|GALICIA 1|7.00', 'Comida'))
        self.assertNotIn('Viajes', self.sumas())

    def test_dos_monedas_no_se_mezclan(self):
        for moneda in ('ARS', 'USD'):
            m.Gasto.objects.filter(pk=self.gasto('2026-11-05', 500, cuenta=f'{moneda} efectivo', categoria='').pk).update(moneda=moneda, concepto='Transferencia')
        a, b = self.client.get('/c/a/mes/clasificar/').context['faltan']
        self.assertNotEqual(a['clave'], b['clave'])
        self.assertNotEqual(*(clave('PROVEEDOR NORTE', None, '', 5, x) for x in ('ARS', 'USD')))
        self.assertNotEqual(*(clave('X 20111111112', None, '', 5, x) for x in ('ARS', 'USD')))

    def test_un_pago_a_afip_se_recuerda_solo_ese(self):
        de = lambda texto, dia=5, importe=-100: clave(texto, date(2026, 11, dia), 'Banco', importe)
        for texto in ('Transf. Afip 123456 VEP 999', 'Pago De Servicios IMP.AFIP 123', 'Pago ARCA IVA'):
            self.assertEqual(de(texto), de(texto))
            self.assertNotEqual(de(texto), de(texto, 6))
            self.assertNotEqual(de(texto), de(texto, 5, -200))
        self.assertNotEqual(de('Pago ARCA VEP 1234'), de('Pago ARCA VEP 5678'))  # El mismo día y por lo mismo.
        self.assertEqual(de('Pago Barcala SRL'), de('Pago Barcala SRL', 6))
        self.assertEqual(de('ARCA SRL 20111111112'), de('ARCA SRL 20111111112', 6))  # Con CUIT se sabe quién es.

    def test_solo_gastos_cargados_y_ningun_banco(self):
        self.gasto('2026-11-05', 500)
        m.Carga.objects.all().delete()
        r = self.client.get('/c/a/mes/')
        self.assertEqual((r.status_code, r.context['mes']), (200, '2026-11'))
        self.assertContains(r, '500')

    def test_clasificar_sin_permiso(self):
        self.mov('2026-11-02', -100, 'Otros')
        self.usuario.user_permissions.remove(Permission.objects.get(codename='administrar_todos_los_clientes'))
        url = '/c/a/mes/clasificar/'
        self.assertNotContains(self.client.get(url), 'name="cuenta"')
        self.assertEqual(self.client.post(url, dict(clave=['X'], entra=[''], decia=[''], cuenta=['x'])).status_code, 403)

    def test_por_categoria_da_lo_mismo_que_la_caja(self):
        self.conectados()
        self.gasto('2026-11-08', 33)
        m.Gasto.objects.update(concepto='Almuerzo')
        r = self.client.get('/c/a/mes/?mes=2026-11')
        tabla, = r.context['por_categoria']['tablas']
        filas = {(t, f['nombre']): f['valores'][-1]['texto'] for t, fs in tabla['bloques'] for f in fs}
        self.assertEqual(filas, {('Ingresos', 'Cobros de Mercado Pago'): '$ 1.500,00', ('Egresos', 'A clasificar'): '-$ 207,00', ('Egresos', 'Pagos con Mercado Pago'): '-$ 90,00', ('Egresos', 'Devoluciones a compradores'): '-$ 40,00',
                                 ('Egresos', 'Comida'): '-$ 33,00', ('Egresos', 'Impuesto al cheque'): '-$ 30,00'})
        caja = next(i['valor_calculado'] for i in r.context['indicadores'] if i['tecnico'] == 'caja_consolidada_neto')
        self.assertEqual((tabla['neto'][-1]['texto'], caja), ('$ 1.100,00', '$ 1.133,00'))  # Los 33 de efectivo no están en ningún banco.
        self.assertContains(r, 'Clasificar 2')
        self.assertContains(r, 'Almuerzo')
