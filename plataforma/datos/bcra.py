"""La situación de un cliente en la Central de Deudores del Banco Central.

Viene apagada: las condiciones del Banco Central piden autorización para usarla dentro de un producto. Se prende con FINAUTO_BCRA=1 cuando esté.
Consultar le manda el CUIT al Banco Central y a nadie más. Se consulta de a uno, cuando alguien aprieta el botón.
"""
import json
import os
import urllib.error
import urllib.request
from decimal import Decimal
from http.client import HTTPException

from .arca import cuit_valido
from .avisos import SinRedireccion

DIRECCION = 'https://api.bcra.gob.ar/CentralDeDeudores/v1.0/Deudas/'
LIMITE = 2_000_000
NOMBRES = {1: ('Al día', 'verde'), 2: ('Con atrasos', 'ambar'), 3: ('Con problemas', 'ambar'), 4: ('Riesgo alto', 'rojo'), 5: ('Irrecuperable', 'rojo')}


class SinRespuesta(Exception):
    """El texto se le puede mostrar a la persona."""


def prendida():
    return os.environ.get('FINAUTO_BCRA') == '1'


def leer(contenido):
    """Solo lo del último mes informado."""
    periodos = json.loads(contenido)['results'].get('periodos') or []
    if not periodos:
        return dict(situacion=None, deudas=[])
    ultimo = max(periodos, key=lambda p: str(p['periodo']))
    deudas = [dict(banco=str(e['entidad'])[:120], situacion=int(e['situacion']), miles=str(Decimal(str(e.get('monto') or 0))), juicio=bool(e.get('situacionJuridica') or e.get('procesoJud'))) for e in ultimo['entidades']]
    return dict(periodo=str(ultimo['periodo'])[:6], situacion=max((d['situacion'] for d in deudas), default=None), deudas=sorted(deudas, key=lambda d: (-d['situacion'], -Decimal(d['miles']))))


def consultar(cuit):
    if not prendida():
        raise SinRespuesta('La consulta al Banco Central todavía no está habilitada.')
    if not cuit_valido(cuit or ''):
        raise SinRespuesta('Falta el CUIT de este cliente.')
    try:
        with urllib.request.build_opener(SinRedireccion()).open(urllib.request.Request(DIRECCION + cuit, headers={'Accept': 'application/json'}), timeout=15) as r:
            return leer(r.read(LIMITE))
    except urllib.error.HTTPError as error:
        if error.code == 404:  # No tiene ninguna deuda informada.
            return dict(situacion=None, deudas=[])
        raise SinRespuesta('El Banco Central no contestó. Probá más tarde.') from None
    except (OSError, HTTPException, ValueError, KeyError, TypeError, ArithmeticError):
        raise SinRespuesta('El Banco Central no contestó. Probá más tarde.') from None


def presentar(contacto):
    x = contacto and contacto.situacion
    if not x:
        return None
    nombre, color = NOMBRES.get(x['situacion'], ('Sin deudas informadas', 'verde'))
    from .tablas import importe
    return dict(nombre=nombre, color=color, cuando=contacto.situacion_en, periodo=f"{x['periodo'][4:]}/{x['periodo'][:4]}" if x.get('periodo') else '',
                deudas=[dict(d, nombre=NOMBRES.get(d['situacion'], ('Sin dato', ''))[0], importe=importe(Decimal(d['miles']) * 1000, 'ARS')) for d in x['deudas']])
