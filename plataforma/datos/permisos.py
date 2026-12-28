"""El permiso de cada cliente en Mercado Libre, Mercado Pago y Tiendanube, cifrado en la base.

Los de Mercado Libre y Mercado Pago se renuevan con una llave que sirve una sola vez: al usarla llega otra. Por eso renueva
un solo lugar, de a uno por vez, y la nueva se guarda antes de usarla. Si se pierde, el cliente tiene que autorizar de nuevo.
"""
import hashlib
import json
import math
import os
import secrets as azar
import time
import urllib.parse
import urllib.request
from pathlib import Path

from django.db import DatabaseError, connection, transaction
from django.views.decorators.debug import sensitive_variables

from .auditoria import registrar
from .bajadas import Fallo, candado_de
from . import memoria
from .conectores import PERMISOS, usar_ingestas
from .models import Cliente, Secreto
from .secretos import ErrorSecreto, bloquear_secretos, borrar_secreto, claves, descifrar_texto, guardar_secreto, leer_secreto

usar_ingestas()
from ingestas import meli_oauth as oauth, tiendanube as tn  # noqa: E402

RENOVABLES = tuple(oauth.FUENTES)
FUENTES = (*RENOVABLES, 'tiendanube')
NOMBRES = {'mercadolibre': 'Mercado Libre', 'mercadopago': 'Mercado Pago', 'tiendanube': 'Tiendanube'}
# Tiene que alcanzar para la bajada más larga: el proceso que consulta no puede renovar.
MARGEN = 60 * 60
ESPERA = 60
GUARDADOS = 9  # Con las esperas entre uno y otro, unos cuatro minutos.
# Si la base no vuelve, la llave nueva espera acá, cifrada, hasta el próximo intento.
RESCATE = Path.home() / 'finauto-plataforma' / 'rescate'


def nombre_secreto(fuente):
    return fuente + '-permiso'


@sensitive_variables()
def aplicacion(fuente):
    try:
        dato = json.loads(leer_secreto(None, fuente + '-aplicacion'))
        return dato['numero'], dato['clave']
    except (ErrorSecreto, ValueError, KeyError, TypeError):
        raise Fallo(f'Falta cargar la aplicación de {NOMBRES[fuente]} de la plataforma.') from None


@sensitive_variables()
def guardar_aplicacion(fuente, numero, clave):
    if fuente not in RENOVABLES or not numero.strip().isdigit() or not clave.strip():
        raise Fallo('El número de aplicación tiene que ser numérico y la clave no puede estar vacía.')
    guardar_secreto(None, fuente + '-aplicacion', json.dumps(dict(numero=numero.strip(), clave=clave.strip())))


@sensitive_variables()
def leer(cliente, fuente):
    if not Secreto.objects.filter(cliente=cliente, nombre=nombre_secreto(fuente)).exists():
        return None
    try:
        return json.loads(leer_secreto(cliente, nombre_secreto(fuente)))
    except (ErrorSecreto, ValueError):
        raise Fallo(f'No se pudo leer el permiso de {NOMBRES[fuente]}: revisar la clave de cifrado.') from None


class Superado(Exception):
    """Mientras tanto guardaron un permiso más nuevo."""


@sensitive_variables()
def huella(dato):
    llave = (dato or {}).get('refresh_token') or ''
    return hashlib.sha256(llave.encode()).hexdigest()


@sensitive_variables()
def guardar(cliente, fuente, dato, *, anterior=None, comprobar=None):
    """Con 'anterior', solo reemplaza a ese permiso: un reintento demorado no pisa a uno más nuevo."""
    # Durable: se niega a correr adentro de otra operación, que al deshacerse se llevaría la única llave que sirve.
    with transaction.atomic(durable=True):
        # Todos esperan acá: nadie más guarda un permiso entre la comprobación y el guardado.
        bloquear_secretos()
        if anterior is not None and huella(leer(cliente, fuente)) != anterior:
            raise Superado()
        if comprobar:
            comprobar()
        guardar_secreto(cliente, nombre_secreto(fuente), json.dumps(dato))


