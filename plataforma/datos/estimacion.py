"""Cuánto entraría si se sigue vendiendo, y cuánto se habría acertado con la misma cuenta en el pasado.

No es lo que ya se sabe: por eso va aparte y siempre con su error al lado. El ritmo es el menor entre las últimas 4 semanas y las últimas 8:
después de un pico no lo da por eterno, y después de una caída la toma enseguida.
"""
from calendar import monthrange
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from statistics import median

from django.db.models import Count, Sum
from django.utils import timezone

from . import models as m
from .cargas import normalizar
from .resumen import ventas_atrasadas
from .resumen_mes import bruto_valido
from .tablas import importe

VENTANAS = (28, 56)     # Semanas enteras: así todas tienen los mismos lunes y los mismos domingos.
PRUEBAS_MINIMAS = 12
ATRASO_MAXIMO = 3       # Con datos más viejos que esto, el ritmo ya no es el de ahora.
HISTORIA = 400
MESES_DESCUENTO = 6
MONEDA = 'ARS'
CERO, CENTAVO = Decimal(0), Decimal('0.01')


def redondear(valor):
    return valor.quantize(CENTAVO, ROUND_HALF_UP)


def es_descuento():
    """Lo que Mercado Pago debita sin una venta vinculada. Suele ser publicidad y cargos de Mercado Libre, pero también puede ser un pago hecho con esa plata:
    por eso el débito que sale de acá se muestra como un supuesto."""
    return dict(fuente='mp_movimientos.csv', descripcion='SETTLEMENT', referencia='', monto__lt=0, moneda=MONEDA)


def cobros(cliente, hoy):
    """Lo cobrado por día y por demora en liberarse, ya sin devoluciones ni reclamos: {(día, demora, días que tardó en saberse): importe}."""
    zona, filas = timezone.get_default_timezone(), defaultdict(Decimal)
    base = m.Movimiento.objects.filter(cliente=cliente, moneda=MONEDA, fuente='mp_movimientos.csv', liberado_en__isnull=False,
                                       fecha__gt=hoy - timedelta(days=HISTORIA), fecha__lt=hoy)
    for dia, libera, acreditada, monto in base.exclude(**es_descuento()).values_list('fecha', 'liberado_en', 'fecha_acreditacion', 'monto'):
        filas[dia, max((timezone.localtime(libera, zona).date() - dia).days, 0), max(((acreditada or dia) - dia).days, 0)] += monto
    return dict(filas)


def ventas(cliente, hoy):
    """Las ventas de cada día, con el mismo criterio que «Ventas» de El mes."""
    zona, filas = timezone.get_default_timezone(), defaultdict(Decimal)
    al_empezar = lambda dia: timezone.make_aware(datetime.combine(dia, time.min), zona)
    for venta in m.Venta.objects.filter(cliente=cliente, moneda=MONEDA, fecha__gte=al_empezar(hoy - timedelta(days=HISTORIA)),
                                        fecha__lt=al_empezar(hoy)).prefetch_related('items'):
        filas[timezone.localtime(venta.fecha, zona).date(), 0] += bruto_valido(venta)
    return dict(filas)


def ritmo(filas, corte, dias, ultimo=None, demora=0):
    """Qué entraría cada día después del corte, como si cada día se repitiera el promedio. Solo mira días anteriores al corte, y de esos solo lo que en el corte ya se sabía.

    Una venta de hoy que tarda 10 días en liberarse, repetida todos los días, recién suma a partir del día 11."""
    fin, opciones = min(corte - timedelta(days=1), ultimo or corte), []
    for ventana in VENTANAS:
        por_dia = [CERO] * (dias + 1)
        for (dia, tarda, *sabido), monto in filas.items():
            if dia + timedelta(days=sum(sabido)) <= corte and fin - timedelta(days=ventana) < dia <= fin and tarda + demora < dias:
                por_dia[tarda + demora + 1] += monto
        for n in range(1, dias + 1):
            por_dia[n] += por_dia[n - 1]
        opciones.append([v / ventana for v in por_dia])
    return min(opciones, key=sum)


