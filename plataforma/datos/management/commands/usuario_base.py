import getpass
import re
import sys
import warnings

import psycopg
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.views.decorators.debug import sensitive_variables
from psycopg import sql

# Se agregan filas y se leen; nunca se corrigen ni se borran.
SOLO_AGREGAR = ('datos_original', 'datos_cambio', 'datos_registroacceso')
SOLO_LEER = ('django_migrations', 'django_content_type', 'auth_permission')
# Lo único que la plataforma borra de verdad. Lo demás se da de baja con su historial. Si algo nuevo tiene que borrarse, se suma acá.
# Los borradores de archivos y extractos, y lo que se descartó del mail, se sacan solos al rato.
BORRABLES = ('datos_ventaitem', 'datos_aviso', 'datos_guardado', 'datos_secreto', 'datos_membresia', 'django_session', 'datos_adjunto', 'datos_extracto', 'datos_recibida')
PERMISOS = ('SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER')
POR_COLUMNA = ('SELECT', 'INSERT', 'UPDATE', 'REFERENCES')


def permisos(tabla):
    """Los que corresponden a cada tabla."""
    if tabla in SOLO_LEER:
        return {'SELECT'}
    return {'SELECT', 'INSERT'} | (set() if tabla in SOLO_AGREGAR else {'UPDATE'}) | ({'DELETE'} if tabla in BORRABLES else set())


class Command(BaseCommand):
    help = ('Crea o ajusta el usuario de Postgres con el que trabaja la plataforma: no puede vaciar tablas, cambiar su estructura '
            'ni tocar el historial. Correrlo con el usuario dueño, y de nuevo después de cada migración.')

    stealth_options = ('clave',)  # Solo desde el programa: no es una opción de la consola.

    def add_arguments(self, parser):
        parser.add_argument('--nombre', required=True)
        parser.add_argument('--cambiar-clave', action='store_true')

    @sensitive_variables()
    def handle(self, nombre, cambiar_clave, clave=None, **opciones):
        # `clave` llega solo desde «instalar»: por la consola se pide, para que no quede escrita en ningún lado.
        if not re.fullmatch(r'[a-z][a-z0-9_]{2,40}', nombre):
            raise CommandError('Usá un nombre en minúsculas, con letras, números y guion bajo.')
        with connection.cursor() as c:
            # También cuenta lo que puede hacer a través de otro usuario, y ser dueño de algo: el dueño hace lo que quiere con lo suyo.
            c.execute('''SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR rolname = current_user
                         OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)
                         OR EXISTS (SELECT 1 FROM pg_shdepend WHERE refclassid = 'pg_authid'::regclass AND refobjid = r.oid AND deptype = 'o')
                         FROM pg_roles r WHERE rolname = %s''', [nombre])
            fila = c.fetchone()
        if fila and fila[0]:
            raise CommandError('Ese usuario ya existe y tiene más permisos de los que corresponden. Usá otro nombre.')
        if not clave and (not fila or cambiar_clave):
            clave = self.pedir_clave()
        try:
            with transaction.atomic(), connection.cursor() as c:
                self.ajustar(c, nombre, clave, nuevo=not fila)
        except CommandError:
            raise
        except Exception as error:
            causa = error.__cause__ if isinstance(error.__cause__, psycopg.Error) else None
            raise CommandError(f"Postgres no lo permitió{f' (código {causa.sqlstate})' if causa else ''}. No se cambió nada.") from None
        self.stdout.write('Usuario listo. Probalo en FINAUTO_DB_URL; las migraciones siguen yendo con el usuario dueño.')

    @staticmethod
    @sensitive_variables()
    def pedir_clave():
        if sys.stdin.isatty():
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                try:
                    clave = getpass.getpass('Contraseña del usuario de la base (no se ve): ')
                except getpass.GetPassWarning:
                    raise CommandError('Esta terminal no puede ocultar lo que se escribe: no se cambió nada.') from None
        else:
            clave = sys.stdin.readline().rstrip('\r\n')
        if len(clave) < 20:
            raise CommandError('Usá una contraseña de al menos 20 caracteres, generada por un programa.')
        return clave

    @staticmethod
    @sensitive_variables()
    def ajustar(c, nombre, clave, nuevo):
        rol = sql.Identifier(nombre)
        if nuevo:
            c.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT').format(rol))
        if clave:
            # Va ya cifrada: si Postgres anota el pedido en su registro, no queda la contraseña.
            cifrada = c.connection.pgconn.encrypt_password(clave.encode(), nombre.encode(), b'scram-sha-256').decode()
            c.execute(sql.SQL('ALTER ROLE {} PASSWORD {}').format(rol, sql.Literal(cifrada)))
        esquema = sql.SQL('SCHEMA public')
        c.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM {}').format(sql.Identifier(connection.settings_dict['NAME']), rol))
        c.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(connection.settings_dict['NAME']), rol))
        c.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
        # Se saca todo y se vuelve a dar: una tabla que cambió de regla no se queda con permisos viejos.
        for cosas in ('ALL TABLES IN ', 'ALL SEQUENCES IN ', ''):
            c.execute(sql.SQL('REVOKE ALL ON ' + cosas + '{} FROM {}').format(esquema, rol))
        c.execute(sql.SQL('GRANT USAGE ON {} TO {}').format(esquema, rol))
        c.execute(sql.SQL('GRANT USAGE, SELECT ON ALL SEQUENCES IN {} TO {}').format(esquema, rol))
        c.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        de_mas = []
        for tabla, in c.fetchall():
            c.execute(sql.SQL('GRANT ' + ', '.join(sorted(permisos(tabla))) + ' ON {} TO {}').format(sql.Identifier('public', tabla), rol))
            # Se mira lo que puede hacer de verdad: un permiso dado a todos los usuarios también le llega.
            c.execute('SELECT p FROM unnest(%s::text[]) p WHERE has_table_privilege(%s, format(%s, %s::text), p)',
                      [list(PERMISOS), nombre, 'public.%I', tabla])
            de_mas += [f'{tabla} ({p})' for p, in c.fetchall() if p not in permisos(tabla)]
            # Un permiso sobre una sola columna no figura en la tabla: se mira aparte.
            c.execute('SELECT p FROM unnest(%s::text[]) p WHERE has_any_column_privilege(%s, format(%s, %s::text), p) AND NOT has_table_privilege(%s, format(%s, %s::text), p)',
                      [list(POR_COLUMNA), nombre, 'public.%I', tabla, nombre, 'public.%I', tabla])
            de_mas += [f'{tabla} ({p} en una columna)' for p, in c.fetchall() if p not in permisos(tabla)]
        if de_mas:
            raise CommandError('Ese usuario podría hacer de más en: ' + ', '.join(de_mas) + '. Hay un permiso dado a todos los usuarios de la base. No se cambió nada.')
