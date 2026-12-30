"""«¿Y si…?» de Cash flow: cambios que arma cada uno para ver cómo quedaría la caja. No se guarda nada en la base ni cambia ningún dato.

Un cambio es mover lo de alguien (`que`: mover; `clave`; `cuando`) o sumar algo que hoy no está (`que`: nuevo; `signo`; `importe`; `dia`; `mensual`).
"""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256

from django.core.exceptions import ValidationError

from .cargas import normalizar
from .gestion import leer_dia, leer_importe
from .tablas import mostrar

MAXIMO = 10
NUEVO = 'prueba'
NO = 'no'
CUANDO = [(str(n), f'{n} días más tarde') for n in (7, 15, 30)]
# Lo que libera Mercado Pago tiene su propia prueba; lo ya pagado o cobrado y lo que descuenta solo el banco no se puede mover.
FIJOS = {'mp', 'pagados', 'cobrados', 'gastos_bancarios', NUEVO}


def clave(e):
    """Con qué se reconoce de quién es cada renglón, sin escribir el nombre en la página ni en la sesión."""
    return sha256(f"{e['tipo']}|{e['importe'] > 0}|{normalizar(e['quien'])}".encode()).hexdigest()[:16]


def movidos(cambios):
    return {c['clave']: c['cuando'] for c in cambios if c['que'] == 'mover'}


def mover(e, cambio, hoy):
    """El día nuevo, contado desde el que tenía (o desde hoy, si ya había pasado)."""
    return max(e['fecha'], hoy) + timedelta(days=int(cambio))


def agregados(cambios, hoy, hasta, moneda):
    eventos = []
    for c in cambios:
        if c['que'] != 'nuevo':
            continue
        primero, n = date.fromisoformat(c['dia']), 0
        while True:
            anio, mes = divmod(primero.year * 12 + primero.month - 1 + n, 12)
            dia = date(anio, mes + 1, min(primero.day, monthrange(anio, mes + 1)[1]))
            if dia > hasta or n and not c['mensual']:
                break
            if dia >= hoy:
                eventos.append(dict(fecha=dia, tipo=NUEVO, quien='Ingreso de prueba' if c['signo'] > 0 else 'Gasto de prueba', concepto='todos los meses' if c['mensual'] else 'una vez',
                                    importe=c['signo'] * Decimal(c['importe']), moneda=moneda))
            n += 1
    return eventos


def opciones(dias, tipos):
    """A quién se le puede cambiar algo: lo que cuenta en estos días, de mayor a menor. Devuelve cobros y pagos, agrupados por tipo."""
    sumas = defaultdict(lambda: [Decimal(0), ''])
    for d in dias:
        for e in d['eventos']:
            if e['tipo'] not in FIJOS and e['pesos']:
                # Lo vencido viene junto: se ofrece junto y también de a uno, sumado a lo que ese tiene por vencer.
                for quien, pesos in ((e['quien'], e['pesos']), *((q, sum(x)) for q, x in e.get('partes', {}).items())):
                    suma = sumas[e['importe'] > 0, e['tipo'], clave(dict(e, quien=quien))]
                    suma[0] += abs(pesos)
                    suma[1] = suma[1] or quien
    lados = {True: defaultdict(list), False: defaultdict(list)}
    for (entra, tipo, codigo), (suma, quien) in sorted(sumas.items(), key=lambda x: -x[1][0]):
        lados[entra][tipos.get(tipo, tipo.capitalize())].append(dict(clave=codigo, quien=quien, suma=mostrar(suma, 'n', 'ARS')))
    return tuple([dict(nombre=n, filas=f) for n, f in lados[lado].items()] for lado in (True, False))


def leer(datos, cobros, pagos, hoy, hasta):
    """Lo que se mandó desde uno de los tres formularios. Si algo falta o no se entiende, ValidationError."""
    que = datos.get('que')
    if que in ('cobro', 'pago'):
        elegido, cuando = datos.get('quien', ''), datos.get('cuando', '')
        if elegido not in {f['clave'] for g in (cobros if que == 'cobro' else pagos) for f in g['filas']}:
            raise ValidationError('Falta elegir de quién.' if que == 'cobro' else 'Falta elegir a quién.')
        if cuando != NO and cuando not in dict(CUANDO):
            raise ValidationError('Falta elegir qué pasa.')
        return dict(que='mover', clave=elegido, cuando=cuando)
    if que == 'nuevo':
        importe = leer_importe(datos.get('importe'))
        dia = leer_dia(datos.get('dia'), 'el día', hoy, hasta, f'El día tiene que estar entre hoy y el {hasta:%d/%m/%Y}.')
        return dict(que='nuevo', signo=1 if datos.get('signo') == 'entra' else -1, importe=str(importe), dia=dia.isoformat(), mensual=datos.get('veces') == 'mes')
    raise ValidationError('No se entiende qué cambio es.')


def sumar(cambios, nuevo):
    """Lo último que se dijo de alguien reemplaza lo anterior."""
    quedan = [c for c in cambios if nuevo['que'] == 'nuevo' or c.get('clave') != nuevo['clave']]
    if len(quedan) >= MAXIMO:
        raise ValidationError(f'Se pueden juntar hasta {MAXIMO} cambios. Sacá alguno para sumar otro.')
    return quedan + [nuevo]


def escribir_cambios(cambios, cobros, pagos):
    """Cada cambio en palabras. Lo de alguien que ya no está en estos días no se muestra ni se aplica."""
    nombres = {f['clave']: (f['quien'], lado) for lado, grupos in (('cobro', cobros), ('pago', pagos)) for g in grupos for f in g['filas']}
    escritos = []
    for n, c in enumerate(cambios):
        if c['que'] == 'nuevo':
            texto = f"{'Entran' if c['signo'] > 0 else 'Salen'} {mostrar(Decimal(c['importe']), 'n', 'ARS')} el {date.fromisoformat(c['dia']):%d/%m}" + ', todos los meses' * c['mensual']
        elif c['clave'] in nombres:
            quien, lado = nombres[c['clave']]
            texto = f"{quien}: {dict(CUANDO).get(c['cuando']) or ('no paga' if lado == 'cobro' else 'no se le paga')}"
        else:
            continue
        escritos.append(dict(n=n, texto=texto, cambio=c))
    return escritos