def probar(filas, ultimo, dias):
    """Se para en cada semana pasada, estima con lo que se sabía ese día y lo compara con lo que pasó. De la más nueva a la más vieja."""
    primero, corte, pruebas = min(dia for dia, *_ in filas), ultimo - timedelta(days=dias), []
    while corte - timedelta(days=max(VENTANAS)) >= primero:
        estimado, limite = sum(ritmo(filas, corte, dias)), corte + timedelta(days=dias)
        if estimado > 0:
            pruebas.append(dict(corte=corte, estimado=estimado, real=sum(
                (v for (dia, tarda, *_), v in filas.items() if dia > corte and dia + timedelta(days=tarda) <= limite), CERO)))
        corte -= timedelta(days=7)
    return pruebas


def estimar(filas, hoy, dias, demora=0):
    """Lo que entraría en los próximos días y su acierto, o el motivo por el que no se puede estimar."""
    if not filas or dias < 1:
        return dict(motivo='Todavía no hay ventas para estimar.')
    ultimo = max(dia for dia, *_ in filas)
    if (hoy - ultimo).days > ATRASO_MAXIMO:
        return dict(motivo=f'Lo último que se bajó es del {ultimo:%d/%m/%Y}: con datos viejos no se estima.')
    pruebas = probar(filas, ultimo, dias)
    por_dia = ritmo(filas, hoy, dias, ultimo, demora)
    real = sum((p['real'] for p in pruebas), CERO)
    if len(pruebas) < PRUEBAS_MINIMAS or real <= 0:
        return dict(motivo='Todavía no hay historia suficiente para medir si la estimación acierta.')
    if sum(por_dia) <= 0:
        return dict(motivo='En las últimas semanas no entró plata por ventas: no hay ritmo para proyectar.')
    piso = max(min(p['real'] / p['estimado'] for p in pruebas), CERO)
    return dict(motivo='', por_dia=por_dia, total=sum(por_dia), piso=min(piso, Decimal(1)), pruebas=pruebas,
                error=sum(abs(p['real'] - p['estimado']) for p in pruebas) / real)


def descuento_mensual(cliente, hoy, hasta):
    """El débito de Mercado Libre del mes que viene, según la publicidad de este. Devuelve None si no se puede estimar o no hace falta."""
    mes = lambda dia: dia.replace(day=1)
    antes = lambda dia: mes(mes(dia) - timedelta(days=1))
    largo = lambda dia: monthrange(dia.year, dia.month)[1]
    publicidad = {}
    for fila in m.PublicidadDiaria.objects.filter(cliente=cliente, moneda=MONEDA, fecha__lt=hoy).values('fecha__year', 'fecha__month').annotate(
            total=Sum('costo'), dias=Count('fecha', distinct=True)):
        publicidad[hoy.replace(year=fila['fecha__year'], month=fila['fecha__month'], day=1)] = (fila['total'], fila['dias'])
    debitos = defaultdict(list)
    for dia, monto in m.Movimiento.objects.filter(cliente=cliente, fecha__lte=hoy, **es_descuento()).values_list('fecha', 'monto'):
        debitos[mes(dia)].append((-monto, dia.day))

    # Cuánto pesó el débito de cada mes sobre la publicidad del anterior. El mes en curso cuenta cuando ya pasó la fecha habitual.
    veces, dias = [], []
    for inicio in sorted(debitos, reverse=True):
        costo, cargados = publicidad.get(antes(inicio), (CERO, 0))
        if costo > 0 and cargados == largo(antes(inicio)) and (inicio < mes(hoy) or hoy.day >= 20) and len(veces) < MESES_DESCUENTO:
            veces.append(sum(v for v, _ in debitos[inicio]) / costo)
            dias.append(max(debitos[inicio])[1])
    if len(veces) < 3:
        return None
    peso, dia_habitual = median(veces), int(median(dias))

    de_ml = [d for d in m.Carga.objects.filter(cliente=cliente, solapa='Deudas').values_list('datos', flat=True) if normalizar(d.get('acreedor')).startswith('MERCADO LIBRE')]
    for inicio in (mes(hoy), mes(mes(hoy) + timedelta(days=32))):
        fecha = inicio.replace(day=min(dia_habitual, largo(inicio)))
        costo, cargados = publicidad.get(antes(inicio), (CERO, 0))
        # Un mes sin terminar se completa con su propio promedio; con pocos días no alcanza para decir nada.
        completo = costo * largo(antes(inicio)) / cargados if cargados >= 7 else CERO
        esperado = completo * peso
        # Un débito grande es el del mes. Si vino en partes, falta el resto.
        vinieron = [v for v, _ in debitos.get(inicio, [])]
        falta = CERO if max(vinieron, default=CERO) >= esperado / 2 else esperado - sum(vinieron)
        # La deuda puede cargarse con fecha del mes de los avisos o del siguiente, que es cuando se debita.
        cargado = any(d['fecha'].startswith(f'{antes(inicio):%Y-%m}') or (d.get('vencimiento') or d['fecha']).startswith(f'{inicio:%Y-%m}') for d in de_ml)
        if hoy < fecha <= hasta and falta > 0 and not cargado:
            return dict(fecha=fecha, importe=-redondear(falta), en_partes=falta < esperado, publicidad=redondear(completo), veces=peso, meses=len(veces),
                        a_medias=cargados < largo(antes(inicio)))
    return None


