"""«Esperado y real»: cada día se guarda lo que se esperaba de la caja, y después se compara con lo que pasó.

La diferencia se explica con lo que se sabe: lo que tenía que entrar y sigue pendiente, lo que había que pagar y no se pagó, y el resto.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from . import models as m
from .compromisos import nombre_simple

CERO = Decimal(0)
PLAZOS = (7, 15, 30)


def fotografiar(cliente, hoy):
    """Una por día. Devuelve si guardó una nueva."""
    from .caja_futura import proyectar, reunir
    from .gestion import por_cobrar, por_pagar
    if m.FotoCaja.objects.filter(cliente=cliente, dia=hoy).exists():
        return False
    r = reunir(cliente, hoy)
    if r is None:
        return False
    dias, _ = proyectar(r['grupo']['total'], r['eventos'], r['tasa'], hoy)
    sumas = defaultdict(Decimal)
    for d in dias:
        for e in d['eventos']:
            # Lo vencido viene junto: se guarda de quién es cada parte.
            for quien, pesos in ([(q, sum(x)) for q, x in e['partes'].items()] if e.get('partes') else [(e['quien'], e['pesos'])]):
                sumas[d['fecha'].isoformat(), quien, e['pesos'] > 0] += pesos
    # Cada cosa pendiente, con su número: después se sabe si es la misma o una nueva del mismo cliente por igual importe.
    pendientes = [[entra, x['origen'], x['clave'], str(f['importe'])] for entra, filas in ((True, por_cobrar(cliente, hoy)), (False, por_pagar(cliente, hoy))) for f in filas if f['clave'] for x in (f, *f['gemelos'])]
    datos = dict(pendientes=pendientes, tasa=str(r['tasa'] or ''), empieza=str(r['grupo']['total']), saldo_del=r['grupo']['ultimo'].isoformat(), dias=[[d['fecha'].isoformat(), str(d['termina'])] for d in dias],
                 eventos=[[dia, quien, str(pesos)] for (dia, quien, _), pesos in sumas.items()])
    return m.FotoCaja.objects.get_or_create(cliente=cliente, dia=hoy, defaults=dict(datos=datos))[1]


def elegir(cliente, hoy, plazo):
    """La foto más cercana a hace tantos días. La de hoy no tiene con qué compararse."""
    fotos = list(m.FotoCaja.objects.filter(cliente=cliente, dia__lt=hoy, dia__gte=hoy - timedelta(days=PLAZOS[-1])).values_list('dia', flat=True))
    dia = min(fotos, key=lambda d: (abs((hoy - d).days - plazo), d), default=None)
    return m.FotoCaja.objects.get(cliente=cliente, dia=dia) if dia else None


def comparar(cliente, hoy, foto):
    from .gestion import por_cobrar, por_pagar
    from .inicio import cajas
    grupo = next((g for g in cajas(cliente, hoy) if g['moneda'] == 'ARS' and g['total'] is not None), None)
    if grupo is None:
        return None
    # El saldo de hoy es el del último día informado: lo que se esperaba se mira en ese mismo día.
    hasta = max(min(grupo['ultimo'], hoy), foto.dia)
    esperado = dict(foto.datos['dias']).get(hasta.isoformat())
    if esperado is None or hasta == foto.dia or foto.datos['saldo_del'] == grupo['ultimo'].isoformat():
        return dict(esperando=True, foto=foto.dia)
    esperaba = {True: defaultdict(Decimal), False: defaultdict(Decimal)}
    nombres = {}
    for dia, quien, pesos in foto.datos['eventos']:
        if date.fromisoformat(dia) <= hasta:
            esperaba[Decimal(pesos) > 0][nombre_simple(quien)] += abs(Decimal(pesos))
            nombres.setdefault(nombre_simple(quien), quien)
    falta, tasa = {}, Decimal(foto.datos['tasa'] or 0)
    estaban = {(entra, origen, clave): Decimal(importe) for entra, origen, clave, importe in foto.datos['pendientes']}
    for entra, filas in ((True, por_cobrar(cliente, hoy)), (False, por_pagar(cliente, hoy))):
        sigue = defaultdict(Decimal)
        for f in filas:
            # Lo que ya estaba vencido de un cliente no se esperaba cobrar; lo vencido con un proveedor, sí se restaba.
            antes = next((estaban[entra, x['origen'], x['clave']] for x in (f, *f['gemelos']) if (entra, x['origen'], x['clave']) in estaban), None)
            if antes is not None and f['fecha'] and f['fecha'] <= hasta and (not entra or f['fecha'] >= foto.dia):
                sigue[nombre_simple(f['quien'])] += min(f['importe'], antes) * (1 if f['moneda'] == 'ARS' else tasa)
        falta[entra] = sorted(((nombres[q], min(v, sigue[q])) for q, v in esperaba[entra].items() if sigue[q] > 0), key=lambda x: -x[1])
    real, previsto = grupo['total'], Decimal(esperado)
    no_entro, no_salio = (sum((v for _, v in falta[k]), CERO) for k in (True, False))
    return dict(foto=foto.dia, hasta=hasta, esperado=previsto, real=real, diferencia=real - previsto, no_entro=falta[True], no_salio=falta[False], suma_no_entro=no_entro, suma_no_salio=no_salio,
                otros=real - previsto + no_entro - no_salio)
