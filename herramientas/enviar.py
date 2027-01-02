"""Manda a la plataforma los archivos que esta computadora ya junta. No los cambia, no los mueve y no borra nada.

  enviar.py --config envio.json --crear-llave    una sola vez: crea la llave en el llavero y muestra el código para habilitarla
  enviar.py --config envio.json --mirar          dice qué mandaría, sin mandar nada
  enviar.py --config envio.json                  manda lo que cambió desde el último envío bueno

La configuración es privada (dice de dónde salen los archivos de un cliente): va en clientes/<cliente>/privado/. Ejemplo:
  {"direccion": "https://plataforma.ejemplo.com", "cliente": "comercio-ejemplo", "paquetes": [
    {"tipo": "tango", "carpeta": "/ruta/Datos", "archivos": ["*/A cobranzas *.xlsx", "*/lista_administracion.json"]}]}
De los archivos que son la foto de un día (la fecha está en el nombre) va solo la última de cada uno. Si hacen falta varios días, el patrón se escribe
{"patron": "Bancos/*/_SALDOS_*.json", "ultimos": 15}: van los 15 más nuevos de cada carpeta.
La llave queda atada a la dirección con la que se creó: si alguien cambia la configuración, no se le manda a otro.
"""
import argparse
import hashlib
import io
import json
import os
import re
import secrets
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

FECHA = re.compile(r'\d{4}-\d{2}-\d{2}(?:[ _]\d{4})?')
SERVICIO = 'finauto:{}:envio'
MAXIMO = 30 * 2**20


class Problema(Exception):
    pass


