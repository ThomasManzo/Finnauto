from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class MigracionIntegridadPrueba(TransactionTestCase):
    anterior = [('datos', '0004_movimiento_orden_origen_flexmensual_parametrocliente_and_more')]
    actual = [('datos', '0009_inmutabilidad_postgres')]

    def setUp(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(self.anterior)
        self.apps = ejecutor.loader.project_state(self.anterior).apps

    def tearDown(self):
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(ejecutor.loader.graph.leaf_nodes())
        super().tearDown()

    def cotizacion(self):
        return self.apps.get_model('datos', 'Cotizacion').objects.create(
            origen='dolar.csv', fecha='2026-11-01', tipo='oficial', moneda='ARS',
            moneda_base='USD', compra=10, venta=11, fuente='Ejemplo')

    def test_copia_serie_a_cada_cliente_importador(self):
        Cliente = self.apps.get_model('datos', 'Cliente')
        Corrida = self.apps.get_model('datos', 'Corrida')
        for codigo in ('ejemplo-a', 'ejemplo-b'):
            cliente = Cliente.objects.create(codigo=codigo, nombre='Ejemplo')
            Corrida.objects.create(cliente=cliente, fuente='dolar.csv', estado='parcial', repetidas=1,
                                   inicio=timezone.now(), fin=timezone.now())
        fallido = Cliente.objects.create(codigo='fallido', nombre='Ejemplo')
        Corrida.objects.create(cliente=fallido, fuente='dolar.csv', estado='fallo',
                               inicio=timezone.now(), fin=timezone.now())
        self.cotizacion()
        MigrationExecutor(connection).migrate(self.actual)
        from datos.models import Cotizacion
        self.assertEqual(Cotizacion.objects.count(), 2)
        self.assertEqual(Cotizacion.objects.values('cliente').distinct().count(), 2)

    def test_huerfana_frena_sin_borrar(self):
        original = self.cotizacion()
        with self.assertRaisesMessage(RuntimeError, 'sin cliente importador'):
            MigrationExecutor(connection).migrate(self.actual)
        self.assertTrue(self.apps.get_model('datos', 'Cotizacion').objects.filter(pk=original.pk).exists())
        cliente = self.apps.get_model('datos', 'Cliente').objects.create(codigo='ejemplo', nombre='Ejemplo')
        self.apps.get_model('datos', 'Corrida').objects.create(cliente=cliente, fuente='dolar.csv', estado='parcial', repetidas=1,
                                                            inicio=timezone.now(), fin=timezone.now())
