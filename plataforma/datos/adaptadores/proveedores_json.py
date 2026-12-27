"""Lee la lista de proveedores que revisó la administración: a quién se le debe de verdad, a quién no y qué ajuste lleva.

Es el mismo archivo que ya usa `lector/tango.py`. Acá solo se guarda; qué suma y qué no se decide en `cuentas.py`.
"""
from datetime import date
from decimal import Decimal
import json
from pathlib import Path

from django.utils import timezone

from datos.adaptadores.csv_ecommerce import FilaInvalida
from datos.adaptadores.tango_excel import anotar_fila, publicar_foto
from datos.cargas import ARCHIVO_PROVEEDORES, PROVEEDORES
from datos.models import Carga

NOMBRE = 'lista_administracion.json'
GRUPOS = {'real': 'ajuste', 'no_real': 'saldo'}
LIMITES = (15, .40)  # Es corta y se arma a mano: que falte casi la mitad no es normal.


def buscar_listas(carpeta):
    """En la carpeta o un nivel adentro."""
    carpeta = Path(carpeta)
    return sorted([*carpeta.glob(NOMBRE), *carpeta.glob(f'*/{NOMBRE}')])


def sin_repetir(pares):
    """Con dos ajustes en el mismo renglón, Python se queda con el último sin avisar."""
    if len({clave for clave, _ in pares}) != len(pares):
        raise ValueError
    return dict(pares)


def abrir(contenido):
    """La empresa, la fecha y los dos grupos. Cualquier otra forma no se interpreta."""
    try:
        lista = json.loads(contenido, object_pairs_hook=sin_repetir)
        empresa, hasta = lista['empresa'], date.fromisoformat(lista['fecha'])
        if not isinstance(empresa, str) or not empresa.strip() or not all(isinstance(lista[g], list) for g in GRUPOS):
            raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError):
        raise FilaInvalida('La lista de proveedores no tiene la forma esperada.') from None
    return empresa.strip(), hasta, {g: lista[g] for g in GRUPOS}


def leer_lista(cliente, fuente, contenido):
    empresa, hasta, grupos = abrir(contenido)
    vigente = Carga.objects.filter(cliente=cliente, solapa=fuente).values_list('datos__empresa', flat=True).first()
    if vigente and vigente != empresa:  # Se guarda la de una sola: esta daría de baja la de la otra.
        raise FilaInvalida('La lista de proveedores es de otra empresa que la guardada.')
    errores, vistas, leidas = [], set(), 0
    for grupo, campo in GRUPOS.items():
        for numero, p in enumerate(grupos[grupo], 1):
            leidas += 1
            try:
                importe = p[campo]
                if (not all(isinstance(p[c], str) and p[c].strip() for c in ('codigo', 'nombre'))
                        or isinstance(importe, bool) or not isinstance(importe, (int, float)) or campo == 'saldo' and importe < 0):
                    raise ValueError
                anotar_fila(cliente, fuente, dict(empresa=empresa, codigo=p['codigo'], proveedor=p['nombre'], real=grupo == 'real',
                                                  importe=str(Decimal(str(round(importe, 2)))), hasta=hasta), vistas)
            except (ValueError, TypeError, KeyError, ArithmeticError):
                errores.append(f'{numero} de «{grupo}»')
    if errores:  # Se dice el lugar, nunca el dato.
        raise FilaInvalida(f"La lista de proveedores tiene renglones inválidos: {', '.join(errores[:8])}{' y más' if len(errores) > 8 else ''}.")
    return {'leidas': leidas, 'rechazadas': 0}, []


def importar_lista(cliente, rutas, confirmar=False):
    def contenido():
        if len(rutas) > 1:  # No se adivina cuál vale.
            raise FilaInvalida(f'Hay más de un archivo «{NOMBRE}»: dejá uno solo.')
        return rutas[0].read_bytes()

    # Se lee una sola vez: si el archivo cambiara en el medio, entraría la lista vieja con la fecha nueva.
    leido = None
    try:
        leido = contenido()
        hasta = abrir(leido)[1]
    except (FilaInvalida, OSError):
        hasta = timezone.localdate()  # No se pudo leer: queda anotado el intento de hoy, con el motivo.
    return publicar_foto(cliente, PROVEEDORES, hasta, contenido if leido is None else lambda: leido, leer_lista, LIMITES, ARCHIVO_PROVEEDORES, confirmar)
