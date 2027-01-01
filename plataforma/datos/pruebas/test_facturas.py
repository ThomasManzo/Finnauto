"""Facturas con un ARCA de mentira, en memoria. Los CUIT son inventados y «hoy» es el martes 22 de diciembre de 2026."""
import os
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from datos import arca, models as m
from datos.acceso import para_usuario
from datos.facturas import Facturador, cuentas
from datos.gestion import a_mano
from datos.pruebas.test_inicio import HOY, ZONA, InicioPrueba, solo_lo_suyo
from datos.vistas_facturas import cantidad

URL = '/c/a/facturas/'
EMPRESA, CLIENTE = '30500000003', '20111111112'


TODO = dict(MonId='PES', MonCotiz='1', Concepto='1', DocTipo='99', ImpNeto='100.00', ImpOpEx='0', ImpIVA='21.00')


class ArcaDeMentira:
    """Se porta como dice el manual: numeración corrida, un número no se repite, y la respuesta se puede perder."""
    def __init__(self):
        self.hechas, self.pedidos, self.corte, self.rechazo = {}, [], None, None

    def __call__(self, direccion, cuerpo, accion=''):
        x = arca.leer_xml(cuerpo.encode())
        metodo = x.tag.rsplit('}', 1)[-1]
        self.pedidos.append((metodo, cuerpo))
        d = lambda n: arca.dato(x, n)
        clave = int(d('PtoVta')), int(d('CbteTipo'))
        ultimo = max((n for p, t, n in self.hechas if (p, t) == clave), default=0)
        if metodo == 'FECompUltimoAutorizado':
            return self.responde(f'<CbteNro>{ultimo}</CbteNro>')
        if metodo == 'FECompConsultar':
            f = self.hechas.get((*clave, int(d('CbteNro'))))
            mas = lambda f: ''.join(f'<{k}>{v}</{k}>' for k, v in f.get('mas', {}).items())
            return self.responde('<Errors><Err><Code>602</Code><Msg>No existen datos</Msg></Err></Errors>' if f is None else
                                 f'<ResultGet><DocNro>{f["doc"]}</DocNro><CbteFch>{f["fecha"]}</CbteFch><ImpTotal>{f["total"]}</ImpTotal>{mas(f)}<Resultado>A</Resultado><CodAutorizacion>{f["cae"]}</CodAutorizacion><FchVto>20270101</FchVto></ResultGet>')
        if self.corte == 'antes':
            raise arca.SinRespuesta('ARCA no contesta.')
        numero = int(d('CbteDesde'))
        falla = self.rechazo or ((10016, 'El número no corresponde') if numero != ultimo + 1 else None)
        if falla:
            return self.responde(f'<FeDetResp><FECAEDetResponse><Resultado>R</Resultado><CAE></CAE><Observaciones><Obs><Code>{falla[0]}</Code><Msg>{falla[1]}</Msg></Obs></Observaciones></FECAEDetResponse></FeDetResp>')
        cae = f'{70000000000000 + len(self.hechas) + 1}'
        self.hechas[(*clave, numero)] = dict(doc=d('DocNro'), fecha=d('CbteFch'), total=d('ImpTotal'), cae=cae, mas={k: d(k) for k in ('Concepto', 'DocTipo', 'ImpNeto', 'ImpOpEx', 'ImpIVA', 'MonId', 'MonCotiz') if d(k)})
        if self.corte == 'despues':
            raise arca.SinRespuesta('ARCA no contesta.')
        return self.responde(f'<FeDetResp><FECAEDetResponse><Resultado>A</Resultado><CAE>{cae}</CAE><CAEFchVto>20270101</CAEFchVto></FECAEDetResponse></FeDetResp>')

    def responde(self, adentro):
        return arca.leer_xml(f'<R xmlns="{arca.ESPACIO}">{adentro}</R>'.encode())


