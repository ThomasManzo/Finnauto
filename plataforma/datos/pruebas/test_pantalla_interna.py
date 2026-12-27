"""Datos inventados: ejercitan las páginas sin abrir la instalación habitual."""
from getpass import GetPassWarning
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import load_workbook

from datos import models as m
from datos.tablas import CATALOGO, TABLAS, mostrar
from datos.resumen import indicadores_mes

ZONA = ZoneInfo('America/Argentina/Buenos_Aires')
FECHA = datetime(2026, 11, 12, 12, tzinfo=ZONA)


class PantallaInternaPrueba(TestCase):
    def setUp(self):
        self.a = m.Cliente.objects.create(codigo='a', nombre='Comercio de ejemplo A')
        self.b = m.Cliente.objects.create(codigo='b', nombre='Comercio de ejemplo B')
        self.usuario = get_user_model().objects.create_user(username='lectura')
        self.permiso = Permission.objects.get(codename='ver_todos_los_clientes')
        self.usuario.user_permissions.add(self.permiso)
        self.client.force_login(self.usuario)

    def venta(self, cliente=None, **datos):
        valores = dict(cliente=cliente or self.a, fuente='ejemplo', tienda='ejemplo',
            canal='mercadolibre', id_externo='venta-ejemplo', fecha=FECHA, estado='entregada',
            bruto=Decimal('1234.56'), total=Decimal('1234.56'), moneda='ARS')
        valores.update(datos)
        return m.Venta.objects.create(**valores)

    def carga(self, cliente=None, **datos):
        valores = dict(cliente=cliente or self.a, solapa='Productos', clave='producto',
                       datos={'sku': 'SKU-EJEMPLO', 'producto': 'Producto de ejemplo'})
        valores.update(datos)
        return m.Carga.objects.create(**valores)

    def cambio(self, fila, **datos):
        corrida = m.Corrida.objects.create(cliente=fila.cliente, fuente='Fuente inventada',
                                           inicio=FECHA, fin=FECHA, estado='ok')
        valores = dict(cliente=fila.cliente, corrida=corrida, tipo=fila._meta.model_name,
            registro=fila.pk, accion='cambio', antes={'datos': {'sku': 'SKU-EJEMPLO', 'producto': 'Antes'}},
            despues={'datos': {'sku': 'SKU-EJEMPLO', 'producto': 'Después'}})
        valores.update(datos)
        return m.Cambio.objects.create(**valores)

    def test_permisos_en_todas_las_direcciones(self):
        rutas = ['/c/a/', '/c/a/caja/', '/c/a/stock/', '/c/a/mes/', '/c/a/ventas/', '/c/a/buscar/', '/c/a/tablas/', '/c/a/tablas/ventas/',
                 '/c/a/tablas/ventas/excel/', '/c/a/historial/']
        de_su_rol = {'dueno': rutas[:5], 'operativo': ['/c/a/stock/']}
        for rol in ('anonimo', 'dueno', 'operativo', 'super', 'inactivo', 'lectura'):
            self.client.logout()
            if rol != 'anonimo':
                usuario = get_user_model().objects.create_user(username=rol+'-prueba',
                    is_superuser=rol == 'super', is_active=rol != 'inactivo')
                if rol in ('dueno', 'operativo'):
                    m.Membresia.objects.create(cliente=self.a, usuario=usuario, rol=rol)
                if rol in ('lectura', 'inactivo'):
                    usuario.user_permissions.add(self.permiso)
                self.client.force_login(usuario)
            for ruta in rutas:
                with self.subTest(rol=rol, ruta=ruta):
                    r = self.client.get(ruta)
                    self.assertEqual(r.status_code, 302 if rol in ('anonimo', 'inactivo') else 200 if rol == 'lectura' or ruta in de_su_rol.get(rol, ()) else 404)
                    self.assertIn('no-store', r.headers['Cache-Control'])
        for activo in (False, True):
            self.a.activo = activo
            self.a.save()
            for ruta in rutas:
                self.assertEqual(self.client.get(ruta.replace('/a/', '/inexistente/')).status_code, 404)
                self.assertEqual(self.client.get(ruta).status_code, 200 if activo else 404)
        self.assertEqual(self.client.post('/c/a/mes/').status_code, 405)

    def test_permiso_por_grupo_portada_y_menu(self):
        self.usuario.user_permissions.clear()
        self.assertRedirects(self.client.get('/'), '/estado/', fetch_redirect_response=False)
        self.assertNotContains(self.client.get('/estado/'), '>El mes<')
        grupo = Group.objects.create(name='Lectura de prueba')
        grupo.permissions.add(self.permiso)
        self.usuario.groups.add(grupo)
        self.assertRedirects(self.client.get('/'), '/c/a/', fetch_redirect_response=False)
        self.assertContains(self.client.get('/estado/'), ', cambiar cliente')
        m.Cliente.objects.update(activo=False)
        self.assertRedirects(self.client.get('/'), '/estado/', fetch_redirect_response=False)

    def test_mes_valores_faltantes_y_comando_compartido(self):
        self.venta(total=0, bruto=0)
        self.venta(self.b, id_externo='SOLO-OTRO', total=999999)
        r = self.client.get('/c/a/mes/')
        self.assertContains(r, '2026-11')
        self.assertContains(r, '$ 0,00')
        self.assertContains(r, 'Sin datos este mes')
        self.assertContains(r, 'Faltan datos de: Tiendanube, Mostrador')
        self.assertNotContains(r, '999.999')
        self.assertContains(r, 'Incluye las canceladas y devueltas de Mercado Libre')
        salida = StringIO()
        call_command('resumen', cliente='a', mes='2026-11', formato='json', stdout=salida)
        import json
        from django.core.serializers.json import DjangoJSONEncoder
        esperado = json.loads(json.dumps(indicadores_mes(self.a, '2026-11'), cls=DjangoJSONEncoder))
        self.assertEqual(json.loads(salida.getvalue())['indicadores'], esperado)
        for mes in ('0000-01', '9999-12', 'cualquiera', '2026-13', '2026-10'):
            r = self.client.get('/c/a/mes/', {'mes': mes})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.context['error'])
        self.assertContains(self.client.get('/c/b/mes/', {'mes': '2026-10'}), 'No hay datos')

    def test_mes_sin_ventas_elige_ultimo_dato_y_cliente_vacio(self):
        self.assertContains(self.client.get('/c/a/mes/'), 'Este cliente todavía no tiene datos')
        m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='oficial',
            fecha=date(2026, 10, 1), compra=10, venta=11, fuente='Inventada')
        r = self.client.get('/c/a/mes/')
        self.assertEqual(r.context['mes'], '2026-10')
        self.assertEqual(next(i for i in r.context['arriba'] if i['tecnico']=='venta_bruta')['valor'], 'Sin dato')

    def test_tablas_vacias_excel_y_catalogo(self):
        self.assertEqual(len(CATALOGO), 35)
        self.assertEqual(self.client.get('/c/a/tablas/').status_code, 200)
        for tabla in CATALOGO:
            with self.subTest(tabla=tabla.codigo):
                self.assertEqual(self.client.get(f'/c/a/tablas/{tabla.codigo}/').status_code, 200)
                r = self.client.get(f'/c/a/tablas/{tabla.codigo}/excel/')
                hoja = load_workbook(BytesIO(r.content)).active
                self.assertEqual(hoja.max_row, 1)
                self.assertEqual(hoja.cell(1, 1).value, tabla.columnas[0][1])

    def test_filtros_literal_fechas_y_excel(self):
        self.venta(id_externo="Árbol %_ ' prueba", fecha=datetime(2026, 11, 13, 2, 59, tzinfo=ZoneInfo('UTC')))
        self.venta(id_externo='excluida', fecha=datetime(2026, 11, 13, 3, 0, tzinfo=ZoneInfo('UTC')))
        self.venta(self.b, id_externo="Árbol %_ ' prueba")
        filtros = {'texto': "árbol %_ '", 'desde': '2026-11-12', 'hasta': '2026-11-12', 'opcion': 'mercadolibre'}
        r = self.client.get('/c/a/tablas/ventas/', filtros)
        self.assertEqual(r.context['pagina'].paginator.count, 1)
        self.assertNotContains(r, 'excluida')
        r = self.client.get('/c/a/tablas/ventas/excel/', filtros)
        hoja = load_workbook(BytesIO(r.content)).active
        self.assertEqual(hoja.max_row, 2)
        self.assertEqual(hoja['A2'].value, datetime(2026, 11, 12, 23, 59))
        self.assertEqual(hoja['G2'].data_type, 'n')
        self.assertEqual(hoja['G2'].value, 1234.56)
        self.assertEqual(hoja.freeze_panes, 'A2')
        self.assertTrue(hoja['A1'].font.bold)
        registro = m.RegistroAcceso.objects.filter(accion='descarga').latest('pk')
        self.assertEqual(registro.filas, 1)
        self.assertEqual(registro.detalle['filtros'], ['texto', 'desde', 'hasta', 'opcion'])
        self.assertNotIn('árbol', str(registro.detalle))
        for filtros in ({'desde': '2026-12-01', 'hasta': '2026-11-01'}, {'desde': 'mal'}, {'opcion': 'inventada'}):
            r = self.client.get('/c/a/tablas/ventas/', filtros)
            self.assertEqual(r.context['pagina'].paginator.count, 0)
            self.assertNotContains(r, 'Bajar Excel')
            r = self.client.get('/c/a/tablas/ventas/excel/', filtros)
            self.assertNotIn('Content-Disposition', r.headers)

    def test_textos_peligrosos_y_tipos_de_cargas(self):
        for n, texto in enumerate(('=1+1', '+x', '-x', '@x', '<b>texto</b>', 'con\x01control')):
            self.carga(clave=str(n), datos={'sku': str(n), 'producto': texto, 'activo': True})
        r = self.client.get('/c/a/tablas/productos/')
        self.assertContains(r, '&lt;b&gt;texto&lt;/b&gt;')
        hoja = load_workbook(BytesIO(self.client.get('/c/a/tablas/productos/excel/').content)).active
        self.assertEqual([hoja.cell(n, 2).data_type for n in range(2, 8)], ['s']*6)
        self.assertEqual(hoja['B7'].value, 'concontrol')
        self.assertEqual(hoja['E2'].value, 'Sí')
        self.carga(solapa='Historia_mensual', clave='mes', fecha=date(2026, 11, 1), datos={'mes':'2026-11', 'venta':'123.45'})
        hoja = load_workbook(BytesIO(self.client.get('/c/a/tablas/historia-mensual/excel/').content)).active
        self.assertEqual(hoja['A2'].value, datetime(2026, 11, 1))
        self.assertEqual(hoja['A2'].number_format, 'mm/yyyy')
        self.assertEqual(hoja['B2'].value, 123.45)
        self.assertIsNone(hoja['C2'].value)

    def test_limites_excel_sin_archivo_parcial(self):
        v = self.venta(id_externo='número grande', total=Decimal('1234567890123456.00'))
        r = self.client.get('/c/a/tablas/ventas/excel/')
        self.assertContains(r, 'Fila 2, columna Total')
        self.assertNotIn('Content-Disposition', r.headers)
        v.total = 1
        v.estado = 'x'*32768
        v.save()
        self.assertContains(self.client.get('/c/a/tablas/ventas/excel/'), '32.767')
        with patch('datos.excel.MAX_FILAS', 2):
            self.venta(id_externo='segunda')
            self.assertContains(self.client.get('/c/a/tablas/ventas/excel/'), 'más filas')

    def test_historial_carga_baja_vuelta_y_otro_cliente(self):
        fila = self.carga()
        self.cambio(fila)
        otra = self.carga(self.b)
        self.cambio(otra, despues={'datos': {'producto': 'SECRETO-OTRO'}})
        for accion in ('baja', 'reactivacion'):
            self.cambio(fila, accion=accion, antes={}, despues={})
        fila.baja_en = FECHA
        fila.save()
        r = self.client.get('/c/a/historial/', {'tabla': 'productos', 'registro': fila.pk})
        self.assertContains(r, '<span class="dato">Antes</span> → <strong class="dato">Después</strong>')
        self.assertNotContains(r, 'SKU: SKU-EJEMPLO →')
        self.assertContains(r, 'Se dio de baja')
        self.assertContains(r, 'Volvió')
        self.assertNotContains(r, 'SECRETO-OTRO')
        self.assertContains(self.client.get('/c/a/historial/', {'tabla':'productos', 'registro':otra.pk}), 'Todavía no hay cambios')
        self.assertContains(self.client.get('/c/a/historial/', {'tabla':'deudas', 'registro':fila.pk}), 'Todavía no hay cambios')
        self.assertContains(self.client.get('/c/a/historial/', {'registro':fila.pk}), 'elegí también su tabla')
        self.assertContains(self.client.get('/c/a/historial/', {'tabla':'productos', 'registro':'-1'}), 'no es válido')
        self.assertContains(self.client.get('/c/a/tablas/productos/'), 'No hay filas')

    def test_historial_productos_y_mostrador(self):
        venta = self.venta(canal='mostrador', id_externo='no-mostrar-comprobante')
        item = m.VentaItem.objects.create(cliente=self.a, venta=venta, posicion=1, sku='ABC', unidades=2, precio_unitario=10, moneda='ARS')
        self.cambio(venta, antes={'productos': []}, despues={'productos': [{'sku':'ABC', 'unidades':2, 'precio_unitario':'10'}]})
        r = self.client.get('/c/a/historial/', {'tabla':'productos-vendidos', 'registro':venta.pk})
        self.assertContains(r, 'SKU: ABC')
        self.assertNotContains(r, 'no-mostrar-comprobante')
        self.assertContains(self.client.get('/c/a/tablas/productos-vendidos/'), f'registro={venta.pk}')

    def test_consultas_no_crecen_con_las_filas_y_paginacion(self):
        for n in range(5):
            self.cambio(self.carga(clave=str(n)))
        def cantidad(ruta):
            with CaptureQueriesContext(connection) as capturadas:
                self.client.get(ruta)
            return len(capturadas)
        rutas = ['/c/a/tablas/productos/', '/c/a/historial/']
        antes = [cantidad(ruta) for ruta in rutas]
        for n in range(5, 55):
            self.cambio(self.carga(clave=str(n)))
        self.assertEqual(antes, [cantidad(ruta) for ruta in rutas])
        r = self.client.get(rutas[0], {'pagina':'9999'})
        self.assertEqual(len(r.context['filas']), 5)
        self.assertEqual(r.context['pagina'].paginator.count, 55)

    def test_usuario_finauto_confirmacion_y_contrasenas(self):
        def comando(nombre, claves, confirmacion='sí'):
            salida = StringIO()
            with patch('datos.management.commands.usuario_finauto.getpass', side_effect=claves), patch('builtins.input', return_value=confirmacion):
                call_command('usuario_finauto', usuario=nombre, stdout=salida)
            self.assertNotIn(claves[0], salida.getvalue())
            return salida.getvalue()
        for claves in (['diferente', 'otra'], ['123', '123']):
            with self.assertRaises(CommandError):
                comando('nuevo', claves)
        clave = 'Ejemplo-para-pruebas-834!'
        comando('nuevo', [clave, clave])
        u = get_user_model().objects.get(username='nuevo')
        self.assertTrue(u.check_password(clave))
        self.assertEqual(list(u.user_permissions.values_list('codename', flat=True)), ['ver_todos_los_clientes'])
        self.assertFalse(u.groups.exists())
        self.assertFalse(u.is_superuser)
        comando('nuevo', ['otra', 'otra'], 'no')
        u.refresh_from_db()
        self.assertTrue(u.check_password(clave))

    def test_todas_las_tablas_con_datos_y_excel_tipado(self):
        from datos.cargas import TODOS, campos
        corrida = m.Corrida.objects.create(cliente=self.a, fuente='Inventada', inicio=FECHA, fin=FECHA, estado='ok')
        cuenta = m.Cuenta.objects.create(cliente=self.a, identificador='cuenta-ejemplo', entidad='Galicia', clase='banco', moneda='ARS')
        comunes = dict(cliente=self.a, cuenta=cuenta, fecha=FECHA.date(), moneda='ARS', fuente='Inventada')
        m.Movimiento.objects.create(**comunes, clave='mov', descripcion='Descripción', monto=12, tipo='otro', corrida=corrida)
        m.Liberacion.objects.create(**comunes, clave='lib', id_externo='lib', instante=FECHA, descripcion='Cobro', credito=12, debito=0, saldo=12)
        m.SaldoDiario.objects.create(**comunes, saldo=12)
        venta = self.venta()
        m.VentaItem.objects.create(cliente=self.a, venta=venta, posicion=1, sku='ABC', titulo='Ejemplo', unidades=1, precio_unitario=12, moneda='ARS')
        m.PublicidadDiaria.objects.create(cliente=self.a, fuente='Inventada', tienda='ejemplo', fecha=FECHA.date(), publicacion='ejemplo', moneda='ARS', costo=10, clics=2, ventas_atribuidas=20)
        m.PublicidadMensual.objects.create(cliente=self.a, clave='pub', periodo=date(2026,11,1), plataforma='Ejemplo', importe=10)
        m.FlexMensual.objects.create(cliente=self.a, clave='flex', periodo=date(2026,11,1), proveedor='Ejemplo', importe=10)
        m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='oficial', fecha=FECHA.date(), compra=10, venta=11, fuente='Inventada')
        for solapa, esquema in TODOS.items():
            datos = {c: {'n':'12.34', 'f':'2026-11-12', 'p':'2026-11', 'b':True}.get(t, 'Texto de prueba') for c,t,_ in campos(solapa)}
            self.carga(solapa=solapa, clave=solapa, datos=datos, fecha=FECHA.date() if esquema[3] else None)
        for t in CATALOGO:
            with self.subTest(tabla=t.codigo):
                r = self.client.get(f'/c/a/tablas/{t.codigo}/')
                self.assertEqual(r.context['pagina'].paginator.count, 1)
                hoja = load_workbook(BytesIO(self.client.get(f'/c/a/tablas/{t.codigo}/excel/').content)).active
                self.assertEqual(hoja.max_row, 2)
                for posicion, (_, _, tipo) in enumerate(t.columnas, 1):
                    celda = hoja.cell(2, posicion)
                    if celda.value is not None:
                        self.assertEqual(celda.data_type, 'n' if tipo == 'n' else 'd' if tipo in ('f','h','p') else 's')
                self.assertEqual(self.client.get(f'/c/b/tablas/{t.codigo}/').context['pagina'].paginator.count, 0)

    def test_mes_dos_monedas_cuentas_estimados_y_controles(self):
        self.venta(canal='tiendanube', estado='pagada', total=100, bruto=100)
        self.venta(id_externo='usd', moneda='USD', total=20, bruto=20)
        sin_parametro = self.client.get('/c/a/mes/').context
        neto = next(i for i in sin_parametro['arriba'] if i['tecnico']=='neto_cobrado_total' and i['contexto']=='ARS')
        self.assertIn('sin neto: 1', ' '.join(neto['avisos']))
        m.ParametroCliente.objects.create(cliente=self.a, nombre='comision_tiendanube', valor='0.1')
        for n in range(2):
            cuenta = m.Cuenta.objects.create(cliente=self.a, identificador=f'banco-{n}', entidad='Galicia', clase='banco', moneda='ARS')
            m.SaldoDiario.objects.create(cliente=self.a, cuenta=cuenta, fuente='galicia_saldo.csv', fecha=FECHA.date(), moneda='ARS', saldo=10+n)
        r = self.client.get('/c/a/mes/')
        self.assertContains(r, 'Órdenes estimadas: 1; sin neto: 0')
        self.assertContains(r, 'US$ 20,00')
        self.assertContains(r, '$ 90,00')
        saldos = [i for i in r.context['arriba'] if i['tecnico']=='galicia_saldo_csv']
        self.assertEqual(len(saldos), 2)
        self.assertNotEqual(saldos[0]['contexto'], saldos[1]['contexto'])
        self.assertTrue(all('12/11/2026' in ' '.join(i['avisos']) for i in saldos))
        with patch('django.utils.timezone.now', return_value=FECHA):
            self.assertContains(self.client.get('/c/a/mes/'), 'Mes en curso')

    def test_fechas_nulas_no_pasan_filtro_y_rechazo_auditado(self):
        self.carga(solapa='Deudas', datos={'concepto':'Sin fecha'})
        self.assertEqual(self.client.get('/c/a/tablas/deudas/', {'desde':'2026-11-01'}).context['pagina'].paginator.count, 0)
        self.assertEqual(self.client.get('/c/a/tablas/no-existe/').status_code, 404)
        # La auditoría independiente no queda visible en la transacción de TestCase;
        # comprobamos el pedido explícito sin simular la autorización.
        with patch('datos.acceso.registrar') as registrar:
            self.usuario.user_permissions.clear()
            self.assertEqual(self.client.get('/c/a/mes/').status_code, 404)
            self.assertEqual(registrar.call_args.args[0], 'consulta_rechazada')
            self.assertTrue(registrar.call_args.kwargs['independiente'])

    def test_numeros_no_se_redondean_y_vacios_no_son_cero(self):
        for dato, moneda, esperado in (('0.035', '', '0,035'), ('45', '', '45'), ('1450.0000', '', '1.450,00'),
                                       ('1234567.8', 'ARS', '$ 1.234.567,80'), ('-1500', 'USD', '-US$ 1.500,00'), (3, '', '3')):
            self.assertEqual(mostrar(dato if isinstance(dato, int) else Decimal(dato), 'n', moneda), esperado)
        self.carga(solapa='Impuestos_parametros', datos={'parametro': 'Ejemplo', 'tasa': '0.035', 'nota': None})
        r = self.client.get('/c/a/tablas/impuestos-parametros/')
        self.assertContains(r, '<td class="num">0,035</td>')
        self.assertContains(r, '<td>—</td>')

    def test_filtro_con_caracter_nulo_avisa(self):
        for direccion in ('/c/a/tablas/ventas/', '/c/a/tablas/ventas/excel/'):
            for filtro in ('texto', 'opcion'):
                self.assertContains(self.client.get(direccion, {filtro: 'a\x00b'}), 'no se puede buscar')

    def test_flechas_saltan_meses_vacios(self):
        self.venta(id_externo='vieja', fecha=datetime(2026, 8, 5, 12, tzinfo=ZONA))
        self.venta(id_externo='nueva')
        r = self.client.get('/c/a/mes/')
        self.assertContains(r, 'Noviembre 2026')
        self.assertEqual((r.context['anterior'], r.context['siguiente']), ('2026-08', ''))

    def test_historial_muestra_fechas_y_numeros_en_criollo(self):
        fila = self.carga(solapa='Deudas', datos={'concepto': 'Ejemplo', 'importe': '1500.5', 'vencimiento': '2026-12-01'})
        self.cambio(fila,
            antes={'datos': {'concepto': 'Ejemplo', 'importe': '1000', 'vencimiento': None}}, despues={'datos': fila.datos})
        r = self.client.get('/c/a/historial/')
        self.assertContains(r, '<span class="dato">1.000</span> → <strong class="dato">1.500,50</strong>')
        self.assertContains(r, '<span class="dato">Sin dato</span> → <strong class="dato">01/12/2026</strong>')

    def test_publicidad_sin_dato_dice_por_que(self):
        m.PublicidadDiaria.objects.create(cliente=self.a, fuente='ml_publicidad.csv', tienda='ejemplo', fecha=FECHA.date(),
            publicacion='P1', moneda='ARS', costo=Decimal('150.5'), clics=1, ventas_atribuidas=0)
        r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
        fila = next(i for i in r.context['arriba'] if i['tecnico'] == 'publicidad_mes')
        self.assertEqual(fila['valor'], 'Sin dato')
        self.assertIn('29 días', ' '.join(fila['avisos']))
        self.assertIn('lo bajado suma $ 150,50', ' '.join(fila['avisos']))

    def test_meses_solo_de_lo_que_muestra_la_pantalla(self):
        self.venta()
        self.carga(solapa='Deudas', clave='d', datos={'concepto': 'Futura'}, fecha=date(2027, 3, 1))
        self.assertEqual([x for x, _ in self.client.get('/c/a/mes/').context['meses']], ['2026-11'])

    def test_todos_los_numeros_tienen_nombre_en_criollo(self):
        self.venta()
        r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
        self.assertEqual([i['tecnico'] for i in r.context['indicadores'] if i['titulo'] == i['tecnico']], [])

    def test_detalle_no_muestra_como_cero_lo_que_falta(self):
        self.venta(canal='tiendanube', estado='pagada', neto_cobrado=None)
        r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
        filas = {i['tecnico']: i for i in r.context['indicadores']}
        for nombre in ('ml_cargos', 'ml_otros_cargos', 'ml_cantidad_todos_los_estados', 'ml_neto_tablero'):
            self.assertEqual(filas[nombre]['valor'], 'Sin datos este mes', nombre)
        # Hay una venta, pero sin neto: el total tampoco puede decir cero.
        self.assertEqual(filas['neto_cobrado_total']['valor'], 'Sin dato')
        self.assertNotEqual(filas['venta_bruta']['valor'], 'Sin dato')
        self.assertContains(r, 'El cálculo da')

    def test_mostrador_no_muestra_su_clave_interna(self):
        self.venta(canal='mostrador', id_externo='clave-interna-inventada')
        self.assertNotContains(self.client.get('/c/a/tablas/ventas/'), 'clave-interna-inventada')
        hoja = load_workbook(BytesIO(self.client.get('/c/a/tablas/ventas/excel/').content)).active
        self.assertNotIn('clave-interna-inventada', [c.value for c in hoja[2]])

    def test_mes_en_blanco_abre_el_ultimo(self):
        self.venta()
        self.assertEqual(self.client.get('/c/a/mes/?mes=').context['mes'], '2026-11')

    def bajada_tn(self, **datos):
        ahora = timezone.now()
        valores = dict(cliente=self.a, fuente='tiendanube', es_control=True, inicio=ahora, fin=ahora, estado='ok')
        valores.update(datos)
        return m.Corrida.objects.create(**valores)

    def test_sin_ventas_no_es_lo_mismo_que_faltan_datos(self):
        # Vendió en octubre y la bajada está al día: noviembre sin ventas es un dato, no un faltante.
        self.venta()
        self.venta(canal='tiendanube', id_externo='anterior', fecha=datetime(2026, 10, 5, 12, tzinfo=ZONA))
        bajada = self.bajada_tn()
        # La bajada en verde no alcanza: lo bajado tiene que estar importado, bien y después de ese mes.
        importada = None
        for cambios in (None, dict(estado='fallo'), dict(fin=datetime(2026, 11, 20, tzinfo=ZONA)), dict(rechazadas=1)):
            with self.subTest(importada=cambios):
                if cambios:
                    importada = importada or self.bajada_tn(fuente='tn_ordenes.csv', es_control=False)
                    m.Corrida.objects.filter(pk=importada.pk).update(**{'fin': timezone.now(), 'estado': 'ok', 'rechazadas': 0, **cambios})
                r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
                self.assertIn('Faltan datos de: Tiendanube, Mostrador.', r.context['arriba'][0]['avisos'])
        m.Corrida.objects.filter(pk=importada.pk).update(fin=timezone.now(), estado='ok', rechazadas=0)
        r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
        avisos = {i['tecnico']: i['avisos'] for i in r.context['arriba']}['venta_bruta']
        self.assertIn('Sin ventas este mes: Tiendanube.', avisos)
        self.assertIn('Faltan datos de: Mostrador.', avisos)
        self.assertEqual(dict(r.context['fuentes'])['Tiendanube'], 'Sin ventas este mes')
        self.assertEqual(dict(r.context['fuentes'])['Mostrador'], 'Sin datos este mes')
        self.assertEqual(r.context['ventas'][1]['cantidad'], 'Sin ventas este mes')
        # Antes de su primera venta no sabemos nada.
        r = self.client.get('/c/a/mes/', {'mes': '2026-10'})
        self.assertIn('Faltan datos de: Mercado Libre, Mostrador.', r.context['arriba'][0]['avisos'])
        # Con la bajada vieja, caída o pausada vuelve a decir que faltan datos.
        for cambios in (dict(fin=timezone.now() - timedelta(hours=30)), dict(estado='fallo'), dict(detalle_control={'pausada': True})):
            with self.subTest(cambios=cambios):
                m.Corrida.objects.filter(pk=bajada.pk).update(**{'fin': timezone.now(), 'estado': 'ok', 'detalle_control': {}, **cambios})
                r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
                self.assertIn('Faltan datos de: Tiendanube, Mostrador.', r.context['arriba'][0]['avisos'])

    def test_sin_ventas_exige_historia_y_no_mira_a_otro_cliente(self):
        self.venta()
        self.bajada_tn()
        self.bajada_tn(fuente='tn_ordenes.csv', es_control=False)
        self.venta(self.b, canal='tiendanube', id_externo='de-otro', fecha=datetime(2026, 10, 5, 12, tzinfo=ZONA))
        r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
        self.assertIn('Faltan datos de: Tiendanube, Mostrador.', r.context['arriba'][0]['avisos'])

    def test_pases_sin_datos_no_son_cero(self):
        m.Cuenta.objects.create(cliente=self.a, identificador='galicia-ejemplo', entidad='Galicia', clase='banco', moneda='ARS')
        self.venta()
        fila = next(i for i in self.client.get('/c/a/mes/', {'mes': '2026-11'}).context['indicadores'] if i['tecnico'] == 'pases_neto_mes')
        self.assertEqual((fila['valor'], fila['numero'], fila['valor_calculado']), ('Sin dato', None, '$ 0,00'))

    def test_historial_de_mostrador_tapa_el_total_y_no_pierde_la_fila(self):
        venta = self.venta(canal='mostrador', total=777)
        self.cambio(venta, antes={'total': '1'}, despues={'total': '777'})
        r = self.client.get('/c/a/historial/', {'tabla': 'ventas', 'registro': venta.pk})
        self.assertContains(r, '<span class="plata">$ 777,00</span><small>')
        self.assertContains(r, f'<input type="hidden" name="registro" value="{venta.pk}">')

    def test_dolar_cada_tipo_con_su_fecha_y_mes_imposible(self):
        for tipo, dia in (('oficial', 3), ('blue', 20)):
            m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo=tipo, fecha=date(2026, 11, dia), compra=1, venta=2, fuente='x')
        fuentes = dict(self.client.get('/c/a/mes/', {'mes': '2026-11'}).context['fuentes'])
        self.assertEqual((fuentes['Dólar oficial'], fuentes['Dólar MEP'], fuentes['Dólar blue']), ('03/11/2026', 'Sin datos este mes', '20/11/2026'))
        self.assertLess(self.client.get('/c/a/mes/', {'mes': '0001-01'}).status_code, 500)

    def test_usuario_finauto_no_lee_la_clave_a_la_vista(self):
        with patch('datos.management.commands.usuario_finauto.getpass', side_effect=GetPassWarning('a la vista')), self.assertRaisesMessage(CommandError, 'no puede ocultar'):
            call_command('usuario_finauto', usuario='visible')
        self.assertFalse(get_user_model().objects.filter(username='visible').exists())

    def test_falta_un_dia_en_singular(self):
        for dia in range(1, 30):
            m.PublicidadDiaria.objects.create(cliente=self.a, fuente='ml_publicidad.csv', tienda='ejemplo', fecha=date(2026, 11, dia),
                publicacion='P1', moneda='ARS', costo=1, clics=1, ventas_atribuidas=0)
        r = self.client.get('/c/a/mes/', {'mes': '2026-11'})
        self.assertContains(r, 'Falta 1 día de la bajada diaria')
        self.assertNotContains(r, 'Faltan 1 ')

    def test_historial_dice_de_que_cuenta_y_de_que_dia(self):
        for n, (entidad, slug) in enumerate([('Banco Ejemplo', 'ejemplo-principal'), ('Mercado Pago', 'mercadopago')]):
            cuenta = m.Cuenta.objects.create(cliente=self.a, identificador=slug, clase='banco', entidad=entidad, moneda='ARS')
            fila = m.SaldoDiario.objects.create(cliente=self.a, cuenta=cuenta, fuente='ejemplo', fecha=date(2026, 11, 17 + n), moneda='ARS', saldo=2)
            self.cambio(fila, antes={'saldo': '1'}, despues={'saldo': '2'})
        dolar = m.Cotizacion.objects.create(cliente=self.a, origen='ejemplo', tipo='blue', fecha=date(2026, 11, 3), compra=1, venta=2, fuente='x')
        self.cambio(dolar, antes={'venta': '1'}, despues={'venta': '2'})
        deuda = self.carga(solapa='Deudas', clave='d', datos={'concepto': 'Alquiler'}, fecha=date(2026, 11, 9))
        self.cambio(deuda)
        r = self.client.get('/c/a/historial/')
        self.assertContains(r, 'Banco Ejemplo (ejemplo-principal) · 17/11/2026<small>Saldos por día<')
        self.assertContains(r, 'Mercado Pago · 18/11/2026<small>Saldos por día<')
        self.assertContains(r, 'Dólar Blue · 03/11/2026<small>Cotizaciones del dólar<')
        self.assertContains(r, 'Alquiler · 09/11/2026<small>Deudas<')

    def test_historial_de_saldos_no_consulta_cuenta_por_cuenta(self):
        cuenta = m.Cuenta.objects.create(cliente=self.a, identificador='ejemplo', clase='banco', entidad='Ejemplo', moneda='ARS')
        cantidades = []
        for dia in (1, 2, 3):
            fila = m.SaldoDiario.objects.create(cliente=self.a, cuenta=cuenta, fuente='ejemplo', fecha=date(2026, 11, dia), moneda='ARS', saldo=2)
            self.cambio(fila, antes={'saldo': '1'}, despues={'saldo': '2'})
            with CaptureQueriesContext(connection) as capturadas:
                self.client.get('/c/a/historial/')
            cantidades.append(len(capturadas))
        self.assertEqual(len(set(cantidades)), 1)
