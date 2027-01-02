"""La excepción a TRUNCATE existe sólo durante la limpieza de las pruebas.

Cada pedido de una prueba se atiende con el usuario limitado de la base, como en el servidor: lo que le falte permiso para hacer, falla acá y no allá.
"""
import io
import os
import sys
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection, transaction
from django.db.backends.postgresql.operations import DatabaseOperations
from django.db.migrations.executor import MigrationExecutor
from django.test.client import ClientHandler
from django.test.runner import DiscoverRunner


# Con estas, una prueba podría escribir en el almacenamiento de verdad, avisar de verdad o usar una clave de verdad.
DE_VERDAD = ('FINAUTO_RESPALDO_', 'FINAUTO_CLAVE_RESPALDO', 'FINAUTO_DB_DESTINO_URL', 'FINAUTO_URL_LATIDO')
LIMITADO = 'finauto_pruebas'


def dar_permisos():
    with patch.object(sys, 'stdin', io.StringIO('clave-inventada-para-las-pruebas')):
        call_command('usuario_base', '--nombre', LIMITADO, '--cambiar-clave', stdout=io.StringIO())


def migrar_y_dar(original):
    def migrar(quien, *args, **kwargs):  # Una tabla que se borra y se vuelve a crear nace sin permisos: en el servidor los da «instalar».
        resultado = original(quien, *args, **kwargs)
        dar_permisos()
        return resultado
    return migrar


def atender_limitado(original):
    def atender(quien, pedido):
        try:
            with connection.cursor() as c:
                c.execute(f'SET ROLE {LIMITADO}')
        except Exception:
            pass  # Hay pruebas que apagan la base a propósito: que conteste la plataforma.
        try:
            return original(quien, pedido)
        finally:
            try:
                with connection.cursor() as c:
                    c.execute('RESET ROLE')
            except Exception:
                pass  # La base cortó el pedido por la mitad: al deshacerlo, vuelve solo.
    return atender


class Runner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        listas = super().setup_databases(**kwargs)
        if any(x[0].alias == 'default' for x in listas):
            dar_permisos()
        return listas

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

        with patch.object(DatabaseOperations, 'execute_sql_flush', limpiar), \
                patch.object(ClientHandler, '__call__', atender_limitado(ClientHandler.__call__)), patch.object(MigrationExecutor, 'migrate', migrar_y_dar(MigrationExecutor.migrate)):
            return super().run_suite(suite, **kwargs)
