"""Respaldos cifrados de toda la base, con un inventario para comprobar que se pueden recuperar.

El archivo se arma en partes. Cada parte va cifrada y lleva adentro el número del respaldo, su orden
y su tipo: si falta una, sobra una o cambian de lugar, se nota al abrirlo.
"""
import json
import os
import re
import struct
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

import embedded_postgres
import psycopg
from cryptography.fernet import Fernet, InvalidToken
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from psycopg import pq, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

MARCA = b'FINAUTO-RESPALDO-1\n'
PARTE = 4 * 1024 * 1024
# Tope al leer: un largo inventado en un archivo ajeno no debe ocupar toda la memoria.
PARTE_CIFRADA_MAXIMA = 2 * PARTE
INVENTARIO, DATOS, FINAL = b'I', b'D', b'F'
PROGRAMAS = Path(embedded_postgres.__file__).parent / 'pginstall' / 'bin'
# Desde la 18.7, Postgres anota en cada columna un número interno que las versiones anteriores rechazan. No es un dato: la base nueva pone el suyo.
NUMERO_INTERNO = re.compile(rb'ALTER TABLE ONLY .+ ALTER COLUMN .+ SET \(pg_attver=\d+\);\n')


class ErrorRespaldo(Exception):
    pass


@sensitive_variables()
def cifrador():
    valor = os.environ.get('FINAUTO_CLAVE_RESPALDO', '').strip()
    if not valor:
        raise ErrorRespaldo('Definí FINAUTO_CLAVE_RESPALDO para trabajar con respaldos.')
    # Si fueran la misma clave, quien abre un respaldo también leería los permisos de los bancos y tiendas.
    if valor in [v.strip() for v in os.environ.get('FINAUTO_CLAVES_CIFRADO', '').split(',')]:
        raise ErrorRespaldo('FINAUTO_CLAVE_RESPALDO tiene que ser distinta de FINAUTO_CLAVES_CIFRADO.')
    try:
        return Fernet(valor.encode('ascii'))
    except (ValueError, UnicodeError):
        raise ErrorRespaldo('FINAUTO_CLAVE_RESPALDO no es una clave válida.') from None


# --- El archivo -----------------------------------------------------------------------------

class Escritor:
    def __init__(self, archivo, llave):
        self.archivo, self.llave = archivo, llave
        self.numero, self.orden = uuid4().bytes, 0
        archivo.write(MARCA)

    def parte(self, tipo, contenido=b''):
        cifrada = self.llave.encrypt(tipo + self.numero + struct.pack('>Q', self.orden) + contenido)
        self.archivo.write(struct.pack('>I', len(cifrada)) + cifrada)
        self.orden += 1


def abrir(ruta):
    """Se abre una sola vez: así lo que se restaura es lo mismo que se comprobó, aunque alguien cambie el archivo por otro."""
    try:
        return open(ruta, 'rb')
    except OSError:
        raise ErrorRespaldo('No se pudo leer el archivo del respaldo.') from None


def partes(archivo, llave, numero=None):
    """Devuelve tipo y contenido de cada parte, desde el principio. Falla si el archivo no está entero y en orden,
    o si no es el respaldo de ese número."""
    try:
        archivo.seek(0)
        if archivo.read(len(MARCA)) != MARCA:
            raise ErrorRespaldo('El archivo no es un respaldo de Finauto.')
        orden, tipo = 0, None
        while cabecera := archivo.read(4):
            largo = struct.unpack('>I', cabecera)[0] if len(cabecera) == 4 else 0
            cifrada = archivo.read(largo) if 0 < largo <= PARTE_CIFRADA_MAXIMA else b''
            if tipo == FINAL or not cifrada or len(cifrada) != largo:
                raise ErrorRespaldo('El respaldo está cortado o alterado.')
            claro = llave.decrypt(cifrada)
            tipo, este, lugar = claro[:1], claro[1:17], struct.unpack('>Q', claro[17:25])[0]
            numero = numero or este
            if este != numero or lugar != orden or (tipo == INVENTARIO) != (orden == 0):
                raise ErrorRespaldo('El respaldo tiene partes cambiadas de lugar.')
            orden += 1
            yield tipo, (este if tipo == FINAL else claro[25:])
        if tipo != FINAL:
            raise ErrorRespaldo('El respaldo está cortado o alterado.')
    except InvalidToken:
        raise ErrorRespaldo('No se pudo abrir: la clave no corresponde o el archivo está alterado.') from None
    except OSError:
        raise ErrorRespaldo('No se pudo leer el archivo del respaldo.') from None


