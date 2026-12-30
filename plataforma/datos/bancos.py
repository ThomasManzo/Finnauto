"""Cuánta plata hay en cada banco y en cada caja en efectivo, con las listas que ya ordenó el sistema actual.

El saldo de un banco es el último de su extracto. El de una caja es su último cierre cargado a mano más lo que se movió después de ese día.
"""
import unicodedata
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import accumulate

from . import models as m
from .cargas import normalizar as limpiar
from .pases import con_pases

MONEDA = 'ARS'
NUMERO_ENTERO = 7  # Con tantas cifras iguales al final no hace falta mirar los saldos.
CON_ACENTO = {'NACION': 'Nación', 'CORDOBA': 'Córdoba', 'TUCUMAN': 'Tucumán'}


def normalizar(texto):
    """Lo cargado a mano puede llevar acento («Nación») y el extracto no («NACION»)."""
    return ''.join(c for c in unicodedata.normalize('NFD', limpiar(texto)) if not unicodedata.combining(c))


def nombre_banco(banco):
    """Los extractos los traen en mayúsculas. Las siglas quedan como están."""
    limpio = ' '.join(banco.split())
    return CON_ACENTO.get(normalizar(limpio), limpio if len(limpio) <= 4 or not limpio.isupper() else limpio.title())


def datos(cliente, solapa):
    filas = m.Carga.objects.filter(cliente=cliente, solapa=solapa).order_by('fecha', 'pk').values_list('datos', flat=True)
    if solapa in ('Banco_saldos', 'Banco_movimientos'):
        from .extractos import sumar  # Usa funciones de acá.
        filas = sumar(cliente, solapa, filas)
        return con_pases(filas) if solapa == 'Banco_movimientos' else filas
    return filas


def de_bancos(cliente, hoy):
    por_cuenta, bancos = defaultdict(dict), defaultdict(set)
    for d in datos(cliente, 'Banco_saldos'):
        clave = normalizar(d['banco']), normalizar(d['cuenta'])
        bancos[clave[0]].add(clave[1])
        dia = date.fromisoformat(d['fecha'])
        if dia <= hoy:
            por_cuenta[clave][dia] = Decimal(d['saldo'])
        por_cuenta[clave].setdefault('nombre', (nombre_banco(d['banco']), d['cuenta']))
    cuentas = []
    for (banco, numero), saldos in sorted(por_cuenta.items()):
        nombre, cuenta = saldos.pop('nombre')
        varias = len(bancos[banco]) > 1
        # El descubierto puede estar cargado con el banco solo, si tiene una única cuenta.
        apodos = {numero, normalizar(f'{banco} {numero}')} | (set() if varias else {banco})
        cuentas.append(dict(nombre=f'{nombre} {cuenta}' if varias else nombre, saldos=saldos, apodos=apodos, caja=False, banco=banco, numero=numero, ids=[f'{banco} {numero}']))
    return cuentas


def ultima_foto(cliente, fuente):
    """De qué día es la última lista que entró entera."""
    parametros = m.Corrida.objects.filter(cliente=cliente, fuente=fuente, es_control=False, estado='ok').order_by('-pk').values_list('parametros', flat=True).first()
    return date.fromisoformat(parametros['foto']) if parametros and parametros.get('foto') else None


def de_cajas(cliente, hoy):
    nombres, cierres, movimientos = {}, defaultdict(dict), defaultdict(lambda: defaultdict(Decimal))
    for d in datos(cliente, 'Cierres_caja'):
        clave, dia = normalizar(d['cuenta']), date.fromisoformat(d['fecha'])
        nombres.setdefault(clave, d['cuenta'])
        if dia <= hoy:
            cierres[clave][dia] = Decimal(d['saldo'])
    for d in datos(cliente, 'Caja_movimientos'):
        clave, dia = normalizar(d['cuenta']), date.fromisoformat(d['fecha'])
        nombres[clave] = d['cuenta']  # Manda cómo lo escribe el sistema, no lo tipeado a mano.
        if dia <= hoy:
            movimientos[clave][dia] += Decimal(d['importe'])
    # La lista de movimientos llega entera: hasta el día de la última, una caja sin nada nuevo está quieta y no atrasada.
    foto = ultima_foto(cliente, 'Caja_movimientos')
    hasta = min(foto, hoy) if foto else None
    cuentas = []
    for clave, nombre in sorted(nombres.items()):
        saldos = {}
        dias = sorted(movimientos[clave])
        sumas = [Decimal(0), *accumulate(movimientos[clave][d] for d in dias)]
        contados = sorted(cierres[clave])
        for dia in sorted({*contados, *(d for d in dias if contados and d > contados[0])}):
            # El cierre ya incluye lo de su propio día: se suma solo lo posterior.
            cierre = contados[bisect_right(contados, dia) - 1]
            saldos[dia] = cierres[clave][cierre] + sumas[bisect_right(dias, dia)] - sumas[bisect_right(dias, cierre)]
        cuentas.append(dict(nombre=nombre, saldos=saldos, apodos=set(), caja=True, ids=['efectivo'], contados=contados, cierre=contados[-1] if contados else None, hasta=hasta))
    return cuentas


def cuentas_propias(cliente, hoy):
    """Devuelve las cuentas y los descubiertos que no coinciden con ninguna."""
    cuentas = [*de_bancos(cliente, hoy), *de_cajas(cliente, hoy)]
    sueltos = []
    for d in datos(cliente, 'Descubiertos'):
        cual = next((c for c in cuentas if normalizar(d['cuenta']) in c['apodos']), None)
        if cual is None:
            sueltos.append(d['cuenta'])
        else:
            cual['descubierto'] = cual.get('descubierto', 0) + Decimal(d['importe'])
    return cuentas, sueltos


