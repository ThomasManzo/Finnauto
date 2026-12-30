"""Leer lo que sube una persona: el proceso aparte donde se abre cada archivo, y qué se propone con lo que dice una factura."""
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from time import monotonic

from . import models as m

TURNO = BoundedSemaphore(2)  # Cuántos archivos se leen a la vez.
SEGUNDOS = 20
EXTENSIONES = {'application/pdf': '.pdf', 'image/jpeg': '.jpg', 'image/png': '.png'}


class NoSeLeyo(Exception):
    pass


def leer_aparte(programa, contenido, extension, pedido, segundos):
    """En otro proceso, sin la base ni las claves a mano, y con un tiempo máximo."""
    from .bajadas import ENTORNO
    with TemporaryDirectory(prefix='finauto-lectura-') as carpeta:
        trabajo = Path(carpeta)
        (trabajo / f'archivo{extension}').write_bytes(contenido)
        (trabajo / 'pedido.json').write_text(json.dumps(pedido))
        try:
            limite = monotonic() + segundos  # Esperar el turno y leer comparten el plazo.
            if not TURNO.acquire(timeout=segundos):
                raise NoSeLeyo
            try:
                subprocess.run([sys.executable, '-W', 'ignore', str(Path(__file__).parent / 'conectores' / programa), str(trabajo)], env={k: v for k, v in os.environ.items() if k in ENTORNO},
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=max(segundos / 4, limite - monotonic()), check=True)
            finally:
                TURNO.release()
            return json.loads((trabajo / 'resultado.json').read_text())
        except (subprocess.SubprocessError, OSError, ValueError):
            raise NoSeLeyo from None


# --- La factura -----------------------------------------------------------------------------------

def leer_comprobante(cliente, contenido, tipo):
    """Lo que dice la factura. Vacío si no se pudo: se completa a mano, como siempre."""
    try:
        return leer_aparte('comprobante.py', contenido, EXTENSIONES[tipo], dict(propio=cliente.nombre), SEGUNDOS)
    except NoSeLeyo:
        return {}


def numero_de(texto):
    """El punto de venta y el número: «A0000300000237» y «Factura A 0003-00000237» son la misma. Una nota de débito tiene su propia numeración."""
    x = re.search(r'(?<!\d)(\d{4,5})-?(\d{8})(?!\d)', texto or '')
    return x and (int(x[1]), int(x[2]), bool(re.search(r'd[eé]bito|\bN[/. ]?D', texto, re.I)))


def misma_factura(leido):
    """Con qué se busca si esa factura ya está en otro archivo. None si no se leyó lo suficiente."""
    claves = ('emisor', 'tipo', 'punto', 'numero')
    return {f'leido__{k}': leido[k] for k in claves} if all(leido.get(k) for k in claves) else None


def con_guiones(cuit):
    return f'{cuit[:2]}-{cuit[2:10]}-{cuit[10:]}' if len(cuit) == 11 else cuit


def cuit_propio(cliente):
    """El del cliente: el de su perfil o, si no lo tiene, el que sale de lo que ya cargó: al lado de su nombre o, si no, el que se repite."""
    from .cruce import configuracion
    from .gestion import COBRO, COMPROBANTE, adjuntos
    if puesto := re.sub(r'\D', '', str((configuracion(cliente) or {}).get('cuit_propio') or '')):
        return puesto
    cargados = list(adjuntos(cliente).filter(origen__in=(COMPROBANTE, COBRO)).exclude(leido={}).values_list('origen', 'leido'))
    con_nombre = Counter(x[x['propio']] for _, x in cargados if x.get('propio') and x.get(x['propio']))
    veces = con_nombre or Counter(c for origen, x in cargados if (c := x.get('receptor' if origen == COMPROBANTE else 'emisor')))
    (cual, n), = veces.most_common(1) or [('', 0)]
    return cual if n > (0 if con_nombre else 1) and n > veces.total() - n else ''


def conocido(cliente, cuit, cobro):
    """Cómo se llama acá: igual que la última vez que se cargó o, si no, como está en Tango."""
    from .gestion import COBRO, COMPROBANTE, adjuntos
    if not cuit:
        return ''
    origen = COBRO if cobro else COMPROBANTE
    claves = adjuntos(cliente).filter(origen=origen, **{'leido__receptor' if cobro else 'leido__emisor': cuit}).values_list('clave', flat=True)
    ultimo = m.Comprobante.objects.filter(cliente=cliente, pk__in=[int(c) for c in claves], borrado_en=None).order_by('-pk').values_list('quien', flat=True).first()
    lado = 'cliente' if cobro else 'proveedor'
    return ultimo or m.Carga.objects.filter(cliente=cliente, solapa='Tango_tesoreria', **{f'datos__cuit_{lado}': con_guiones(cuit)}).order_by('-fecha', '-pk').values_list(f'datos__{lado}', flat=True).first() or ''


def proponer(cliente, leido, cobro=False):
    """Con qué completar el formulario, qué avisar y si la factura es del otro lado. Lo que no se leyó con seguridad no viene."""
    from .conectores.comprobante import CLASES
    if leido.get('varias'):
        return {}, 'Trae más de una factura. Cargalas de a una.', False
    if not leido:
        return {}, '', False
    clase = CLASES.get(leido.get('tipo'), '')
    if clase.startswith('Nota de crédito'):
        return {}, f"Es una nota de crédito: descuenta, no se {'cobra' if cobro else 'paga'}.", False
    yo, otro = ('emisor', 'receptor') if cobro else ('receptor', 'emisor')
    propio = cuit_propio(cliente) or leido.get(leido.get('propio'), '')
    if propio and leido.get(otro) == propio or leido.get('propio') == otro:
        return {}, 'Esta factura es para pagar.' if cobro else 'Esta factura es para cobrar.', True
    datos = {k: leido[k] for k in ('importe', 'moneda', 'fecha', 'vence') if leido.get(k)}
    datos['quien'] = conocido(cliente, leido.get(otro), cobro) or leido.get(f'nombre_{otro}', '')
    datos['concepto'] = f"{clase or 'Factura'} {leido['punto']:04d}-{leido['numero']:08d}" if leido.get('numero') else clase
    if clase.startswith('Recibo'):
        datos['pagado'] = '1'
    ajena = propio and leido.get(yo) and leido[yo] != propio
    return {k: v for k, v in datos.items() if v}, f'Está a nombre de otro CUIT: {con_guiones(leido[yo])}.' if ajena else '', False