def revisar(archivo, llave):
    """Recorre todo el archivo antes de restaurar nada. Devuelve su inventario y su número."""
    inventario = numero = None
    for tipo, contenido in partes(archivo, llave):
        if tipo == INVENTARIO:
            inventario = json.loads(contenido)
        elif tipo == FINAL:
            numero = contenido
    return inventario, numero


# --- La base --------------------------------------------------------------------------------

def datos_conexion(parametros):
    """Se queda con lo que entiende Postgres; Django agrega opciones propias."""
    conocidos = {opcion.keyword.decode() for opcion in pq.Conninfo.get_defaults()}
    return {k: v for k, v in parametros.items() if k in conocidos and v not in (None, '')}


@sensitive_variables()
def programa(nombre, conexion, *argumentos, **opciones):
    # La contraseña va por el entorno: los argumentos de un programa los puede ver cualquiera en la máquina.
    conexion = dict(conexion)
    # Postgres tiene otras claves posibles (la del certificado, por ejemplo) que no se pueden pasar por el entorno.
    if any(conexion.get(o.keyword.decode()) for o in pq.Conninfo.get_defaults() if o.dispchar == b'*' and o.keyword != b'password'):
        raise ErrorRespaldo('La dirección de la base lleva una clave que quedaría a la vista. Usá solo usuario y contraseña.')
    entorno = {k: v for k, v in os.environ.items() if not k.startswith(('FINAUTO_', 'PG', 'DJANGO'))}
    clave = conexion.pop('password', None)
    if clave:
        entorno['PGPASSWORD'] = str(clave)
    # Lo que escriben estos programas puede incluir datos de una fila: no se muestra ni se guarda.
    return subprocess.Popen([str(PROGRAMAS / nombre), '--no-password', '--dbname', make_conninfo(**conexion), *argumentos],
                            env=entorno, stderr=subprocess.DEVNULL, **opciones)


def codigo(error):
    # El código dice qué tipo de falla fue; el texto de Postgres puede traer datos y no se muestra.
    return f' (código {error.sqlstate} de Postgres)' if error.sqlstate else ''


def tablas(c):
    return c.execute("SELECT schemaname, tablename FROM pg_tables WHERE schemaname NOT IN "
                     "('pg_catalog', 'information_schema') ORDER BY 1, 2").fetchall()


def objetos(c):
    """Todo lo que hay en la base además de lo propio de Postgres: tablas, vistas, contadores, funciones y tipos."""
    propio = "n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_%'"
    return {f[0] for f in c.execute(
        f"SELECT n.nspname || '.' || r.relname FROM pg_class r JOIN pg_namespace n ON n.oid=r.relnamespace WHERE {propio} UNION "
        f"SELECT n.nspname || '.' || p.proname || '()' FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE {propio} UNION "
        f"SELECT n.nspname || '.' || t.typname FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace WHERE {propio} UNION "
        f"SELECT n.nspname FROM pg_namespace n WHERE {propio} AND n.nspname <> 'public'").fetchall()}


def contadores(c):
    """El próximo número de cada contador automático."""
    resultado = {}
    for esquema, nombre in c.execute("SELECT schemaname, sequencename FROM pg_sequences ORDER BY 1, 2").fetchall():
        ultimo, usado = c.execute(sql.SQL('SELECT last_value, is_called FROM {}').format(sql.Identifier(esquema, nombre))).fetchone()
        resultado[f'{esquema}.{nombre}'] = ultimo + usado
    return resultado