class Facturas(InicioPrueba):
    def setUp(self):
        super().setUp()
        self.usuario.user_permissions.add(Permission.objects.get(codename='administrar_todos_los_clientes'))
        self.arca = ArcaDeMentira()
        for que, por in (('mandar', self.arca), ('conectado', lambda: True), ('pase', lambda: dict(token='t', sign='s'))):
            p = patch.object(arca, que, por)
            p.start()
            self.addCleanup(p.stop)

    def empresa(self, condicion='inscripto', **otros):
        return self.client.post(URL + 'empresa/', dict(dict(cuit=EMPRESA, nombre='Comercio A', condicion=condicion, domicilio='Calle 1', inicio='2020-01-01', punto='3'), **otros))

    def cargar(self, renglones=(('Servicio', '1', '121', '21'),), url='nueva/', **otros):
        d = dict(dict(receptor='', receptor_condicion='5', documento='', fecha=str(HOY), concepto='1', con_iva='si', envio=uuid4()), **otros)
        return self.client.post(URL + url, dict(d, detalle=[r[0] for r in renglones], cantidad=[r[1] for r in renglones], precio=[r[2] for r in renglones], iva=[r[3] for r in renglones]))

    def una(self, **otros):
        r = self.cargar(**otros)
        self.assertEqual(r.status_code, 302, r.context and r.context.get('error'))
        return m.Factura.objects.latest('pk')

    def hacer(self, f, accion='emitir'):
        r = self.client.post(f'{URL}{f.pk}/', dict(accion=accion), follow=True)
        f.refresh_from_db()
        return r

    # --- Cuentas ---

    def test_el_iva_y_los_centavos_siempre_cierran(self):
        for con_iva in (True, False):
            for precios in (('121', '10.05', '0.01'), ('33.33', '33.33', '33.34'), ('999999999.99',)):
                lineas = [dict(detalle='x', cantidad=Decimal(3), precio=Decimal(p), iva=t) for p, t in zip(precios, ('21', '21', '10.5'))]
                with self.subTest(con_iva=con_iva, precios=precios):
                    c = cuentas(lineas, 'A', con_iva)
                    self.assertEqual(c['total'], c['neto'] + c['exento'] + c['iva'])
                    self.assertEqual(sum(Decimal(r['neto']) for r in c['renglones']), c['neto'] + c['exento'])
                    self.assertEqual(sum(Decimal(r['final']) for r in c['renglones']), c['total'])
                    self.assertEqual(sum(Decimal(a['importe']) for a in c['alicuotas']), c['iva'])
                    for a in c['alicuotas']:
                        self.assertLessEqual(abs(Decimal(a['importe']) - Decimal(a['base']) * Decimal(a['tasa']) / 100), Decimal('0.01'))
        c = cuentas([dict(detalle='x', cantidad=Decimal(1), precio=Decimal(121), iva='21')], 'B', True)
        self.assertEqual((c['neto'], c['iva'], c['total']), (100, 21, 121))
        c = cuentas([dict(detalle='x', cantidad=Decimal(2), precio=Decimal(50), iva='exento')], 'C', True)
        self.assertEqual((c['neto'], c['iva'], c['total'], c['alicuotas']), (100, 0, 100, []))

    def test_la_letra_sale_sola(self):
        self.empresa()
        for condicion, documento, tipo in (('1', CLIENTE, 1), ('6', CLIENTE, 1), ('5', '', 6), ('5', '30111222', 6), ('4', CLIENTE, 6)):
            self.assertEqual(self.una(receptor='Ejemplo', receptor_condicion=condicion, documento=documento).tipo, tipo)
        for otra in ('monotributo', 'exento'):
            self.empresa(otra)
            f = self.una(receptor='Ejemplo', receptor_condicion='1', documento=CLIENTE)
            self.assertEqual((f.tipo, f.iva, f.alicuotas), (11, 0, []))

    def test_lo_que_se_manda_es_lo_que_pide_el_manual(self):
        self.empresa()
        f = self.una(receptor='Ejemplo SA', receptor_condicion='1', documento='20-11111111-2', concepto='3', desde='2026-12-01', hasta='2026-12-31', vence='2027-01-10', con_iva='no',
                     renglones=(('Uno', '2', '50', '21'), ('Dos', '1', '50', '10.5'), ('Tres', '1', '10', 'exento'), ('', '1', '', '21')))
        self.hacer(f)
        cuerpo = dict(self.arca.pedidos)['FECAESolicitar']
        self.assertIn('<FeCabReq><CantReg>1</CantReg><PtoVta>3</PtoVta><CbteTipo>1</CbteTipo></FeCabReq>', cuerpo)
        self.assertIn('<Concepto>3</Concepto><DocTipo>80</DocTipo><DocNro>20111111112</DocNro><CbteDesde>1</CbteDesde><CbteHasta>1</CbteHasta><CbteFch>20261222</CbteFch><ImpTotal>186.25</ImpTotal><ImpTotConc>0.00</ImpTotConc>'
                      '<ImpNeto>150.00</ImpNeto><ImpOpEx>10.00</ImpOpEx><ImpTrib>0.00</ImpTrib><ImpIVA>26.25</ImpIVA><FchServDesde>20261201</FchServDesde><FchServHasta>20261231</FchServHasta><FchVtoPago>20270110</FchVtoPago>'
                      '<MonId>PES</MonId><MonCotiz>1</MonCotiz><CondicionIVAReceptorId>1</CondicionIVAReceptorId><Iva><AlicIva><Id>5</Id><BaseImp>100.00</BaseImp><Importe>21.00</Importe></AlicIva>'
                      '<AlicIva><Id>4</Id><BaseImp>50.00</BaseImp><Importe>5.25</Importe></AlicIva></Iva>', cuerpo)

    def test_no_se_puede_meter_nada_en_el_pedido(self):
        self.assertEqual(arca.armar(dict(A='</A><B>1</B>')), '<A>&lt;/A&gt;&lt;B&gt;1&lt;/B&gt;</A>')
        with self.assertRaises(arca.SinRespuesta):
            arca.leer_xml(b'<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')

    # --- Autorizar ---

    def test_sale_autorizada_y_no_se_toca_mas(self):
        self.empresa()
        f = self.una()
        r = self.hacer(f)
        self.assertEqual((f.estado, f.numero, f.cae, f.ambiente), ('autorizada', 1, '70000000000001', 'prueba'))
        for dice in ('Prueba, sin validez fiscal', '00003-00000001', 'IVA Contenido: $ 21,00', '<svg', f.cae):
            self.assertContains(r, dice)
        self.assertEqual(self.client.get(f'{URL}{f.pk}/cambiar/').status_code, 404)
        for accion in ('emitir', 'descartar', 'comprobar', 'x'):
            self.assertEqual(self.client.post(f'{URL}{f.pk}/', dict(accion=accion)).status_code, 400)
        self.assertEqual(len(self.arca.hechas), 1)
        self.assertEqual(self.una().numero, None)

    def test_un_rechazo_vuelve_a_borrador_con_el_motivo(self):
        self.empresa()
        f = self.una()
        self.arca.rechazo = (10015, 'El DNI no existe')
        self.assertContains(self.hacer(f), 'El DNI no existe')
        self.assertEqual((f.estado, f.numero), ('borrador', None))
        self.assertContains(self.client.get(URL), 'No salió')
        self.arca.rechazo = None
        self.hacer(f)
        self.assertEqual((f.estado, f.numero, f.motivo), ('autorizada', 1, ''))

    def esperar(self, segundos=120):
        return patch('django.utils.timezone.now', return_value=datetime(2026, 12, 22, 10, tzinfo=ZONA) + timedelta(seconds=segundos))

    def test_si_se_pierde_la_respuesta_no_sale_dos_veces(self):
        self.empresa()
        f, otra = self.una(), self.una()
        self.arca.corte = 'despues'
        self.assertContains(self.hacer(f), 'Volver a intentar')
        self.assertEqual((f.estado, f.numero), ('enviando', 1))
        self.assertEqual(self.client.post(f'{URL}{f.pk}/', dict(accion='emitir')).status_code, 400)     # No se vuelve a pedir.
        self.assertEqual(self.client.post(f'{URL}{otra.pk}/', dict(accion='emitir')).status_code, 400)  # Ni otra del mismo tipo.
        self.assertEqual(self.client.post(f'{URL}{f.pk}/', dict(accion='comprobar')).status_code, 400)  # Todavía puede estar viajando.
        self.arca.corte = None
        with self.esperar():
            self.hacer(f, 'comprobar')
        self.assertEqual((f.estado, f.numero, f.cae, len(self.arca.hechas)), ('autorizada', 1, '70000000000001', 1))
        self.hacer(otra)
        self.assertEqual(otra.numero, 2)

    def test_si_arca_nunca_la_recibio_va_de_nuevo_con_el_mismo_numero(self):
        self.empresa()
        f = self.una()
        self.arca.corte = 'antes'
        self.hacer(f)
        self.assertEqual(f.estado, 'enviando')
        self.arca.corte = None
        with self.esperar():
            self.hacer(f, 'comprobar')
        self.assertEqual((f.estado, f.numero, len(self.arca.hechas)), ('autorizada', 1, 1))

    def test_si_llega_tarde_entre_la_consulta_y_el_reintento_sale_una_sola(self):
        self.empresa()
        f = self.una()
        self.arca.corte = 'antes'
        self.hacer(f)
        self.arca.corte, viejo = None, self.arca.__call__

        def tarde(direccion, cuerpo, accion=''):
            r = viejo(direccion, cuerpo, accion)
            if 'FECompConsultar' in cuerpo and not self.arca.hechas:  # Llega justo después de decir que no la tenía.
                self.arca.hechas[(3, 6, 1)] = dict(doc='0', fecha='20261222', total='121.00', cae='70000000000099', mas=TODO)
            return r
        with self.esperar(), patch.object(arca, 'mandar', tarde):
            self.hacer(f, 'comprobar')
        self.assertEqual((f.estado, f.numero, f.cae, list(self.arca.hechas)), ('autorizada', 1, '70000000000099', [(3, 6, 1)]))

    def test_una_igual_por_fuera_pero_con_otro_iva_no_es_la_misma(self):
        self.empresa()
        f = self.una()
        self.arca.corte = 'antes'
        self.hacer(f)
        self.arca.hechas[(3, 6, 1)] = dict(doc='0', fecha='20261222', total='121.00', cae='70000000000050', mas=dict(ImpNeto='0', ImpOpEx='121.00', ImpIVA='0'))
        self.arca.corte = None
        with self.esperar():
            self.hacer(f, 'comprobar')
        self.assertEqual((f.estado, f.cae, f.numero), ('borrador', '', None))

    def test_si_arca_contesta_a_medias_sigue_sin_confirmar(self):
        self.empresa()
        f = self.una()
        self.arca.corte = 'antes'
        self.hacer(f)
        self.arca.corte = None
        self.arca.hechas[(3, 6, 1)] = dict(doc='0', fecha='20261222', total='121.00', cae='70000000000050', mas=dict(TODO, ImpIVA=''))
        with self.esperar():
            self.hacer(f, 'comprobar')
        self.assertEqual((f.estado, f.cae, f.numero), ('enviando', '', 1))

    def test_un_borrador_de_antes_tambien_tiene_que_decir_quien_es(self):
        self.empresa()
        f = self.una()
        m.Factura.objects.filter(pk=f.pk).update(total=12_000_000)
        self.hacer(f)
        self.assertEqual((f.estado, self.arca.hechas), ('borrador', {}))

    def test_si_llega_tarde_se_reconoce_por_el_numero(self):
        """La primera entró después de que ARCA dijera que no la tenía: el segundo pedido lleva el mismo número, ARCA lo rechaza y se encuentra la primera."""
        self.empresa()
        f = self.una()
        viejo = self.arca.__call__

        def tarde(direccion, cuerpo, accion=''):
            if 'FECAESolicitar' in cuerpo and not self.arca.hechas:
                self.arca.hechas[(3, 6, 1)] = dict(doc='0', fecha='20261222', total='121.00', cae='70000000000099', mas=TODO)
            return viejo(direccion, cuerpo, accion)
        with patch.object(arca, 'mandar', tarde):
            self.hacer(f)
        self.assertEqual((f.estado, f.numero, f.cae, len(self.arca.hechas)), ('autorizada', 1, '70000000000099', 1))

    def test_un_numero_usado_por_otra_no_se_toma_como_propio(self):
        self.empresa()
        f = self.una()
        self.arca.corte = 'antes'
        self.hacer(f)
        self.arca.hechas[(3, 6, 1)] = dict(doc='0', fecha='20261222', total='999.00', cae='70000000000050')
        self.arca.corte = None
        with self.esperar():
            self.hacer(f, 'comprobar')
        self.assertEqual((f.estado, f.cae), ('borrador', ''))

    def test_la_base_no_deja_repetir_un_numero_ni_autorizar_a_medias(self):
        self.empresa()
        f, g = self.una(), self.una()
        self.hacer(f)
        for cambios in (dict(numero=1), dict(estado='autorizada'), dict(estado='autorizada', numero=8)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                m.Factura.objects.filter(pk=g.pk).update(**cambios)

    def test_un_borrador_viejo_no_sale(self):
        self.empresa()
        f = self.una()
        m.Factura.objects.filter(pk=f.pk).update(fecha=HOY - timedelta(days=6))
        self.assertContains(self.client.post(f'{URL}{f.pk}/', dict(accion='emitir')), 'La fecha quedó vieja', status_code=400)
        self.assertEqual(self.arca.pedidos, [])

    def test_sin_conectar_no_se_envia(self):
        self.empresa()
        f = self.una()
        with patch.object(arca, 'conectado', lambda: False):
            self.assertContains(self.client.get(f'{URL}{f.pk}/'), 'Falta conectar ARCA')
            self.assertEqual(self.client.post(f'{URL}{f.pk}/', dict(accion='emitir')).status_code, 400)
        self.assertEqual(self.arca.pedidos, [])

    # --- Notas ---

    def test_notas_de_credito_hasta_el_total(self):
        self.empresa()
        f = self.una(receptor='Ejemplo SA', receptor_condicion='6', documento=CLIENTE)
        self.assertEqual(self.client.get(f'{URL}nueva/?nota={f.pk}').status_code, 404)  # Sin autorizar no hay qué anular.
        self.assertContains(self.hacer(f), 'Pequeños Contribuyentes')
        self.assertContains(self.client.get(f'{URL}nueva/?nota={f.pk}'), 'Nota de crédito')
        ir = f'nueva/?nota={f.pk}'
        nota = self.una(url=ir, clase='credito', renglones=(('Devolución', '1', '100', '21'),))
        self.hacer(nota)
        self.assertEqual((nota.tipo, nota.documento, nota.numero), (3, CLIENTE, 1))
        self.assertIn(f'<CbtesAsoc><CbteAsoc><Tipo>1</Tipo><PtoVta>3</PtoVta><Nro>1</Nro><Cuit>{EMPRESA}</Cuit><CbteFch>20261222</CbteFch></CbteAsoc></CbtesAsoc>', self.arca.pedidos[-1][1])
        r = self.cargar(url=ir, clase='credito', renglones=(('Devolución', '1', '22', '21'),))
        self.assertContains(r, 'quedan $ 21,00 para devolver', status_code=400)
        self.assertEqual(self.una(url=ir, clase='debito', renglones=(('Ajuste', '1', '22', '21'),)).tipo, 2)

    def test_dos_notas_a_la_par_no_pasan_del_total(self):
        self.empresa()
        f = self.una()
        self.hacer(f)
        yo = Facturador(para_usuario(self.usuario), self.a)
        datos = lambda: yo.leer_factura(dict(clase='credito', concepto='1', fecha=str(HOY), con_iva='si'), [dict(detalle='x', cantidad='1', precio='80', iva='21')], f)
        una, otra = datos(), datos()  # Las dos se revisaron antes de que se guarde la primera.
        n = yo.guardar_factura(una, uuid4())
        with self.assertRaisesMessage(ValidationError, 'quedan $ 41,00'):
            yo.guardar_factura(otra, uuid4())
        m.Factura.objects.filter(pk=n.pk).update(total=122)
        self.assertEqual(self.client.post(f'{URL}{n.pk}/', dict(accion='emitir')).status_code, 400)

    def test_un_dueno_no_puede_poner_el_cuit_de_otro(self):
        self.empresa()
        self.usuario.user_permissions.clear()
        m.Membresia.objects.create(cliente=self.a, usuario=self.usuario, rol='dueno')
        self.assertContains(self.empresa(cuit=CLIENTE), 'lo carga finauto', status_code=400)
        self.assertEqual(self.empresa(domicilio='Calle 2').status_code, 302)
        self.assertEqual(m.Emisor.objects.values_list('cuit', 'domicilio').get(), (EMPRESA, 'Calle 2'))
        m.Emisor.objects.all().delete()
        self.assertContains(self.empresa(), 'lo carga finauto', status_code=400)

    def test_desde_diez_millones_hay_que_decir_quien_es(self):
        self.empresa()
        grande = (('Máquina', '1', '10000000', '21'),)
        self.assertContains(self.cargar(grande), 'ARCA pide el nombre', status_code=400)
        self.assertEqual(self.cargar(grande, receptor='Ana Ejemplo', receptor_domicilio='Calle 3', documento='30111222').status_code, 302)
        self.assertEqual(self.cargar((('Máquina', '1', '9999999,99', '21'),)).status_code, 302)

    def test_la_cantidad_no_pierde_decimales(self):
        self.empresa()
        f = self.una(renglones=(('Tela', '1,234', '1000', '21'),))
        self.assertContains(self.client.get(f'{URL}{f.pk}/'), '1,234')
        self.assertContains(self.client.get(f'{URL}{f.pk}/cambiar/'), 'value="1,234"')
        self.assertEqual([cantidad(x) for x in ('1', '1234.500', '0.05', '10')], ['1', '1.234,5', '0,05', '10'])

    # --- La pantalla ---

    def test_errores_que_se_entienden(self):
        self.assertEqual(self.client.get(URL + 'nueva/').status_code, 302)
        self.assertEqual(self.empresa(cuit='30500000001').status_code, 400)
        self.empresa()
        for cambio, dice in ((dict(receptor_condicion='1'), 'Falta el CUIT'), (dict(receptor_condicion='1', documento='20111111111'), 'Revisá el CUIT'), (dict(documento='12'), 'Revisá el CUIT o el DNI'),
                             (dict(receptor_condicion='1', documento=CLIENTE), 'Falta el nombre'), (dict(fecha=str(HOY - timedelta(days=6))), 'hasta 5 días'), (dict(fecha='2027-01-01'), 'La fecha'), (dict(concepto='2'), 'desde cuándo'),
                             (dict(concepto='2', desde='2026-12-02', hasta='2026-12-01', vence='2026-12-30'), 'termina antes'), (dict(renglones=()), 'Falta qué'), (dict(renglones=(('x', '0', '1', '21'),)), 'la cantidad'),
                             (dict(renglones=(('x', '1', '', '21'),)), 'el precio'), (dict(renglones=(('x', '1', '1', '99'),)), 'Elegí el IVA'), (dict(renglones=(('', '1', '5', '21'),)), 'falta el detalle')):
            with self.subTest(dice):
                self.assertContains(self.cargar(**cambio), dice, status_code=400)
        self.assertFalse(m.Factura.objects.exists())

    def test_doble_toque_cambiar_y_descartar(self):
        self.empresa()
        envio = uuid4()
        self.assertEqual(self.una(envio=envio).pk, self.una(envio=envio).pk)
        f = m.Factura.objects.get()
        self.assertContains(self.client.get(f'{URL}{f.pk}/cambiar/'), 'value="121"')
        self.cargar(url=f'{f.pk}/cambiar/', renglones=(('Otro', '1.000', '1.250,50', '21'),))
        f.refresh_from_db()
        self.assertEqual((m.Factura.objects.count(), f.total), (1, 1250500))
        self.assertContains(self.client.post(f'{URL}nueva/', dict(mas='1', detalle=['a'], cantidad=['1'], precio=['5'], iva=['21'])), 'name="detalle"', count=2)
        self.assertContains(self.client.get(f'{URL}nueva/?como={f.pk}'), 'Otro')
        self.client.post(f'{URL}{f.pk}/', dict(accion='descartar'))
        self.assertEqual(self.client.get(f'{URL}{f.pk}/').status_code, 404)

    def test_solo_aparece_a_quien_la_usa_y_nadie_ve_la_de_otro(self):
        self.assertNotContains(self.client.get('/c/a/'), URL)
        self.empresa()
        self.assertContains(self.client.get('/c/a/'), URL)
        f = self.una()
        for ir in (f'/c/b/facturas/{f.pk}/', f'/c/b/facturas/{f.pk}/cambiar/'):
            self.assertIn(self.client.get(ir).status_code, (302, 404))
        self.usuario.user_permissions.remove(Permission.objects.get(codename='administrar_todos_los_clientes'))
        self.assertEqual(self.client.post(f'{URL}{f.pk}/', dict(accion='emitir')).status_code, 403)
        self.assertEqual(self.client.get(URL + 'nueva/').status_code, 404)

    def test_el_qr_lleva_lo_que_pide_arca(self):
        self.empresa()
        f = self.una(receptor='Ejemplo', receptor_condicion='1', documento=CLIENTE)
        self.hacer(f)
        self.assertEqual(arca.leer_qr(arca.direccion_qr(f, f.emisor)), dict(ver=1, fecha='2026-12-22', cuit=int(EMPRESA), ptoVta=3, tipoCmp=1, nroCmp=1, importe=121.0, moneda='PES', ctz=1, tipoDocRec=80, nroDocRec=int(CLIENTE), tipoCodAut='E', codAut=70000000000001))


class Certificado(InicioPrueba):
    def setUp(self):
        super().setUp()
        p = patch.dict(os.environ, FINAUTO_CLAVES_CIFRADO=Fernet.generate_key().decode())
        p.start()
        self.addCleanup(p.stop)

    def firmar(self, pedido, clave=None, dias=30):
        """Lo que haría ARCA con el pedido."""
        p, suya = x509.load_pem_x509_csr(pedido), rsa.generate_private_key(public_exponent=65537, key_size=2048)
        ahora = timezone.now()
        return x509.CertificateBuilder().subject_name(p.subject).issuer_name(p.subject).public_key(clave or p.public_key()).serial_number(7).not_valid_before(ahora - timedelta(days=1)).not_valid_after(
            ahora + timedelta(days=dias)).sign(suya, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)

    def test_del_pedido_al_permiso(self):
        self.assertFalse(arca.conectado())
        with self.assertRaises(arca.ErrorArca):
            arca.pase()
        pedido = arca.pedir_certificado(CLIENTE)
        self.assertIn(f'CUIT {CLIENTE}', x509.load_pem_x509_csr(pedido).subject.rfc4514_string())
        self.assertNotIn(b'PRIVATE', pedido)
        with self.assertRaises(arca.ErrorArca):
            arca.pedir_certificado(CLIENTE)  # No se pisa sin querer.
        ajena = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
        for malo in (b'x', self.firmar(pedido, ajena)):
            with self.assertRaises(arca.ErrorArca):
                arca.cargar_certificado(malo)
        arca.cargar_certificado(self.firmar(pedido))
        self.assertTrue(arca.conectado())
        veces = []

        def ingreso(direccion, cuerpo, accion=''):
            veces.append(direccion)
            firmado = arca.b64decode(arca.dato(arca.leer_xml(cuerpo.encode()), 'in0'))
            self.assertEqual(len(pkcs7.load_der_pkcs7_certificates(firmado)), 1)
            self.assertIn(b'<service>wsfe</service>', firmado)
            hasta = (timezone.now() + timedelta(hours=12)).isoformat()
            return arca.leer_xml(f'<r><loginCmsReturn>&lt;t&gt;&lt;expirationTime&gt;{hasta}&lt;/expirationTime&gt;&lt;token&gt;T&lt;/token&gt;&lt;sign&gt;S&lt;/sign&gt;&lt;/t&gt;</loginCmsReturn></r>'.encode())
        with patch.object(arca, 'mandar', ingreso):
            self.assertEqual([arca.pase()['token'], arca.pase()['token']], ['T', 'T'])
        self.assertEqual(veces, [arca.INGRESO])  # El segundo sale de lo guardado.
        self.assertFalse(m.Secreto.objects.filter(valor_cifrado__contains=b'token').exists())

    def test_nada_apunta_al_ambiente_real(self):
        from pathlib import Path
        fuente = Path(arca.__file__).read_text()
        self.assertNotIn('servicios1', fuente)
        self.assertNotIn('//wsaa.afip', fuente)


CBU = '01100006' + '0000000000001' + '7'


@solo_lo_suyo
class Especiales(Facturas):
    """En dólares y de crédito MiPyME. Las pruebas de la clase madre no se repiten."""
    def setUp(self):
        super().setUp()
        self.empresa(cbu=CBU)
        contestar, self.cambio = self.arca.__call__, '1415.5'

        def con_cambio(direccion, cuerpo, accion=''):
            if 'FEParamGetCotizacion' in cuerpo:
                self.arca.pedidos.append(('cotizacion', cuerpo))
                return self.arca.responde(f'<ResultGet><MonId>DOL</MonId><MonCotiz>{self.cambio}</MonCotiz></ResultGet>')
            return contestar(direccion, cuerpo, accion)
        p = patch.object(arca, 'mandar', con_cambio)
        p.start()
        self.addCleanup(p.stop)

    def otra_empresa(self, **otros):
        return self.una(**dict(dict(receptor='Empresa Inventada', receptor_condicion='1', documento=CLIENTE, receptor_domicilio='Calle 2'), **otros))

    def pedido(self, metodo='FECAESolicitar'):
        return arca.leer_xml([c for q, c in self.arca.pedidos if q == metodo][-1].encode())

    def dato(self, nombre):
        return arca.dato(self.pedido(), nombre)

    def test_en_dolares(self):
        f = self.otra_empresa(moneda='USD', cobra='ARS')
        r = self.hacer(f)
        self.assertEqual((f.estado, f.moneda, f.cambio), ('autorizada', 'USD', Decimal('1415.5')))
        self.assertEqual((self.dato('MonId'), Decimal(self.dato('MonCotiz')), self.dato('CanMisMonExt')), ('DOL', Decimal('1415.5'), 'N'))
        # La del lunes: «hoy» es martes.
        self.assertEqual(arca.dato(self.pedido('cotizacion'), 'FchCotiz'), '20261221')
        self.assertContains(r, 'Total en pesos')
        self.assertEqual(arca.leer_qr(arca.direccion_qr(f, f.emisor))['ctz'], 1415.5)
        self.cambio = '1500'
        nota = self.una(url=f'nueva/?nota={f.pk}', clase='credito')
        self.hacer(nota)
        self.assertEqual((nota.moneda, nota.cambio), ('USD', Decimal('1415.5')))

    def test_en_dolares_que_se_cobra_en_dolares(self):
        f = self.otra_empresa(moneda='USD', cobra='USD')
        r = self.hacer(f)
        self.assertEqual((self.dato('MonCotiz'), self.dato('CanMisMonExt')), (None, 'S'))
        # El cambio lo pone ARCA. Hasta saberlo no hay QR, porque lo lleva adentro.
        self.assertEqual((f.estado, f.cambio), ('autorizada', None))
        self.assertFalse(r.context['papel']['qr'])
        self.assertContains(r, 'Volver a intentar')
        suya = self.arca.hechas[3, 1, 1]
        for malo in (dict(MonId='PES', MonCotiz='1420.123456'), dict(MonId='DOL', MonCotiz='')):
            suya['mas'].update(malo)
            self.hacer(f, 'comprobar')
            self.assertIsNone(f.cambio)
        suya['mas'].update(MonId='DOL', MonCotiz='1420.123456')
        r = self.hacer(f, 'comprobar')
        self.assertEqual((f.estado, f.cambio), ('autorizada', Decimal('1420.123456')))
        self.assertTrue(r.context['papel']['qr'])
        self.assertEqual(arca.leer_qr(arca.direccion_qr(f, f.emisor))['ctz'], 1420.123456)

    def test_perdida_en_dolares_se_confirma_solo_con_la_misma_moneda(self):
        for cambia, estado in ((dict(MonId='PES'), 'borrador'), (dict(MonCotiz='1400'), 'borrador'), (dict(MonId=''), 'enviando'), ({}, 'autorizada')):
            f = self.otra_empresa(moneda='USD')
            self.arca.corte = 'despues'
            self.hacer(f)
            self.assertEqual(f.estado, 'enviando')
            self.arca.corte = None
            hecha = self.arca.hechas[3, 1, f.numero]
            bien = dict(hecha['mas'])
            hecha['mas'].update(cambia)
            m.Factura.objects.filter(pk=f.pk).update(enviada_en=timezone.now() - timedelta(minutes=5))
            self.hacer(f, 'comprobar')
            with self.subTest(cambia=cambia):
                self.assertEqual(f.estado, estado)
            hecha['mas'] = bien
            m.Factura.objects.filter(pk=f.pk).update(estado='borrador')

    def test_sin_cotizacion_vuelve_a_borrador(self):
        self.cambio = ''
        f = self.otra_empresa(moneda='USD')
        self.hacer(f)
        self.assertEqual((f.estado, f.numero), ('borrador', None))
        self.assertNotIn('FECAESolicitar', [q for q, _ in self.arca.pedidos])
        self.assertEqual(self.cargar(moneda='USD').status_code, 400)
        self.assertEqual(self.cargar(moneda='EUR').status_code, 400)

    def test_en_pesos_no_cambia_nada(self):
        self.hacer(self.una())
        self.assertEqual((self.dato('MonId'), self.dato('MonCotiz'), self.dato('CanMisMonExt'), self.dato('Opcionales'), self.dato('FchVtoPago')), ('PES', '1', None, None, None))

    def test_de_credito_mipyme(self):
        f = self.otra_empresa(mipyme='si', circuito='SCA', vence='2027-01-20')
        r = self.hacer(f)
        self.assertEqual((f.estado, f.tipo), ('autorizada', 201))
        opcionales = {arca.dato(x, 'Id'): arca.dato(x, 'Valor') for x in arca.todos(self.pedido(), 'Opcional')}
        self.assertEqual((opcionales, self.dato('FchVtoPago')), ({'2101': CBU, '27': 'SCA'}, '20270120'))
        self.assertContains(r, 'Factura de crédito electrónica MiPyMEs (FCE)')
        self.assertEqual(self.cargar(url=f'nueva/?nota={f.pk}', clase='debito', anula='si').status_code, 400)
        nota = self.una(url=f'nueva/?nota={f.pk}', clase='credito', anula='si')
        self.hacer(nota)
        opcionales = {arca.dato(x, 'Id'): arca.dato(x, 'Valor') for x in arca.todos(self.pedido(), 'Opcional')}
        self.assertEqual((nota.tipo, opcionales, self.dato('FchVtoPago')), (203, {'22': 'S'}, None))

    def test_lo_que_falta_para_una_mipyme(self):
        bien = dict(receptor='Empresa Inventada', receptor_condicion='1', documento=CLIENTE, mipyme='si', circuito='SCA', vence='2027-01-20')
        for malo in (dict(circuito=''), dict(vence=''), dict(vence='2026-12-01'), dict(receptor_condicion='5')):
            self.assertEqual(self.cargar(**dict(bien, **malo)).status_code, 400, malo)
        self.assertEqual(self.empresa(cbu=CBU[:-1] + '8').status_code, 400)
        self.assertEqual(m.Emisor.objects.get().cbu, CBU)
        self.empresa(cbu='')
        self.assertEqual(self.cargar(**bien).status_code, 400)

    def test_pasa_a_por_cobrar_solo_una_de_verdad(self):
        f = self.otra_empresa()
        self.hacer(f)
        cobrar = lambda: self.client.post(f'{URL}{f.pk}/', dict(accion='cobrar', vence='2027-01-10')).status_code
        self.assertEqual((cobrar(), m.Comprobante.objects.count()), (400, 0))
        m.Factura.objects.update(ambiente='real')
        self.assertEqual((cobrar(), cobrar()), (302, 400))
        c = m.Comprobante.objects.get()
        self.assertEqual((c.tipo, c.quien, c.importe, str(c.vence)), ('cobrar', 'Empresa Inventada', 121, '2027-01-10'))

    def test_las_notas_descuentan_recien_cuando_salen(self):
        f = self.otra_empresa()
        self.hacer(f)
        m.Factura.objects.update(ambiente='real')
        nota = lambda importe, clase='credito': self.una(url=f'nueva/?nota={f.pk}', clase=clase, renglones=(('x', '1', importe, '21'),))
        primera = nota('21')
        self.client.post(f'{URL}{f.pk}/', dict(accion='cobrar', vence='2027-01-10'))
        c = m.Comprobante.objects.get()
        self.assertEqual(c.importe, 121)  # La nota en borrador todavía no es nada.
        g = self.facturador()
        g.pagar('Cobro', str(c.pk), dict(dia=str(HOY), importe='50', cuenta='otra', queda='121.00'))
        falta = lambda: next(iter(a_mano(self.a, HOY)), dict(importe=0))['importe']
        self.assertEqual(falta(), 71)

        def sale(n):  # Como si ARCA la hubiera autorizado: desde la pantalla solo se hacen de prueba.
            m.Factura.objects.filter(pk=n.pk).update(ambiente='real', estado='enviando', numero=n.pk)
            g._anotar(n.pk, estado='autorizada', cae='1')
        sale(primera)
        c.refresh_from_db()
        self.assertEqual((c.importe, falta()), (100, 50))
        sale(nota('10', 'debito'))
        self.assertEqual(falta(), 60)
        sale(nota('90'))  # Ya se cobraron 50 y quedan 20: se cobró de más.
        self.assertEqual(falta(), 0)
        sale(nota('40', 'debito'))
        self.assertEqual(falta(), 10)

    def facturador(self):
        return Facturador(para_usuario(self.usuario), self.a)
