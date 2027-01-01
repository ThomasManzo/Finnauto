"""«A quién reclamar» y «Para aprobar». Datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase

from datos import cobranza, models as m
from datos.cuentas import COBRAR
from datos.pruebas import test_gestion
from datos.pruebas.test_inicio import HOY, ZONA
from datos.propuestas import armar, huella, por_decidir


class Base(TestCase):
    cuenta, saldo, venta, carga, deuda, setUp, tango, corrida, ruta, hacer, pagar, deshacer, lista = (
        vars(test_gestion.GestionPrueba)[n] for n in ('cuenta', 'saldo', 'venta', 'carga', 'deuda', 'setUp', 'tango', 'corrida', 'ruta', 'hacer', 'pagar', 'deshacer', 'lista'))


CUIT = '20-00000000-1'


class CobranzaPrueba(Base):
    def factura(self, n=1, dias=-10, pendiente='100', cliente='Cliente Uno S.A.', **otros):
        f = self.tango(n, dias, pendiente, solapa=COBRAR, **otros)
        f.datos['cliente'] = cliente
        f.save()
        return f

    def pagada(self, n, cliente='Cliente Uno S.A.', tarde=20):
        f = self.factura(n, -60, cliente=cliente)
        vence = HOY - timedelta(days=60)
        m.Carga.todos.filter(pk=f.pk).update(baja_en=datetime(vence.year, vence.month, vence.day, 12, tzinfo=ZONA) + timedelta(days=tarde))

    def deudores(self):
        return cobranza.deudores(self.a, HOY)

    def ficha(self, d=None):
        return f"/c/a/cobros/reclamar/{(d or self.deudores()[0])['codigo']}/"

    def post(self, estado=302, d=None, **datos):
        r = self.client.post(self.ficha(d), datos)
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    def secciones(self):
        return [(s['nombre'], [d['quien'] for d in s['filas']]) for s in self.client.get('/c/a/cobros/reclamar/').context['secciones']]

    def termina(self, *casos):
        r = self.client.get('/c/a/caja/', dict(si=casos))
        return {d['fecha']: d['termina'] for d in r.context['detalle']}, [c['codigo'] for c in r.context['casos']]

    def test_dolares_aparte(self):
        for n, dias, importe in ((1, -10, 1000), (2, 20, 300)):
            m.Comprobante.objects.create(cliente=self.a, tipo='cobrar', quien='Exterior', importe=importe, moneda='USD', fecha=HOY - timedelta(days=30), vence=HOY + timedelta(days=dias), creado_por=self.usuario)
        r = self.client.get('/c/a/cobros/reclamar/')
        self.assertEqual([[i['corto'].replace('\xa0', ' ') for i in sumas] for _, sumas, _, _ in r.context['numeros'][:2]], [['US$ 1.000']] * 2)
        self.assertContains(self.client.get(self.ficha()), '300,00')
        self.factura(1, -10, '50', 'Uno')
        self.assertEqual(len(self.client.get('/c/a/cobros/reclamar/').context['numeros'][0][1]), 2)

    def test_orden_y_estados(self):
        self.factura(1, -10, '300', 'Uno')
        self.factura(2, -5, '100', 'Dos')
        self.factura(3, 5, '900', 'Al día')
        self.factura(4, -40, '50', 'Uno')
        self.assertEqual([(d['quien'], d['debe'], d['dias'], len(d['vencidas'])) for d in self.deudores()], [('Uno', 350, 40, 2), ('Dos', 100, 5, 1)])
        self.assertEqual(self.secciones(), [('Para reclamar', ['Uno', 'Dos'])])
        self.post(accion='anotar', nota='llama el lunes')
        self.assertEqual(self.secciones(), [('Para reclamar', ['Dos']), ('Reclamados esta semana', ['Uno'])])
        self.post(accion='anotar', promesa=str(HOY + timedelta(days=3)))
        self.assertEqual(self.secciones(), [('Para reclamar', ['Dos']), ('Prometieron pagar', ['Uno'])])
        m.Reclamo.objects.filter(promesa__isnull=False).update(promesa=HOY - timedelta(days=1))
        self.assertEqual(self.secciones(), [('No cumplieron', ['Uno']), ('Para reclamar', ['Dos'])])
        self.post(accion='borrar', reclamo=m.Reclamo.objects.latest('pk').pk)
        self.assertEqual(self.secciones(), [('Para reclamar', ['Dos']), ('Reclamados esta semana', ['Uno'])])

    def test_mensaje_y_contacto(self):
        self.factura(1, -10, '1234.5')
        r = self.client.get(self.ficha())
        self.assertIn('1 factura vencida por $ 1.234,50'.replace(' ', ''), r.context['mensaje'].replace('\xa0', '').replace(' ', ''))
        self.assertEqual(r.context['whatsapp'], '')
        self.post(accion='contacto', telefono='3794 123456', mail='a@ejemplo.com', cuit=CUIT, paga='seguro')
        c = m.Contacto.objects.get()
        self.assertEqual((c.telefono, c.cuit, c.paga), ('5493794123456', '20000000001', 'seguro'))
        self.assertTrue(self.client.get(self.ficha()).context['whatsapp'].startswith('https://wa.me/5493794123456?text=Hola'))
        for malo in (dict(telefono='123'), dict(mail='nada'), dict(cuit='20-00000000-2'), dict(paga='nunca')):
            self.post(400, accion='contacto', **malo)
        self.post(400, accion='anotar', promesa=str(HOY - timedelta(days=1)))
        self.assertEqual(self.client.get('/c/a/cobros/reclamar/nada/').status_code, 404)

    def test_cuanto_tarda_cada_uno(self):
        for n, tarde in enumerate((10, 20, 60)):
            self.pagada(n, tarde=tarde)
        self.pagada(9, 'Otro')
        self.assertEqual(cobranza.demoras(self.a), {cobranza.nombre_simple('Cliente Uno S.A.'): 20})

    def test_la_caja_segura_y_la_probable(self):
        for n in range(3):
            self.pagada(n, tarde=4)
        self.factura(10, 5, '100')
        self.factura(11, 6, '30', 'Dudoso SA')
        self.factura(12, -9, '40', 'Promete SA')
        self.factura(13, 7, '5', 'Seguro SA')
        dia = lambda n: HOY + timedelta(days=n)
        for quien, paga in (('Dudoso SA', 'dudoso'), ('Seguro SA', 'seguro')):
            m.Contacto.objects.create(cliente=self.a, clave=cobranza.nombre_simple(quien), nombre=quien, paga=paga)
        m.Reclamo.objects.create(cliente=self.a, clave=cobranza.nombre_simple('Promete SA'), dia=HOY, promesa=dia(2))
        normal, casos = self.termina()
        self.assertEqual(list(normal), [dia(5), dia(6), dia(7)])
        self.assertIn('seguro', casos)
        self.assertEqual(list(self.termina('seguro')[0]), [dia(7)])
        self.assertEqual(list(self.termina('probable')[0]), [dia(2), dia(7), dia(9)])

    def test_otro_cliente_y_sin_permiso(self):
        self.factura(1)
        url = self.ficha()
        solo_mira = get_user_model().objects.create_user(username='operativo')
        m.Membresia.objects.create(cliente=self.a, usuario=solo_mira, rol='operativo')
        self.client.force_login(solo_mira)
        self.assertIn(self.client.post(url, dict(accion='anotar')).status_code, (403, 404))
        self.assertFalse(m.Reclamo.objects.exists())


class AprobarPrueba(Base):
    URL = '/c/a/pagos/aprobar/'

    def entrar(self, rol):
        persona = get_user_model().objects.create_user(username=rol)
        m.Membresia.objects.create(cliente=self.a, usuario=persona, rol=rol)
        self.client.force_login(persona)

    def post(self, estado=302, **datos):
        r = self.client.post(self.URL, datos)
        self.assertEqual(r.status_code, estado, r.context and r.context.get('error'))
        return r

    def proponer(self, *filas, estado=302):
        return self.post(estado, accion='proponer', dia=str(HOY), pago=[f'{f.solapa} {f.clave}' for f in filas])

    def visto(self, pk):
        return next(huella(f) for f in armar(self.a, HOY)[0] if f['propuesta'].pk == pk)

    def estados(self):
        return [(f['quien'], f['estado'], f['importe']) for f in armar(self.a, HOY)[0]]

    def test_administracion_propone_y_el_dueno_decide(self):
        uno, dos, tres = self.tango(1, 2, proveedor='Uno'), self.tango(2, 3, '200', proveedor='Dos'), self.tango(3, 4, '300', proveedor='Tres')
        self.entrar('admin')
        self.proponer(uno, dos, tres)
        p = {x.quien: x.pk for x in m.Propuesta.objects.all()}
        self.assertEqual(self.client.post(self.URL, dict(accion='aprobar', propuesta=p['Uno'], queda=self.visto(p['Uno']))).status_code, 403)
        self.assertNotContains(self.client.get(self.URL), 'Aprobar todo')
        self.entrar('dueno')
        r = self.client.get(self.URL)
        self.assertContains(r, 'Aprobar todo')
        self.assertEqual([r.context['caja'][k]['exacto'].replace('\xa0', ' ') for k in ('hoy', 'todo', 'queda')], ['$ 1.000,00', '$ 600,00', '$ 400,00'])
        self.post(accion='aprobar', propuesta=p['Uno'], queda=self.visto(p['Uno']))
        self.post(accion='rechazar', propuesta=p['Dos'], queda=self.visto(p['Dos']))
        self.post(accion='postergar', propuesta=p['Tres'], dia=str(HOY + timedelta(days=20)))
        self.assertEqual(self.estados(), [('Uno', 'aprobado', 100), ('Dos', 'rechazado', 200)])
        self.assertIn(('Tres', 300, '2027-01-11'), self.lista())
        # Aprobar no mueve nada: se sigue restando igual.
        self.assertEqual(m.Marca.objects.filter(tipo='pago').count(), 0)

    def test_si_cambia_el_importe_hay_que_volver_a_decidir(self):
        f = self.tango(1, 2)
        self.proponer(f)
        pk = m.Propuesta.objects.get().pk
        bien = self.visto(pk)
        for malo in ('99', '100', bien.replace('ARS', 'USD'), bien.replace('INVENTADO', 'CAMBIADO')):
            self.assertNotEqual(malo, bien)
            self.post(400, accion='aprobar', propuesta=pk, queda=malo)
            self.post(400, accion='todo', visto=[f'{pk} {malo}'])
        self.assertEqual(len(por_decidir(self.a, HOY)), 1)
        self.post(accion='todo', visto=[f'{pk} {bien}'])
        self.assertEqual(por_decidir(self.a, HOY), [])
        self.pagar(f, '40')
        self.assertEqual(self.estados(), [('Proveedor inventado', 'aprobado', 60)])
        self.deshacer()
        m.Carga.objects.filter(pk=f.pk).update(datos=dict(f.datos, pendiente='150', total='150'))
        self.assertEqual(self.estados(), [('Proveedor inventado', 'propuesto', 150)])
        self.assertEqual(len(por_decidir(self.a, HOY)), 1)
        r = self.client.get(self.URL)
        self.assertContains(r, 'Cambió')
        self.assertContains(r, 'class="numerito"')
        m.Carga.objects.filter(pk=f.pk).update(datos=dict(f.datos, proveedor='Otro'))
        self.assertEqual(self.estados(), [('Otro', 'propuesto', 100)])
        m.Carga.objects.filter(pk=f.pk).update(datos=f.datos)
        self.pagar(f)
        self.assertEqual(self.estados(), [])

    def test_no_se_propone_dos_veces_y_sacar(self):
        f = self.tango(1, 2)
        self.proponer(f)
        self.proponer(f, estado=400)
        self.post(400, accion='proponer', dia=str(HOY))
        pk = m.Propuesta.objects.get().pk
        self.entrar('admin')
        self.assertEqual(self.client.post(self.URL, dict(accion='sacar', propuesta=pk)).status_code, 403)
        self.entrar('dueno')
        self.post(accion='sacar', propuesta=pk)
        self.proponer(f)
        self.assertEqual(len(self.estados()), 1)