def lugar_de_rescate(cliente, fuente):
    base = connection.settings_dict
    donde = hashlib.sha256(f"{base['HOST']} {base['PORT']} {base['NAME']}".encode()).hexdigest()[:12]
    return RESCATE / f'{donde}-{cliente.pk}-{fuente}'


@sensitive_variables()
def rescatar(cliente, fuente, dato, anterior):
    """Deja la llave nueva cifrada en este equipo. Si tampoco se puede, queda solo la espera por la base."""
    try:
        cifrado = claves()[0].encrypt(json.dumps(dict(dato=dato, anterior=anterior)).encode())
        RESCATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        ruta = lugar_de_rescate(cliente, fuente)
        provisorio = ruta.with_name(ruta.name + '.parte')
        with open(os.open(provisorio, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as archivo:
            archivo.write(cifrado)
        os.replace(provisorio, ruta)
        return True
    except (OSError, ErrorSecreto):
        return False


@sensitive_variables()
def recuperar(cliente, fuente):
    """Si la vez pasada no se pudo guardar la llave nueva, se guarda ahora."""
    ruta = lugar_de_rescate(cliente, fuente)
    if not ruta.exists():
        return
    try:
        esperando = json.loads(descifrar_texto(ruta.read_bytes()))
        guardar(cliente, fuente, esperando['dato'], anterior=esperando['anterior'])
    except Superado:
        pass  # Ya autorizaron de nuevo: la que esperaba no sirve más.
    except (OSError, DatabaseError, ErrorSecreto):
        raise Fallo(f'No se pudo recuperar el permiso de {NOMBRES[fuente]} que estaba esperando; se vuelve a intentar.') from None
    ruta.unlink(missing_ok=True)


@sensitive_variables()
def canjear(fuente, **parametros):
    """Habla con Mercado Libre o Mercado Pago. Nunca se repite solo: el código o la llave pueden haberse gastado."""
    numero, clave = aplicacion(fuente)
    config = oauth.FUENTES[fuente]
    parametros.update(client_id=numero, client_secret=clave)
    es_json = config['formato'] == 'json'
    pedido = urllib.request.Request(
        config['token'], data=(json.dumps(parametros) if es_json else urllib.parse.urlencode(parametros)).encode(),
        headers={'Content-Type': 'application/json' if es_json else 'application/x-www-form-urlencoded', 'Accept': 'application/json'})
    try:
        r = oauth._pedir(pedido, [clave, parametros.get('code'), parametros.get('refresh_token')])
    except oauth.ErrorAutorizacion as error:
        raise Fallo(f'{NOMBRES[fuente]}: {error.motivo}.') from None
    try:
        duracion = float(r['expires_in'])
        if not (math.isfinite(duracion) and duracion > 0 and all(isinstance(r[c], str) and r[c] for c in ('access_token', 'refresh_token'))):
            raise ValueError()
        return dict(access_token=r['access_token'], refresh_token=r['refresh_token'], user_id=str(r['user_id']),
                    scope=str(r.get('scope', '')), vence=time.time() + duracion - 60)
    except (KeyError, TypeError, ValueError):
        raise Fallo(f'{NOMBRES[fuente]} contestó algo incompleto: hay que mandar el link de nuevo.') from None


@sensitive_variables()
def nombre_de_la_cuenta(fuente, llave):
    """Cómo se llama en Mercado Libre, para que la persona vea con cuál entró. Si no contesta, se sigue con el número."""
    pedido = urllib.request.Request(oauth.FUENTES[fuente]['usuario'], headers={'Authorization': 'Bearer ' + llave, 'Accept': 'application/json'})
    try:
        return str(oauth._pedir(pedido, [llave]).get('nickname') or '')[:80]
    except (oauth.ErrorAutorizacion, AttributeError):
        return ''


@sensitive_variables()
def guardar_insistiendo(cliente, fuente, dato, *, anterior=None, comprobar=None):
    """La llave anterior ya se gastó: vale la pena esperar a que la base vuelva."""
    a_salvo = False
    for intento in range(GUARDADOS):
        try:
            guardar(cliente, fuente, dato, anterior=anterior, comprobar=comprobar)
            if a_salvo:
                lugar_de_rescate(cliente, fuente).unlink(missing_ok=True)
            return dato
        except (DatabaseError, ErrorSecreto):
            # Una autorización nueva se puede repetir con otro link; una renovación, no.
            a_salvo = a_salvo or (anterior is not None and rescatar(cliente, fuente, dato, anterior))
            if intento == GUARDADOS - 1:
                if a_salvo:
                    raise Fallo(f'La base no responde. El permiso nuevo de {NOMBRES[fuente]} quedó a salvo y se guarda en el próximo intento.') from None
                raise Fallo(f'No se pudo guardar el permiso nuevo de {NOMBRES[fuente]}: hay que mandar el link de nuevo.') from None
            connection.close_if_unusable_or_obsolete()
            time.sleep(2 ** intento)


def con_turno(cliente, fuente, hacer):
    with candado_de(f'permiso:{cliente.pk}:{fuente}', ESPERA) as tomado:
        if not tomado:
            raise Fallo(f'Otro programa está usando el permiso de {NOMBRES[fuente]}; se vuelve a intentar.')
        return hacer()


@sensitive_variables()
def vigente(cliente, fuente):
    """El permiso para trabajar ahora, renovado si le queda poco."""
    def hacer():
        if fuente in RENOVABLES:
            recuperar(cliente, fuente)
        dato = leer(cliente, fuente)
        if dato is None:
            raise Fallo(f'Falta autorizar {NOMBRES[fuente]}.')
        if fuente not in RENOVABLES or dato['vence'] - time.time() >= MARGEN:
            return dato
        # Antes de gastar la llave comprobamos que se puede escribir y cifrar: es el mismo camino que va a usar la nueva.
        try:
            guardar(cliente, fuente, dato, anterior=huella(dato))
        except (DatabaseError, ErrorSecreto):
            raise Fallo('No se puede guardar en la base; el permiso no se renovó para no perderlo.') from None
        nuevo = canjear(fuente, grant_type='refresh_token', refresh_token=dato['refresh_token'])
        nuevo['nombre'] = dato.get('nombre', '')
        try:
            return guardar_insistiendo(cliente, fuente, nuevo, anterior=huella(dato))
        except Superado:
            return leer(cliente, fuente)
    return con_turno(cliente, fuente, hacer)


@sensitive_variables()
def vencer(cliente, fuente, usado):
    """Lo rechazaron aunque por fecha servía: la próxima vez se renueva antes de usarlo. Si ya hay otro, no se toca."""
    if fuente in RENOVABLES:
        def hacer():
            dato = leer(cliente, fuente)
            if dato and dato['access_token'] == usado:
                guardar(cliente, fuente, dict(dato, vence=0), anterior=huella(dato))
        con_turno(cliente, fuente, hacer)


@sensitive_variables()
def prestar(cliente, fuente):
    """Lo mínimo que necesita el proceso que sale a internet. La llave para renovar no sale de acá."""
    campos = ('access_token', 'store_id', 'scope') if fuente == 'tiendanube' else ('access_token', 'user_id')
    prestados = {}
    for permiso in PERMISOS[fuente]:
        dato = vigente(cliente, permiso)
        prestados[permiso] = {c: dato[c] for c in campos}
    return prestados


def link(fuente):
    numero, _ = aplicacion(fuente)
    config = oauth.FUENTES[fuente]
    datos = dict(response_type='code', client_id=numero, redirect_uri=oauth.REDIRECT_POR_DEFECTO,
                 state=config['prefijo'] + '-' + azar.token_hex(4))
    if config['platform_id']:
        datos['platform_id'] = config['platform_id']
    return config['autorizacion'] + '?' + urllib.parse.urlencode(datos, quote_via=urllib.parse.quote, safe='')


def cuenta(dato):
    return dato.get('user_id') or dato.get('store_id')


def cuentas_bajadas(cliente, fuente):
    """Lo ya bajado también dice de qué cuenta es, aunque el permiso se haya borrado."""
    return {memoria.leer_propio(cliente, f, memoria.CUENTA).get(fuente) for f, usa in PERMISOS.items() if fuente in usa} - {None}


@sensitive_variables()
def comprobar_cuenta(cliente, fuente, dato, cambiar):
    """Entrar con la cuenta equivocada mezclaría los números de dos empresas."""
    for otro in Cliente.objects.exclude(pk=cliente.pk):
        ajeno = leer(otro, fuente)
        if cuenta(dato) in cuentas_bajadas(otro, fuente) or ajeno and cuenta(ajeno) == cuenta(dato):
            raise Fallo(f'Esa cuenta de {NOMBRES[fuente]} ya es de otro cliente. No se guardó.')
    anterior = leer(cliente, fuente)
    de_antes = cuentas_bajadas(cliente, fuente) | ({cuenta(anterior)} if anterior else set())
    if not cambiar and de_antes - {cuenta(dato)}:
        raise Fallo(f'Autorizaron con otra cuenta de {NOMBRES[fuente]} que la de antes. No se guardó.')


@sensitive_variables()
def autorizar(cliente, fuente, codigo, cambiar=False):
    try:
        codigo = oauth.limpiar_codigo(codigo, fuente)
    except oauth.ErrorAutorizacion as error:
        raise Fallo(error.motivo) from None

    def hacer():
        dato = canjear(fuente, grant_type='authorization_code', code=codigo, redirect_uri=oauth.REDIRECT_POR_DEFECTO)
        dato['nombre'] = nombre_de_la_cuenta(fuente, dato['access_token'])
        guardar_insistiendo(cliente, fuente, dato, comprobar=lambda: comprobar_cuenta(cliente, fuente, dato, cambiar))
        registrar('permiso_autorizado', cliente_id=cliente.pk, modelo='secreto', detalle={'fuente': fuente})
        return dato
    return resumen(con_turno(cliente, fuente, hacer))


@sensitive_variables()
def copiar_tiendanube(cliente, origen, cambiar=False):
    """Pedir un permiso nuevo anularía el que usa hoy el cliente, así que se copia el del llavero. No vence."""
    try:
        dato = tn._leer(origen)
    except tn.ErrorTiendanube as error:
        raise Fallo(str(error)) from None
    if dato is None:
        raise Fallo('En el llavero no hay un permiso de Tiendanube con ese nombre.')
    guardar(cliente, 'tiendanube', dato, comprobar=lambda: comprobar_cuenta(cliente, 'tiendanube', dato, cambiar))
    registrar('permiso_copiado', cliente_id=cliente.pk, modelo='secreto', detalle={'fuente': 'tiendanube'})
    return resumen(dato)


def borrar(cliente, fuente):
    """Con su turno: así no se borra justo mientras otro lo renueva, que lo volvería a guardar."""
    def hacer():
        lugar_de_rescate(cliente, fuente).unlink(missing_ok=True)
        borrar_secreto(cliente, nombre_secreto(fuente))
    con_turno(cliente, fuente, hacer)


def resumen(dato):
    """Sin ninguna llave: solo lo que se puede mostrar."""
    if dato is None:
        return dict(hay=False)
    return dict(hay=True, cuenta=cuenta(dato), nombre=dato.get('nombre', ''), vence=dato.get('vence'),
                se_renueva='vence' not in dato or 'offline_access' in dato['scope'].split())
