"""La estimación de ventas y su acierto, con datos inventados y un «hoy» fijo: martes 22 de diciembre de 2026."""
from datetime import date, datetime, timedelta
from decimal import Decimal

from datos import models as m
from datos.estimacion import cierre_del_mes, cobros, descuento_mensual, estimar, probar, ritmo, ventas
from datos.pruebas.test_caja_futura import CajaFuturaPrueba as Base
from datos.pruebas.test_inicio import HOY, ZONA


class EstimacionPrueba(Base):
    def parejo(self, desde=200, por_dia=10, demora=0, hasta=1):
        """Una venta igual por día: {(día, demora): importe}."""
        return {(HOY - timedelta(days=n), demora): Decimal(por_dia) for n in range(hasta, desde + 1)}

    def cobrar_parejo(self, desde=200, monto=10, demora=2):
        cuenta = self.cuenta('Mercado Pago')
        for n in range(1, desde + 1):
            self.cobro(cuenta, self.en(demora - n), monto, self.en(-n))
        return cuenta

    def anuncio(self, dia, costo, cliente=None):
        return m.PublicidadDiaria.objects.create(cliente=cliente or self.a, fuente='ejemplo', tienda='ejemplo', fecha=dia, publicacion='p',
                                                 moneda='ARS', costo=costo, clics=0, ventas_atribuidas=0)

    def debito(self, cuenta, dia, monto):
        return self.movimiento(cuenta, dia, -monto, None, fuente='mp_movimientos.csv', descripcion='SETTLEMENT', referencia='')

    def anuncios_y_debitos(self, cuenta, hasta=HOY):
        """10 por día desde septiembre. El débito es el doble de lo publicitado el mes anterior."""
        dia = date(2026, 9, 1)
        while dia < hasta:
            self.anuncio(dia, 10)
            dia += timedelta(days=1)
        for dia, monto in ((date(2026, 10, 11), 600), (date(2026, 11, 12), 620), (date(2026, 12, 11), 600)):
            self.debito(cuenta, dia, monto)

    def test_la_demora_deja_plata_afuera(self):
        # 10 por día durante 30 días: con 0 de demora entran 30 cobros, con 12 entran 18 y con 30 ninguno.
        for demora, total in ((0, 300), (12, 180), (29, 10), (30, 0)):
            por_dia = ritmo(self.parejo(demora=demora), HOY, 30)
            self.assertEqual((len(por_dia), sum(por_dia)), (31, total))
        por_dia = ritmo(self.parejo(demora=12), HOY, 30)
        self.assertEqual((por_dia[0], por_dia[12], por_dia[13], por_dia[30]), (0, 0, 10, 10))
        self.assertEqual(sum(ritmo(self.parejo(), HOY, 30, demora=7)), 230)

    def test_toma_el_ritmo_mas_prudente(self):
        lento, rapido = self.parejo(56, 10, hasta=29), self.parejo(28, 20)
        self.assertEqual(sum(ritmo({**lento, **rapido}, HOY, 10)), 150)      # Subió: promedio de 8 semanas.
        lento, rapido = self.parejo(28, 10), self.parejo(56, 20, hasta=29)
        self.assertEqual(sum(ritmo({**lento, **rapido}, HOY, 10)), 100)      # Bajó: solo las últimas 4.

    def test_la_prueba_no_mira_el_futuro(self):
        filas = self.parejo()
        antes = probar(filas, HOY - timedelta(days=1), 30)
        self.assertEqual({(p['estimado'], p['real']) for p in antes}, {(300, 300)})
        corte = antes[0]['corte']
        cambiado = {(dia, t): v * 9 if dia >= corte else v for (dia, t), v in filas.items()}
        primera = probar(cambiado, HOY - timedelta(days=1), 30)[0]
        self.assertEqual((primera['corte'], primera['estimado'], primera['real']), (corte, 300, 2700))

    def test_lo_que_se_libera_despues_no_cuenta_como_entrado(self):
        prueba = probar(self.parejo(demora=12), HOY - timedelta(days=1), 30)[0]
        self.assertEqual((prueba['estimado'], prueba['real']), (180, 180))

    def test_error_y_peor_vez(self):
        e = estimar(self.parejo(), HOY, 30)
        self.assertEqual((e['motivo'], e['total'], e['piso'], e['error']), ('', 300, 1, 0))
        # Los últimos 37 días cayó a la mitad: la peor vez baja y el error aparece.
        e = estimar({**self.parejo(), **self.parejo(37, 5)}, HOY, 30)
        self.assertEqual((e['total'], e['piso']), (150, Decimal('0.5')))
        self.assertGreater(e['error'], 0)
        # Si siempre vendió más que lo estimado, la peor vez no promete más que el ritmo.
        crece = {(HOY - timedelta(days=n), 0): Decimal(1000 - 4 * n) for n in range(1, 200)}
        self.assertEqual(estimar(crece, HOY, 30)['piso'], 1)

    def test_cuando_no_se_estima(self):
        casos = {'Todavía no hay ventas': {}, 'historia suficiente': self.parejo(150), 'con datos viejos': self.parejo(200, hasta=4),
                 'no hay ritmo': {**self.parejo(), **self.parejo(60, 0)}}
        for texto, filas in casos.items():
            self.assertIn(texto, estimar(filas, HOY, 30)['motivo'])
        self.assertEqual(estimar(self.parejo(200, hasta=3), HOY, 30)['total'], 300)  # Tres días de atraso todavía sirven.
        self.assertIn('ventas', estimar(self.parejo(), HOY, 0)['motivo'])

    def test_cobros_junta_por_dia_y_deja_afuera_lo_que_no_es_venta(self):
        mp = self.cuenta('Mercado Pago')
        self.cobro(mp, self.en(3), 100, self.en(-2))
        self.cobro(mp, self.en(3), -30, self.en(-2))
        self.cobro(mp, self.en(-9), 5, self.en(-2))      # Fecha de liberación rara: se toma como inmediata.
        self.cobro(mp, self.en(3), 999, HOY)             # Hoy todavía no terminó.
        self.debito(mp, self.en(-1), 400)
        self.cobro(self.cuenta('Mercado Pago', cliente=self.b, identificador='otra'), self.en(1), 777, self.en(-1))
        self.assertEqual(cobros(self.a, HOY), {(self.en(-2), 5, 0): 70, (self.en(-2), 0, 0): 5})

    def test_ventas_usa_el_criterio_de_el_mes(self):
        self.venta(self.en(-1), 100)
        self.venta(self.en(-1), 50, estado='cancelada')
        self.venta(HOY, 999)
        self.venta(self.en(-1), 777, cliente=self.b)
        self.assertEqual(sum(ventas(self.a, HOY).values()), 100)

    def test_descuento_mensual(self):
        mp = self.cuenta('Mercado Pago')
        self.anuncios_y_debitos(mp)
        d = descuento_mensual(self.a, HOY, self.en(30))
        # 21 días a 10, completados a 31, por 2.
        self.assertEqual((d['fecha'], d['importe'], d['publicidad'], d['meses'], d['a_medias']), (date(2027, 1, 11), Decimal('-620.00'), Decimal('310.00'), 3, True))
        self.assertIsNone(descuento_mensual(self.a, HOY, self.en(10)))       # Cae después de la ventana.
        self.assertIsNone(descuento_mensual(self.b, HOY, self.en(30)))
        self.carga('Deudas', fecha='2026-12-31', acreedor='Mercado  Libre SRL', concepto='cargos', moneda='ARS', importe='1', vencimiento=None, pagada=False)
        self.assertIsNone(descuento_mensual(self.a, HOY, self.en(30)))       # Ya está cargado: no va dos veces.

    def test_descuento_cargado_con_fecha_de_enero(self):
        mp = self.cuenta('Mercado Pago')
        self.anuncios_y_debitos(mp)
        d = self.carga('Deudas', fecha='2027-01-05', acreedor='Mercado Libre', concepto='cargos', moneda='ARS', importe='1', vencimiento='2027-01-12', pagada=False)
        self.assertIsNone(descuento_mensual(self.a, HOY, self.en(30)))
        d.delete()

    def test_la_prueba_no_usa_cobros_que_se_conocieron_despues(self):
        filas = {(dia, 0, 0): v for (dia, _), v in self.parejo().items()}
        antes = probar(filas, HOY - timedelta(days=1), 30)[0]
        tarde = {(antes['corte'] - timedelta(days=2), 0, 5): Decimal(280)}           # Se vendió antes del corte y se supo después.
        self.assertEqual(probar({**filas, **tarde}, HOY - timedelta(days=1), 30)[0]['estimado'], 300)
        sabido = {(antes['corte'] - timedelta(days=2), 0, 1): Decimal(280)}
        self.assertGreater(probar({**filas, **sabido}, HOY - timedelta(days=1), 30)[0]['estimado'], 300)

    def test_descuento_sin_meses_completos(self):
        mp = self.cuenta('Mercado Pago')
        self.anuncios_y_debitos(mp)
        m.PublicidadDiaria.objects.filter(fecha=date(2026, 10, 5)).delete()
        self.assertIsNone(descuento_mensual(self.a, HOY, self.en(30)))

    def test_descuento_del_mes_en_curso(self):
        mp = self.cuenta('Mercado Pago')
        dia = date(2026, 8, 1)
        while dia < date(2026, 12, 5):
            self.anuncio(dia, 10)
            dia += timedelta(days=1)
        for dia, monto in ((date(2026, 9, 11), 620), (date(2026, 10, 11), 600), (date(2026, 11, 11), 620)):
            self.debito(mp, dia, monto)
        hoy = date(2026, 12, 5)
        d = descuento_mensual(self.a, hoy, hoy + timedelta(days=30))
        self.assertEqual((d['fecha'], d['importe'], d['a_medias']), (date(2026, 12, 11), Decimal('-600.00'), False))
        partes = [self.debito(mp, date(2026, 12, d), 100) for d in (3, 4)]
        d = descuento_mensual(self.a, hoy, hoy + timedelta(days=30))
        self.assertEqual((d['importe'], d['en_partes']), (Decimal('-400.00'), True))   # Vino una parte: falta el resto.
        m.Movimiento.objects.filter(pk__in=[p.pk for p in partes]).delete()
        self.debito(mp, date(2026, 12, 4), 580)      # Se adelantó: no se espera otro, y enero todavía tiene pocos días de publicidad.
        self.assertIsNone(descuento_mensual(self.a, hoy, hoy + timedelta(days=30)))

    def test_la_caja_cierta_no_cambia_y_lo_estimado_va_aparte(self):
        mp = self.cobrar_parejo()
        self.saldo(mp, HOY, 1000)
        self.anuncios_y_debitos(mp)
        r = self.caja()
        self.assertEqual([r.context[k]['exacto'] for k in ('saldo', 'entra', 'queda')], ['$ 1.000,00', '$ 10,00', '$ 1.010,00'])
        ahora, peor = r.context['nuevas']['columnas']
        # 10 por día con 2 de demora: 28 cobros. Menos el débito de 620.
        self.assertEqual((ahora['nuevas']['exacto'], ahora['queda']['exacto']), ('$ 280,00', '$ 670,00'))
        self.assertEqual(peor['queda']['exacto'], '$ 670,00')
        # El 11/01 sale el débito: entraron 18 de los 28 cobros.
        self.assertEqual((ahora['justo']['exacto'], ahora['justo']['fecha']), ('$ 570,00', date(2027, 1, 11)))
        for texto in ('Si se sigue vendiendo', 'Estimado', 'no resta la mercadería que habría que reponer', 'en promedio, un 0%', '2,00 veces la publicidad'):
            self.assertContains(r, texto)

    def test_se_suma_al_caso_mercado_pago_demora_mas(self):
        mp = self.cobrar_parejo()
        self.saldo(mp, HOY, 1000)
        ahora, _ = self.caja('mp').context['nuevas']['columnas']
        self.assertEqual(ahora['nuevas']['exacto'], '$ 210,00')

    def test_caja_sin_historia_lo_dice(self):
        self.saldo(self.cuenta(), HOY, 1)
        r = self.caja()
        self.assertContains(r, 'Todavía no hay ventas para estimar.')
        self.assertNotContains(r, 'Cuánto acierta')

    def test_cierre_del_mes(self):
        for n in range(0, 151):
            self.venta(self.en(-n), 10)
        r = self.client.get('/c/a/mes/?mes=2026-12')
        c = r.context['cierre']
        # 22 días ya vendidos y 9 por delante.
        self.assertEqual((c['dias'], c['ahora']['suma']['exacto'], c['ahora']['cierra']['exacto'], c['peor']['cierra']['exacto']),
                         (9, '$ 90,00', '$ 310,00', '$ 310,00'))
        self.assertContains(r, 'Cómo cerraría el mes')
        self.assertNotContains(self.client.get('/c/a/mes/?mes=2026-11'), 'Cómo cerraría el mes')

    def test_cierre_no_estima_con_un_canal_parado(self):
        for n in range(1, 160):
            self.venta(self.en(-n), 100, canal='tiendanube', estado='paid')
        self.venta(self.en(-20), 100)
        self.importado('tn_ordenes.csv')
        self.importado('ml_ventas.csv', fin=datetime(2026, 12, 10, 8, tzinfo=ZONA))
        self.assertEqual(cierre_del_mes(self.a, HOY, Decimal(1000)), dict(motivo='No se estima: las ventas de Mercado Libre llegan hasta el 10/12/2026.'))
        self.importado('ml_ventas.csv')
        self.assertEqual(cierre_del_mes(self.a, HOY, Decimal(1000))['motivo'], '')

    def test_pocas_consultas(self):
        mp = self.cobrar_parejo()
        self.anuncios_y_debitos(mp)
        with self.assertNumQueries(1):
            cobros(self.a, HOY)
        with self.assertNumQueries(3):   # Publicidad, débitos y si ya está cargado.
            descuento_mensual(self.a, HOY, self.en(30))


# Heredar trae las pruebas de Caja: acá solo hacen falta sus ayudas.
for nombre in [n for n in dir(Base) if n.startswith('test_') and n not in EstimacionPrueba.__dict__]:
    setattr(EstimacionPrueba, nombre, None)
del Base