def inventariar(c):
    """Cuántas filas tiene cada tabla, una huella de su contenido y qué reglas la protegen."""
    # El texto de una fecha depende de estos ajustes: los fijamos para que la huella sea comparable.
    for ajuste in ("TimeZone = 'UTC'", "DateStyle = 'ISO, YMD'", "IntervalStyle = 'postgres'",
                   "bytea_output = 'hex'", 'extra_float_digits = 1'):
        c.execute('SET LOCAL ' + ajuste)
    contenido = {}
    for esquema, tabla in tablas(c):
        cantidad, huella = c.execute(sql.SQL(
            'SELECT count(*), coalesce(sum(hashtextextended(t::text, 0)), 0)::text FROM {} t'
        ).format(sql.Identifier(esquema, tabla))).fetchone()
        contenido[f'{esquema}.{tabla}'] = [cantidad, huella]
    propio = "n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_%'"
    consultas = {
        'protecciones': f"SELECT r.relname || '.' || t.tgname || '.' || t.tgenabled::text FROM pg_trigger t "
                        f"JOIN pg_class r ON r.oid=t.tgrelid JOIN pg_namespace n ON n.oid=r.relnamespace "
                        f"WHERE NOT t.tgisinternal AND {propio}",
        'reglas': f"SELECT coalesce(r.relname, '') || '.' || k.conname || '.' || k.convalidated FROM pg_constraint k "
                  f"LEFT JOIN pg_class r ON r.oid=k.conrelid JOIN pg_namespace n ON n.oid=k.connamespace WHERE {propio}",
        'indices': f"SELECT r.relname FROM pg_class r JOIN pg_namespace n ON n.oid=r.relnamespace "
                   f"WHERE r.relkind='i' AND {propio}",
        'funciones': f"SELECT p.proname || '.' || md5(p.prosrc) FROM pg_proc p "
                     f"JOIN pg_namespace n ON n.oid=p.pronamespace WHERE {propio}",
    }
    return dict(tablas=contenido, contadores=contadores(c), **{nombre: sorted(f[0] for f in c.execute(consulta).fetchall())
                                     for nombre, consulta in consultas.items()})


def comparar(esperado, encontrado):
    """Diferencias en palabras, con nombres de tablas y sin valores."""
    diferencias = []
    for tabla in sorted(set(esperado['tablas']) | set(encontrado['tablas'])):
        antes, ahora = esperado['tablas'].get(tabla), encontrado['tablas'].get(tabla)
        if antes is None or ahora is None:
            diferencias.append(f"{tabla}: {'sobra' if antes is None else 'falta'} la tabla")
        elif antes[0] != ahora[0]:
            diferencias.append(f'{tabla}: tenía {antes[0]} filas y hay {ahora[0]}')
        elif antes[1] != ahora[1]:
            diferencias.append(f'{tabla}: misma cantidad de filas, distinto contenido')
    for grupo in ('protecciones', 'reglas', 'indices', 'funciones'):
        for nombre in sorted(set(esperado[grupo]) ^ set(encontrado[grupo])):
            diferencias.append(f"{grupo}: {'falta' if nombre in esperado[grupo] else 'sobra'} {nombre}")
    # Un contador puede haber avanzado mientras se copiaba. Si quedó atrás, el próximo registro chocaría con uno viejo.
    for nombre, antes in sorted(esperado.get('contadores', {}).items()):
        if encontrado['contadores'].get(nombre, 0) < antes:
            diferencias.append(f'contadores: {nombre} quedó atrasado o falta')
    return diferencias


# --- Crear, probar y restaurar --------------------------------------------------------------

def carpeta_privada(carpeta):
    ruta = Path(carpeta).expanduser().absolute()
    for camino in (ruta, ruta.resolve()):
        if any((padre / '.git').exists() for padre in (camino, *camino.parents)):
            raise ErrorRespaldo('No se guardan respaldos dentro de un repositorio git.')
    if not ruta.is_dir():
        raise ErrorRespaldo('La carpeta de destino no existe.')
    return ruta