class SinDesvios(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # La llave no se le manda a otra dirección, aunque el servidor lo pida.


def patron_de(dato):
    """(patrón, cuántos de cada carpeta). 0 es lo de siempre: la última foto de cada archivo."""
    if isinstance(dato, str):
        return dato, 0
    if type(dato['ultimos']) is not int or not 1 <= dato['ultimos'] <= 30 or not isinstance(dato['patron'], str):
        raise ValueError
    return dato['patron'], dato['ultimos']


def leer_config(ruta):
    try:
        c = json.loads(ruta.read_text(encoding='utf-8'))
        partes = urlsplit(c['direccion'])
        cliente, paquetes = c['cliente'], [(p['tipo'], Path(p['carpeta']).expanduser(), [patron_de(a) for a in p['archivos']]) for p in c['paquetes']]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Problema('No se pudo leer la configuración, o le falta algo.') from None
    if partes.scheme != 'https' and partes.hostname not in ('127.0.0.1', 'localhost'):
        raise Problema('La dirección tiene que empezar con https://.')
    return c['direccion'].rstrip('/'), cliente, paquetes


def es_foto_valida(nombre):
    """Un 30 de febrero ordena después del 28 y taparía la foto buena. Los que no llevan fecha valen siempre."""
    for texto in FECHA.findall(nombre):
        try:
            datetime.strptime(texto.replace('_', ' '), '%Y-%m-%d %H%M' if len(texto) > 10 else '%Y-%m-%d')
        except ValueError:
            return False
    return True


def guardar(ruta, datos):
    """Entero o nada, y en lugar de lo que haya con ese nombre: si fuera un enlace a otro archivo, ese otro no se toca."""
    descriptor, temporal = tempfile.mkstemp(dir=ruta.parent, prefix='.enviado-')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as f:
            json.dump(datos, f)
        os.replace(temporal, ruta)
    except BaseException:
        os.unlink(temporal)
        raise


def elegir(carpeta, patrones):
    """La última foto de cada archivo: mismo lugar y mismo nombre, sin contar la fecha."""
    ultimos, varios = {}, set()
    if not carpeta.is_dir():
        raise Problema('no está la carpeta')
    for patron, cuantos in patrones:
        por_carpeta = {}
        for ruta in carpeta.glob(patron):
            # «~$» es la copia que deja Excel mientras el archivo está abierto.
            if not ruta.is_file() or ruta.name.startswith(('~$', '.')) or not es_foto_valida(ruta.name):
                continue
            if not ruta.resolve().is_relative_to(carpeta.resolve()):
                continue  # Un acceso directo a un archivo de otro lado: podría ser de otro cliente.
            if cuantos:
                por_carpeta.setdefault(ruta.parent, []).append((ruta.stat().st_mtime, ruta))
                continue
            clave = ruta.parent, FECHA.sub('', ruta.name)
            if clave not in ultimos or ruta.name > ultimos[clave].name:
                ultimos[clave] = ruta
        for suyos in por_carpeta.values():
            varios.update(ruta for _, ruta in sorted(suyos)[-cuantos:])
    if not ultimos:  # Los de varios días acompañan: solos no alcanzan para mandar un paquete.
        raise Problema('no hay archivos para mandar')
    return sorted({*ultimos.values(), *varios})


def armar(carpeta, rutas):
    """El paquete y su huella. La huella sale de los contenidos: si nada cambió, es la misma."""
    salida, h = io.BytesIO(), hashlib.sha256()
    with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as paquete:
        for ruta in rutas:
            nombre, datos = ruta.relative_to(carpeta).as_posix(), ruta.read_bytes()
            h.update(json.dumps([nombre, hashlib.sha256(datos).hexdigest()]).encode())
            paquete.writestr(nombre, datos)
    if salida.tell() > MAXIMO:
        raise Problema('el paquete es demasiado grande')
    return salida.getvalue(), h.hexdigest()


def mandar(direccion, cliente, tipo, contenido, llave):
    """Sin contenido, solo avisa que esta computadora anda y no tiene nada nuevo."""
    pedido = urllib.request.Request(f'{direccion}/recibir/{cliente}/{tipo}/', data=contenido, method='POST',
                                    headers={'Authorization': 'Bearer ' + llave, 'Content-Type': 'application/zip',
                                             'X-Finauto-Sin-Cambios': '0' if contenido else '1'})
    try:
        with urllib.request.build_opener(SinDesvios).open(pedido, timeout=120) as r:
            respuesta = r.read(2**20)
    except urllib.error.HTTPError as error:
        respuesta = error.read(2**20)
        if error.code != 422:
            try:
                raise Problema(str(json.loads(respuesta)['mensaje'])[:200])
            except (ValueError, KeyError, TypeError):
                raise Problema(f'la plataforma contestó {error.code}') from None
    except (urllib.error.URLError, OSError):
        raise Problema('no se pudo llegar a la plataforma') from None
    try:
        r = json.loads(respuesta)
        return r['bien'] is True, [str(l) for l in r['lineas']]
    except (ValueError, KeyError, TypeError):
        raise Problema('la plataforma contestó algo que no se entiende') from None


@contextmanager
def turno(config):
    """De a uno: dos envíos a la vez anotarían como último uno que no es. El sistema lo suelta solo si el programa se corta."""
    with open(config.with_suffix('.turno'), 'a') as archivo:
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(archivo.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
            libre = True
        except OSError:
            libre = False
        yield libre


def main(args=None):
    p = argparse.ArgumentParser()
    p.add_argument('--config', type=Path, required=True)
    p.add_argument('--crear-llave', action='store_true')
    p.add_argument('--mirar', action='store_true')
    p.add_argument('--todo', action='store_true', help='Manda también lo que no cambió.')
    o = p.parse_args(args)
    try:
        direccion, cliente, paquetes = leer_config(o.config)
    except Problema as error:
        print(error)
        return 1
    if o.mirar:
        for tipo, carpeta, patrones in paquetes:
            try:
                rutas = elegir(carpeta, patrones)
                print(f'{tipo}: {len(rutas)} archivos\n' + '\n'.join(f'   {r.relative_to(carpeta).as_posix()}' for r in rutas))
            except Problema as error:
                print(f'{tipo}: {error}')
        return 0

    import keyring
    servicio, servidor = SERVICIO.format(cliente), urlsplit(direccion).netloc.lower()
    llave = keyring.get_password(servicio, servidor)
    if o.crear_llave:
        if llave:
            print('Esta computadora ya tenía una llave: sigue siendo la misma.')
        else:
            llave = secrets.token_urlsafe(32)
            keyring.set_password(servicio, servidor, llave)
        print('Código de esta computadora (no es secreto):', hashlib.sha256(llave.encode()).hexdigest())
        return 0
    if not llave:
        print('Falta la llave de esta computadora para esa dirección: usá --crear-llave.')
        return 1

    with turno(o.config) as libre:
        if not libre:
            print('Ya se está mandando. Probá cuando termine.')
            return 1
        return enviar(o, direccion, cliente, paquetes, llave)


def enviar(o, direccion, cliente, paquetes, llave):
    # Qué fue lo último que la plataforma recibió bien. Si se pierde este archivo, se manda todo de nuevo y no pasa nada.
    memoria = o.config.with_suffix('.enviado')
    try:
        enviado = json.loads(memoria.read_text())
        enviado = enviado if isinstance(enviado, dict) else {}
    except (OSError, ValueError):
        enviado = {}
    todo_bien = True
    for tipo, carpeta, patrones in paquetes:
        try:
            contenido, marca = armar(carpeta, elegir(carpeta, patrones))
            marca = f'{direccion} {cliente} {marca}'
            if enviado.get(tipo) == marca and not o.todo:
                mandar(direccion, cliente, tipo, b'', llave)
                print(f'{tipo}: sin cambios.')
                continue
            # Desde acá no se sabe qué quedó del otro lado: si esto no termina bien, la próxima vez se manda aunque el archivo vuelva a ser el de antes.
            if enviado.pop(tipo, None) is not None:
                guardar(memoria, enviado)
            bien, lineas = mandar(direccion, cliente, tipo, contenido, llave)
            if bien:
                enviado[tipo] = marca
                guardar(memoria, enviado)
        except (Problema, OSError) as error:
            print(f"{tipo}: {error if isinstance(error, Problema) else 'no se pudo leer o guardar un archivo'}.")
            todo_bien = False
            continue
        print(f"{tipo}: {'recibido' if bien else 'RECIBIDO CON PROBLEMAS'}")
        print('\n'.join('   ' + l for l in lineas))
        todo_bien &= bien
    return 0 if todo_bien else 1


if __name__ == '__main__':
    sys.exit(main())
