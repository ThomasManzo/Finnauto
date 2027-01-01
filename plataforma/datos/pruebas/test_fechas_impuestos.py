"""Los impuestos de todos los meses, los planes de pago y la situación en el Banco Central. Datos inventados; «hoy» es el martes 22 de diciembre de 2026."""
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch
import json
import os
from uuid import uuid4

from django.contrib.auth.models import Permission

from datos import bcra, models as m
from datos.caja_futura import reunir
from datos.cuentas import COBRAR
from datos.impuestos_fechas import familia, proximos
from datos.pruebas.test_cobranza import CUIT, Base
from datos.pruebas.test_inicio import HOY, ZONA

URL = '/c/a/impuestos/fechas/'


class FechasPrueba(Base):
    def post(self, estado=302, **datos):
        r = self.client.post(URL, datos)
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    def fecha(self, impuesto='Ganancias', dia='5', importe='900'):
        return self.post(accion='fecha', impuesto=impuesto, dia=dia, importe=importe)

    def en_la_caja(self):
        r = reunir(self.a, HOY)
        return [(e['quien'], e['fecha'], -e['importe']) for e in r['eventos'] if e['tipo'] in ('impuestos', 'deudas') and e['fecha'] <= r['hasta']]

    def test_familias(self):
        self.assertEqual(familia('ARCA - IVA 11/2026'), 'iva')
        self.assertEqual(familia('IIBB Convenio'), familia('Ingresos brutos'))
        self.assertIsNone(familia('Plan de pagos IVA, cuota 3'))

    def test_entra_en_la_caja_una_sola_vez(self):
        self.fecha()
        self.assertEqual(self.en_la_caja(), [('Ganancias', date(2027, 1, 5), 900)])
        x, = proximos(self.a, HOY, date(2027, 1, 21))
        self.post(accion='pagar', cual=x['clave'], importe='950')
        self.assertEqual(self.en_la_caja(), [('Ganancias', date(2027, 1, 5), 950)])
        self.post(400, accion='pagar', cual=x['clave'], importe='950')
        # Pagado no vuelve a aparecer.
        self.pagar(m.Comprobante.objects.get(), '950', queda='950')
        self.assertEqual(self.en_la_caja(), [])

    def test_ya_esta_y_sacar(self):
        self.fecha()
        self.post(accion='esta', cual='ganancias 2027-01')
        self.assertEqual(self.en_la_caja(), [])
        self.assertEqual([x['vence'] for x in proximos(self.a, HOY, date(2027, 2, 28))], [date(2027, 2, 5)])
        self.fecha(dia='6')
        self.assertEqual(m.FechaImpuesto.objects.count(), 1)
        self.post(accion='sacar', cual=m.FechaImpuesto.objects.get().pk)
        self.assertEqual(proximos(self.a, HOY, date(2027, 2, 28)), [])

    def test_lo_que_ya_esta_en_otra_lista_no_se_suma(self):
        self.fecha('IVA', '18')
        m.Carga.objects.create(cliente=self.a, solapa='Impuestos_a_pagar', clave='i', fecha='2027-01-20', datos=dict(impuesto='IVA', periodo='12/2026', vencimiento='2027-01-20', importe='100', estado='Pendiente'))
        self.assertEqual(proximos(self.a, HOY, date(2027, 1, 31)), [])
        self.fecha('Ganancias')
        m.Carga.objects.create(cliente=self.a, solapa='Gastos_fijos', clave='g', fecha='2026-01-01', datos=dict(concepto='Anticipo de ganancias', proveedor='', importe_mensual='100', moneda='ARS', desde='2026-01-01', categoria='Impuestos'))
        self.assertEqual(proximos(self.a, HOY, date(2027, 1, 31)), [])

    def test_lo_vencido_no_desaparece(self):
        self.fecha('Ganancias', '18')  # Era para el 18 de diciembre.
        m.FechaImpuesto.objects.update(creado=datetime(2026, 12, 1, tzinfo=ZONA))
        x = proximos(self.a, HOY, date(2026, 12, 31))[0]
        self.assertEqual(x['vence'], date(2026, 12, 18))
        r = reunir(self.a, HOY)
        e, = [e for e in r['eventos'] if e['quien'] == 'Ganancias' and e.get('impago')]
        self.assertEqual((e['fecha'], e['importe']), (HOY, -900))
        self.assertContains(self.client.get('/c/a/caja/'), 'Ganancias')

    def test_un_mes_en_cero_no_dice_nada_del_que_viene(self):
        self.fecha('Ingresos Brutos', '28', '')
        m.IngresosBrutosMes.objects.create(cliente=self.a, mes='2026-11-01', ventas=1000, provincias=[dict(provincia='Corrientes', reparto='100', alicuota='3')], cargado={'Corrientes': dict(antes='30')})
        self.assertEqual([(x['vence'], x['importe']) for x in proximos(self.a, HOY, date(2027, 1, 31))], [(date(2027, 1, 28), None)])

    def test_el_aviso_dice_que_es_aproximado(self):
        self.fecha('Ingresos Brutos', '23', '')
        m.IngresosBrutosMes.objects.create(cliente=self.a, mes='2026-10-01', ventas=1000, provincias=[dict(provincia='Corrientes', reparto='100', alicuota='3')], cargado={'Corrientes': dict(antes='0')})
        self.assertContains(self.client.get('/c/a/'), 'aproximado')

    def test_sin_importe_se_avisa_y_no_se_resta(self):
        self.fecha('Cargas sociales', '9', '')
        self.assertEqual(self.en_la_caja(), [])
        self.assertContains(self.client.get(URL), 'Falta el importe')
        for malo in (dict(dia='0'), dict(dia='32'), dict(impuesto=''), dict(impuesto='Plan de pagos'), dict(importe='x')):
            self.post(400, **dict(dict(accion='fecha', impuesto='IVA', dia='5', importe=''), **malo))

    def test_sale_de_ingresos_brutos(self):
        self.fecha('Ingresos Brutos', '28', '')
        m.IngresosBrutosMes.objects.create(cliente=self.a, mes='2026-11-01', ventas=1000, provincias=[dict(provincia='Corrientes', reparto='100', alicuota='3')], cargado={'Corrientes': dict(antes='0')})
        x, = proximos(self.a, HOY, date(2027, 1, 5))
        self.assertEqual((x['importe'], x['aproximado'], x['periodo']), (30, False, date(2026, 11, 1)))
        # El mes que viene todavía no se sabe: va lo último.
        self.assertEqual([(x['importe'], x['aproximado']) for x in proximos(self.a, HOY, date(2027, 1, 31))], [(30, False), (30, True)])

    def test_plan(self):
        envio = str(uuid4())
        m.Carga.objects.create(cliente=self.a, solapa='Impuestos_a_pagar', clave='p', fecha='2027-01-16', datos=dict(impuesto='Plan inventado', periodo='Cuota 3', vencimiento='2027-01-16', importe='100', estado='Pendiente'))
        datos = dict(accion='plan', plan='Plan inventado', importe='100', desde='3', cuotas='6', vence='2027-01-16', envio=envio)
        self.post(**datos)
        self.assertEqual([(c.concepto, c.vence) for c in m.Comprobante.objects.order_by('vence')], [(f'Cuota {n} de 6', date(2027, n - 2, 16)) for n in (4, 5, 6)])
        self.assertEqual(self.en_la_caja(), [('Plan inventado', date(2027, 1, 16), 100)])
        self.post(**datos)  # Todas ya están: no carga ninguna de nuevo.
        self.assertEqual(m.Comprobante.objects.count(), 3)
        self.post(**dict(datos, envio=str(uuid4())))
        self.assertEqual(m.Comprobante.objects.count(), 3)
        for malo in (dict(desde='7'), dict(cuotas='500'), dict(importe='0'), dict(vence=''), dict(envio='x'), dict(plan='')):
            self.post(400, **dict(datos, **malo))

    def test_plan_no_se_confunde_con_otra_cosa(self):
        for tipo, moneda in (('cobrar', 'ARS'), ('pagar', 'USD')):
            m.Comprobante.objects.create(cliente=self.a, tipo=tipo, quien='Otro', importe=10, moneda=moneda, fecha=HOY, vence=date(2026, 12, 31), creado_por=self.usuario)
        self.post(accion='plan', plan='Otro', importe='10', desde='1', cuotas='2', vence='2026-12-31', envio=str(uuid4()))
        self.assertEqual(m.Comprobante.objects.filter(concepto__startswith='Cuota').count(), 2)

    def test_fin_de_mes(self):
        self.post(accion='plan', plan='Otro', importe='10', desde='1', cuotas='3', vence='2026-12-31', envio=str(uuid4()))
        self.assertEqual([c.vence for c in m.Comprobante.objects.order_by('vence')], [date(2026, 12, 31), date(2027, 1, 31), date(2027, 2, 28)])


