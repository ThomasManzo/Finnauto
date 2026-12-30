"""Cuánto descubierto da cada banco según su propia pantalla: lo que deja usar menos lo que hay en la cuenta.

Sale de los `_SALDOS_<Banco>_<día>.json` que ya deja el bot al entrar a cada banco. Solo los lee.
"""
import json
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.utils import timezone

from datos import memoria
from datos.extractos import clave_cuenta

FUENTE, ARCHIVO = 'bancos', 'descubierto.json'
REPASO = 3 * 86400  # Un archivo de estos días pudo quedar a medio copiar: se vuelve a mirar.
LECTURAS, FIRME, VIEJO = 3, timedelta(days=5), timedelta(days=10)


def leer_archivo(ruta):
    """[(cuenta, día, lo que da)] de un archivo. Uno roto, o una cuenta sin alguno de los dos saldos, no dice nada."""
    try:
        datos = json.loads(ruta.read_text(encoding='utf-8'))
        dia, banco, filas = date.fromisoformat(datos['fecha']), datos['banco'], list(datos['empresas'])
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return []
    hay = []
    for e in filas:
        try:
            cuenta, da = clave_cuenta(f"{banco} {e['cuenta']}"), Decimal(str(e['saldo_disponible'])) - Decimal(str(e['saldo_actual']))
        except (KeyError, TypeError, ArithmeticError):
            continue
        if all(cuenta) and da.is_finite():
            hay.append((cuenta, dia, da))
    return hay


def recordar(cliente, carpeta):
    """Suma las lecturas nuevas a las que ya había. Devuelve cuántos días hay en total."""
    guardado = memoria.leer_propio(cliente, FUENTE, ARCHIVO) or dict(visto=0, cuentas={})
    cuentas, visto, hoy = guardado['cuentas'], guardado['visto'], timezone.localdate()
    for ruta in sorted({r for patron in ('_SALDOS_*.json', '*/_SALDOS_*.json', '*/*/_SALDOS_*.json') for r in carpeta.glob(patron)}):
        try:
            hora = ruta.stat().st_mtime
        except OSError:  # Se movió justo ahora.
            continue
        if hora <= guardado['visto'] - REPASO:
            continue
        visto = max(visto, min(hora, datetime.now().timestamp()))
        for (letras, numero), dia, da in leer_archivo(ruta):
            if dia <= hoy:
                cuentas.setdefault(f'{letras} {numero}', {})[dia.isoformat()] = str(da)
    memoria.guardar_propio(cliente, FUENTE, ARCHIVO, dict(visto=visto, cuentas=cuentas))
    return sum(map(len, cuentas.values()))


def leer_lecturas(cliente):
    """{(banco, número): {día: lo que da}} de todas las cuentas que vio el bot."""
    return {tuple(c.split(' ')): dias for c, dias in memoria.leer_propio(cliente, FUENTE, ARCHIVO).get('cuentas', {}).items()}


def lo_que_da(cuentas, hoy):
    """{cuenta: dict(da, desde)} de los bancos donde el dato es firme: el mismo importe varios días seguidos y hasta hace poco.
    Un cheque retenido también achica lo disponible, pero por un par de días. `desde` va vacío si nunca se vio otro importe.
    Si nunca dio nada tampoco se dice: hay bancos que no suman el descubierto a lo disponible."""
    firmes = {}
    for cuenta, dias in cuentas.items():
        lecturas = sorted((date.fromisoformat(d), Decimal(v)) for d, v in dias.items() if date.fromisoformat(d) <= hoy)
        if not lecturas:
            continue
        ultimo, da = lecturas[-1]
        antes = [d for d, v in lecturas if abs(v - da) > 1]
        racha = [d for d, _ in lecturas if not antes or d > antes[-1]]
        # Con muchos días sin leer en el medio no se sabe qué pasó: la racha empieza después.
        racha = racha[max((n for n in range(1, len(racha)) if racha[n] - racha[n - 1] > VIEJO), default=0):]
        if len(racha) >= LECTURAS and ultimo - racha[0] >= FIRME and hoy - ultimo <= VIEJO and any(v > 1 for _, v in lecturas):
            firmes[cuenta] = dict(da=max(da, Decimal(0)), desde=racha[0] if antes else None)
    return firmes
