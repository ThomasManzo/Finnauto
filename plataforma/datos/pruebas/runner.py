"""La excepción a TRUNCATE existe sólo durante la limpieza de las pruebas."""
import os
from unittest.mock import patch

from django.db import transaction
from django.db.backends.postgresql.operations import DatabaseOperations
from django.test.runner import DiscoverRunner


# Con estas, una prueba podría escribir en el almacenamiento de verdad, avisar de verdad o usar una clave de verdad.
DE_VERDAD = ('FINAUTO_RESPALDO_', 'FINAUTO_CLAVE_RESPALDO', 'FINAUTO_DB_DESTINO_URL', 'FINAUTO_URL_LATIDO')


class Runner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        for nombre in [n for n in os.environ if n.startswith(DE_VERDAD)]:
            del os.environ[nombre]
        super().setup_test_environment(**kwargs)

    def run_suite(self, suite, **kwargs):
        original = DatabaseOperations.execute_sql_flush

        def limpiar(ops, sql_list):
            conexion = ops.connection
            if not conexion.settings_dict['NAME'].startswith('test_'):
                raise RuntimeError('La limpieza especial sólo sirve para una base test_.')
            with transaction.atomic(using=conexion.alias), conexion.cursor() as cursor:
                # Además del nombre configurado, miramos a qué base estamos conectados de verdad.
                cursor.execute('SELECT current_database()')
                if not cursor.fetchone()[0].startswith('test_'):
                    raise RuntimeError('La limpieza especial sólo sirve para una base test_.')
                cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='acceso_no_truncate')")
                protegido = cursor.fetchone()[0]
                if protegido:
                    cursor.execute('ALTER TABLE datos_registroacceso DISABLE TRIGGER acceso_no_truncate')
                original(ops, sql_list)
                if protegido:
                    cursor.execute('ALTER TABLE datos_registroacceso ENABLE TRIGGER acceso_no_truncate')

        with patch.object(DatabaseOperations, 'execute_sql_flush', limpiar):
            return super().run_suite(suite, **kwargs)