@sensitive_variables()
def crear(parametros, carpeta):
    llave, ruta = cifrador(), carpeta_privada(carpeta)
    conexion = datos_conexion(parametros)
    ahora = timezone.localtime()
    final = ruta / f'finauto_{ahora:%Y-%m-%d_%H%M%S}.respaldo'
    parcial = ruta / f'.{final.name}.{uuid4().hex}.parcial'
    proceso = None
    try:
        with open(os.open(parcial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as archivo, \
                psycopg.connect(**conexion) as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            if c.info.server_version // 10000 > version_programas():
                raise ErrorRespaldo('La base es más nueva que los programas de respaldo: hay que actualizarlos.')
            # El inventario y la copia miran la misma foto, aunque justo entren datos nuevos.
            foto = c.execute('SELECT pg_export_snapshot()').fetchone()[0]
            inventario = dict(inventariar(c), creado=ahora.isoformat())
            escritor = Escritor(archivo, llave)
            escritor.parte(INVENTARIO, json.dumps(inventario).encode())
            proceso = programa('pg_dump', conexion, '--format=custom', '--no-owner', '--no-privileges',
                               f'--snapshot={foto}', stdout=subprocess.PIPE)
            while bloque := proceso.stdout.read(PARTE):
                escritor.parte(DATOS, bloque)
            if proceso.wait():
                raise ErrorRespaldo('Postgres no pudo completar la copia. No se guardó ningún respaldo.')
            escritor.parte(FINAL)
            archivo.flush()
            os.fsync(archivo.fileno())
        # Un enlace falla si el nombre ya existe: nunca pisa un respaldo anterior.
        os.link(parcial, final)
        return final, inventario
    except psycopg.Error as error:
        raise ErrorRespaldo('No se pudo leer la base%s. No se guardó ningún respaldo.' % codigo(error)) from None
    except OSError:
        raise ErrorRespaldo('No se pudo escribir el respaldo en esa carpeta.') from None
    finally:
        if proceso:
            cerrar(proceso)
        parcial.unlink(missing_ok=True)


def version_programas():
    salida = subprocess.run([str(PROGRAMAS / 'pg_dump'), '--version'], capture_output=True, text=True, check=True).stdout
    return int(salida.split()[-1].split('.')[0])


def cerrar(proceso):
    if proceso.poll() is None:
        proceso.kill()
    proceso.wait()
    for canal in (proceso.stdin, proceso.stdout):
        if canal:
            try:
                canal.close()
            except OSError:
                pass


@sensitive_variables()
def restaurar(ruta, conexion):
    """Solo sobre una base vacía. Devuelve el inventario y las diferencias; si hay alguna, la base vuelve a quedar vacía."""
    llave = cifrador()
    with abrir(ruta) as archivo:
        # Se comprueba el archivo entero antes de escribir una sola fila.
        inventario, numero = revisar(archivo, llave)
        return inventario, volcar(archivo, llave, numero, inventario, datos_conexion(conexion))


def sin_numeros_internos(renglones):
    """Saca los números internos de las columnas, sin mirar ni tocar las filas: adentro de una tabla puede haber cualquier texto."""
    en_filas = False
    for renglon in renglones:
        if en_filas:
            en_filas = renglon != b'\\.\n'
        elif NUMERO_INTERNO.fullmatch(renglon):
            continue
        else:
            en_filas = renglon.startswith(b'COPY ') and renglon.endswith(b' FROM stdin;\n')
        yield renglon


@sensitive_variables()
def pasar(archivo, llave, numero, conexion):
    """Vuelca el respaldo en la base. Entra todo o nada: si algo falla, la base de destino queda vacía."""
    fallas = []
    lector = subprocess.Popen([str(PROGRAMAS / 'pg_restore'), '--no-owner', '--no-privileges', '--file=-'],
                              env={k: v for k, v in os.environ.items() if not k.startswith(('FINAUTO_', 'PG', 'DJANGO'))},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    base = None

    @sensitive_variables()
    def alimentar():
        try:
            for tipo, contenido in partes(archivo, llave, numero):
                if tipo == DATOS:
                    lector.stdin.write(contenido)
        except BrokenPipeError:
            pass  # El programa ya cortó; el motivo lo da su resultado.
        except Exception as error:
            fallas.append(error)
            lector.kill()  # Lo que falta del archivo no puede pasar por un final.
        finally:
            try:
                lector.stdin.close()
            except OSError:
                pass

    hilo = Thread(target=alimentar, daemon=True)
    try:
        base = programa('psql', conexion, '--no-psqlrc', '--quiet', '--set=ON_ERROR_STOP=1', '--file=-',
                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        hilo.start()
        try:
            # La orden de guardar va aparte y al final, con la lectura completa: si este programa muere antes, la base descarta todo.
            base.stdin.write(b'BEGIN;\n')
            for renglon in sin_numeros_internos(lector.stdout):
                base.stdin.write(renglon)
            hilo.join()
            if fallas:
                raise fallas[0]
            if lector.wait():
                return False
            base.stdin.write(b'COMMIT;\n')
            base.stdin.close()
        except BrokenPipeError:
            return False
        return base.wait() == 0
    finally:
        if base:
            cerrar(base)
        if lector.poll() is None:
            lector.kill()
        if hilo.ident:
            hilo.join()
        cerrar(lector)


@sensitive_variables()
def volcar(archivo, llave, numero, inventario, conexion):
    try:
        with psycopg.connect(**conexion) as c:
            if objetos(c):
                raise ErrorRespaldo('La base de destino no está vacía. No se modificó nada.')
        if not pasar(archivo, llave, numero, conexion):
            raise ErrorRespaldo('Postgres no pudo restaurar el respaldo. La base de destino quedó sin datos.')
        with psycopg.connect(**conexion) as c:
            encontrado = inventariar(c)
            diferencias = comparar(inventario, encontrado)
            # Lo que acabamos de poner no sirve: se saca, para que nadie lo use por error. Si aparecieron tablas
            # que no son del respaldo, alguien más está usando esa base y no se borra nada.
            if diferencias and not set(encontrado['tablas']) - set(inventario['tablas']):
                c.execute('DROP SCHEMA public CASCADE')
                c.execute('CREATE SCHEMA public')
            elif diferencias:
                diferencias.append('La base de destino tiene tablas ajenas al respaldo: no se borró nada, hay que revisarla')
            return diferencias
    except psycopg.Error as error:
        raise ErrorRespaldo('No se pudo trabajar con la base de destino%s.' % codigo(error)) from None


@contextmanager
def postgres_descartable():
    with TemporaryDirectory(prefix='finauto-respaldo-') as carpeta:
        servidor = embedded_postgres.get_server(Path(carpeta) / 'pg', cleanup_mode='delete')
        try:
            info = servidor.get_postmaster_info()
            yield dict(host=str(info.socket_dir), port=info.port, user='postgres', dbname='postgres')
        finally:
            servidor.cleanup()


def probar(ruta):
    # Otro Postgres, otra carpeta: la base en uso ni se entera.
    with abrir(ruta) as archivo:
        revisar(archivo, cifrador())
    with postgres_descartable() as conexion:
        return restaurar(ruta, conexion)


@sensitive_variables()
def conexion_destino():
    url = os.environ.get('FINAUTO_DB_DESTINO_URL', '')
    try:
        if url.startswith(('postgres://', 'postgresql://')) and (datos := conninfo_to_dict(url)).get('dbname'):
            return datos
    except psycopg.ProgrammingError:
        pass
    raise ErrorRespaldo('Definí FINAUTO_DB_DESTINO_URL con la dirección completa de una base vacía.')