def porciento(valor):
    return int((valor * 100).to_integral_value(ROUND_HALF_UP))


def acierto(e, dias):
    """Lo que hay que saber antes de creerle: el error habitual, la peor vez y una prueba de cada cuatro para mirar."""
    pesos = lambda v: importe(redondear(v), MONEDA)['corto']
    return dict(pruebas=len(e['pruebas']), error=porciento(e['error']), piso=porciento(e['piso']), dias=dias,
        filas=[dict(desde=p['corte'] + timedelta(days=1), hasta=p['corte'] + timedelta(days=dias), estimado=pesos(p['estimado']), real=pesos(p['real']),
                    diferencia=f"{porciento(p['real'] / p['estimado'] - 1):+d}%".replace('+0%', '0%'), menos=p['real'] < p['estimado']) for p in e['pruebas'][::4]])


def con_ventas_nuevas(cliente, hoy, dias, demora=0):
    """La sección de «Caja»: `dias` son los de la proyección con lo que ya se sabe, que no se tocan."""
    plazo = len(dias) - 1
    e = estimar(cobros(cliente, hoy), hoy, plazo, demora)
    if e['motivo']:
        return e
    descuento = descuento_mensual(cliente, hoy, dias[-1]['fecha'])
    columnas = []
    for nombre, parte in (('Si se vende como ahora', Decimal(1)), ('Como la peor vez', e['piso'])):
        suma, saldos = CERO, []
        for d, entra in zip(dias, e['por_dia']):
            suma += entra * parte
            saldos.append((d['termina'] + suma + (descuento['importe'] if descuento and d['fecha'] >= descuento['fecha'] else CERO), d['fecha']))
        justo = min(saldos)
        columnas.append(dict(nombre=nombre, nuevas=importe(redondear(suma), MONEDA), queda=importe(redondear(saldos[-1][0]), MONEDA),
                             justo=dict(importe(redondear(justo[0]), MONEDA), fecha=justo[1])))
    return dict(motivo='', columnas=columnas, acierto=acierto(e, plazo), descuento=descuento and dict(
        descuento, texto=importe(descuento['importe'], MONEDA), publicidad=importe(descuento['publicidad'], MONEDA)['corto'],
        veces=str(descuento['veces'].quantize(CENTAVO, ROUND_HALF_UP)).replace('.', ',')))


def cierre_del_mes(cliente, hoy, vendido):
    """Con cuánto cerraría «Ventas» el mes en curso. `vendido` es el número que ya muestra «El mes»."""
    faltan = monthrange(hoy.year, hoy.month)[1] - hoy.day
    if vendido is None or not faltan:
        return None
    # Con un canal parado el ritmo sería el de los otros solos.
    if viejas := ventas_atrasadas(cliente, hoy, ATRASO_MAXIMO, hoy - timedelta(days=max(VENTANAS))):
        return dict(motivo=f"No se estima: {' y '.join(f'las ventas de {canal} llegan hasta el {dia:%d/%m/%Y}' for canal, dia in viejas)}.")
    e = estimar(ventas(cliente, hoy), hoy, faltan)
    if e['motivo']:
        return e
    cifras = lambda parte: dict(suma=importe(redondear(e['total'] * parte), MONEDA), cierra=importe(redondear(vendido + e['total'] * parte), MONEDA))
    return dict(motivo='', dias=faltan, ahora=cifras(Decimal(1)), peor=cifras(e['piso']), acierto=acierto(e, faltan))