def es_la_misma(cuenta, propia):
    """Una cuenta bajada del banco y otra que llegó en la planilla: ¿son la misma? Lo dicen el número o los saldos de los días que comparten.
    Un número cortado (los últimos cuatro) también puede ser de otra: hace falta un día con el mismo saldo. Sin días para comparar no se sabe: quedan las dos y se avisa."""
    numeros = [''.join(c for c in texto if c.isdigit()) for texto in (cuenta['cuenta'].identificador, propia['numero'])]
    comunes = [(v, propia['saldos'][d]) for d, v in cuenta['saldos'].items() if d in propia['saldos']]
    if min(map(len, numeros)) >= 4:
        corto, largo = sorted(numeros, key=len)
        entero = len(corto) >= NUMERO_ENTERO or largo.lstrip('0') == corto.lstrip('0')
        return largo.endswith(corto) and (entero or any(a == b for a, b in comunes))
    return any(a for a, _ in comunes) and all(a == b for a, b in comunes)


def sin_repetir(filas, propias):
    """Un banco puede entrar por dos caminos. Si es la misma cuenta, queda una sola con el dato más nuevo; si no se puede saber, se avisa."""
    dobles = []
    candidatas = [(f, [p for p in propias if p.get('banco') == normalizar(f['cuenta'].entidad)]) for f in filas]
    parejas = [(f, p) for f, del_banco in candidatas for p in del_banco if es_la_misma(f, p)]
    for f, del_banco in candidatas:
        suyas = [p for x, p in parejas if x is f]
        # Tiene que ser una con una. Si dos cuentas podrían ser la misma de la planilla, juntarlas haría desaparecer plata: quedan todas y se avisa.
        if len(suyas) == 1 and sum(p is suyas[0] for _, p in parejas) == 1:
            misma = suyas[0]
            viejos, nuevos = sorted((f['saldos'], misma['saldos']), key=lambda s: max(s, default=date.min))
            misma['saldos'] = {**viejos, **nuevos}
            misma['ids'] += f['ids']
            filas.remove(f)
        elif del_banco:
            dobles.append(f['cuenta'].entidad)
    return dobles


def acuerdos(cliente):
    """Los descubiertos acordados, el que vence antes primero. La fecha cargada en la plataforma vale hasta que el origen traiga otra."""
    a_mano = {(v.cuenta, v.linea): v for v in m.Vencimiento.objects.filter(cliente=cliente).order_by('pk')}
    filas, veces = [], defaultdict(int)
    for pk, d in m.Carga.objects.filter(cliente=cliente, solapa='Descubiertos').values_list('pk', 'datos'):
        clave, figura = (normalizar(d['cuenta']), normalizar(d.get('linea'))), date.fromisoformat(d['vence']) if d.get('vence') else None
        propio = a_mano.get(clave)
        veces[clave] += 1
        filas.append(dict(pk=pk, clave=clave, banco=nombre_banco(d['cuenta']), linea=d.get('linea') or '', importe=Decimal(d['importe']), figura=figura,
                          vence=propio.dia if propio and propio.figuraba == figura else figura))
    for f in filas:
        # Dos renglones iguales no se pueden distinguir: la fecha de uno no se le pone al otro.
        f['repetido'] = veces[f['clave']] > 1
        if f['repetido']:
            f['vence'] = f['figura']
    return sorted(filas, key=lambda f: (f['vence'] or date.max, f['banco'], f['linea']))


def segun_banco(cliente, hoy):
    """{renglón: lo que da el banco} donde no coincide con lo anotado. Si la cuenta tiene varios acuerdos, se compara la suma."""
    from .adaptadores.saldos_banco import lo_que_da  # Usa funciones de los extractos, que usan las de acá.
    from .extractos import clave_cuenta
    firmes, por_cuenta = lo_que_da(cliente, hoy), defaultdict(list)
    for a in acuerdos(cliente):
        letras, numero = clave_cuenta(a['clave'][0])
        suyas = [c for c in firmes if c[0] == letras and numero in ('', c[1])]
        if len(suyas) == 1:  # Con dos cuentas en el banco no se sabe de cuál es lo anotado.
            por_cuenta[suyas[0]].append(a)
    distintos = {}
    for cuenta, suyos in por_cuenta.items():
        anotado = sum(a['importe'] for a in suyos)
        if abs(firmes[cuenta]['da'] - anotado) > 1:
            distintos.update({a['pk']: dict(firmes[cuenta], cuenta=cuenta, banco=suyos[0]['banco'], anotado=anotado) for a in suyos})
    return distintos


def acuerdos_por_vencer(cliente, hoy, dias):
    """Los que vencen pronto o ya vencieron, solo los que tienen fecha. Uno que el banco ya no da no tiene nada que vencer."""
    caidos = {pk for pk, d in segun_banco(cliente, hoy).items() if not d['da']}
    return [(f['vence'], f['banco'], f['importe']) for f in acuerdos(cliente) if f['vence'] and (f['vence'] - hoy).days <= dias and f['pk'] not in caidos]


def hasta_donde(cliente):
    """Hasta qué día llega cada banco y las cajas, para Conexiones."""
    ultimos = {}
    for d in datos(cliente, 'Banco_saldos'):
        ultimos[normalizar(d['banco']), normalizar(d['cuenta'])] = nombre_banco(d['banco']), d['cuenta'], date.fromisoformat(d['fecha'])
    repetidos = [b for b, _ in ultimos]
    return [(f'{nombre} {cuenta}' if repetidos.count(clave[0]) > 1 else nombre, dia) for clave, (nombre, cuenta, dia) in sorted(ultimos.items())]