RESPUESTA = json.dumps(dict(status=200, results=dict(periodos=[dict(periodo='202609', entidades=[dict(entidad='Viejo', situacion=5, monto=1)]), dict(periodo='202610', entidades=[
    dict(entidad='Banco Inventado', situacion=1, monto=100.5), dict(entidad='Otro Banco', situacion=3, monto=20, situacionJuridica=True)])])))


class SituacionPrueba(Base):
    def setUp(self):
        super().setUp()
        f = self.tango(1, -10, '100', solapa=COBRAR)
        f.datos['cliente'] = 'Cliente Uno'
        f.save()
        from datos.cobranza import deudores
        self.url = f"/c/a/cobros/reclamar/{deudores(self.a, HOY)[0]['codigo']}/"

    def test_leer(self):
        x = bcra.leer(RESPUESTA)
        self.assertEqual((x['periodo'], x['situacion'], [d['banco'] for d in x['deudas']]), ('202610', 3, ['Otro Banco', 'Banco Inventado']))
        self.assertIsNone(bcra.leer('{"results": {"periodos": null}}')['situacion'])

    def test_apagada_no_sale_nada(self):
        with patch.object(bcra.urllib.request, 'build_opener') as afuera, patch.dict(os.environ):
            os.environ.pop('FINAUTO_BCRA', None)
            self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))
            self.assertNotContains(self.client.get(self.url), 'En los bancos')
            self.assertEqual(self.client.post(self.url, dict(accion='situacion')).status_code, 400)
            afuera.assert_not_called()

    def test_prendida_solo_el_equipo(self):
        self.client.post(self.url, dict(accion='contacto', cuit=CUIT))
        with patch.dict(os.environ, FINAUTO_BCRA='1'), patch('datos.bcra.consultar', return_value=bcra.leer(RESPUESTA)):
            m.Membresia.objects.filter(cliente=self.a).update(rol='dueno')
            es = self.client.get(self.url)
            if 'En los bancos' not in es.content.decode():
                self.assertEqual(self.client.post(self.url, dict(accion='situacion')).status_code, 403)
                self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))
            self.assertEqual(self.client.post(self.url, dict(accion='situacion')).status_code, 302)
            self.assertContains(self.client.get(self.url), 'Con problemas')
        self.client.post(self.url, dict(accion='contacto', cuit=''))
        self.assertIsNone(m.Contacto.objects.get().situacion)
