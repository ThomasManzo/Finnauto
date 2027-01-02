"""Pantalla de Inicio: reúne lo que ya está guardado. Los números del mes salen de «El mes», no se recalculan."""
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256

from django.db.models import F, Max, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from . import models as m
from .bancos import acuerdos_por_vencer, cuentas_propias, normalizar, segun_banco, sin_repetir
from .compromisos import con_fecha, hay_listas
from .cruce import aviso_guardado, tiene_cruce
from .cuentas import resumen_inicio, tiene_tango
from .gastos import efectivo
from .gestion import COMPROBANTE, Marcas, por_cobrar, por_su_cuenta
from .estado_bajadas import FUENTES, panel_bajadas
from .resumen import CANALES, MESES, bajada_entera, cubierto, limite_cobertura, nombre_mes, pantalla_mes, sin_huecos
from .resumen_mes import resumen_ventas
from .tablas import importe, mostrar

DIAS_GRAFICO = 30
DIAS_AVISO = 7
AVISOS_A_LA_VISTA = 6
DIAS_ACUERDO = 30  # Renovar un descubierto lleva tiempo.
# El mismo dato que usa «El mes» como saldo de cada banco: lo que se puede usar hoy, sin lo que falta liberar.
SALDOS = {'Galicia': ('galicia_saldo.csv', 'saldo'), 'Mercado Pago': ('mp_saldo.csv', 'disponible')}
# Qué se ve mal si falta cada archivo.
_BANCO, _TANGO = ('la caja', 'el cash flow', 'el mes'), ('el cash flow', 'los pagos y cobros')
AFECTA = {'galicia_movimientos.csv': _BANCO, 'galicia_saldo.csv': ('la caja', 'el cash flow'), 'mp_movimientos.csv': ('el cash flow',), 'mp_saldo.csv': ('la caja', 'el cash flow'), 'mp_liberaciones.csv': ('el mes',),
          'ml_ventas.csv': ('el mes', 'las ventas', 'los márgenes', 'el stock'), 'tn_ordenes.csv': ('el mes', 'las ventas', 'los márgenes', 'el stock'), 'ml_publicidad.csv': ('el mes',), 'dolar.csv': ('lo que está en dólares', 'los márgenes'),
          # Estos llegan con el nombre que se ve en «Conexiones».
          'Movimientos': _BANCO, 'Extractos de': _BANCO, 'Cierres de caja': _BANCO, 'Saldos': ('la caja', 'el cash flow'), 'A cobrar': _TANGO, 'A pagar': _TANGO, 'Cheques': _TANGO, 'Ventas': ('las ventas',)}
YA_LLEGO = {'nacionalizado', 'recibido', 'entregado', 'cancelado', 'anulado'}
NOMBRES_MES = (('venta_sin_canceladas_ni_devueltas', 'Venta bruta'), ('neto_cobrado_total', 'Ventas menos gastos operativos'), ('caja_consolidada_neto', 'Ingresos menos egresos'))
# Entre comprar y vender dólares nunca hay tanta diferencia: si la hay, el que publica la cotización la cargó mal.
BRECHA_CREIBLE = Decimal('1.10')
SIN_VENDER, SIN_CARGAR = 3, 7  # Días seguidos sin ventas que todavía se creen: en un archivo suelto y en el mostrador, que se carga a mano.
# El nombre como lo escribe cada fuente, sin acentos: (archivo del logo, cómo se muestra).
LOGOS = {'GALICIA': ('galicia', 'Galicia'), 'MERCADO PAGO': ('mercadopago', 'Mercado Pago'), 'MERCADO LIBRE': ('mercadolibre', 'Mercado Libre'), 'BBVA': ('bbva', 'BBVA'),
         'NACION': ('nacion', 'Nación'), 'MACRO': ('macro', 'Macro'), 'CORRIENTES': ('corrientes', 'Corrientes'), 'TIENDANUBE': ('tiendanube', 'Tiendanube')}
TIPOS_DOLAR = (('oficial', 'Dólar oficial'), ('mep', 'Dólar MEP'), ('blue', 'Dólar blue'))


def plata(texto):
    """Marca un importe para que el ojo de arriba lo tape."""
    return format_html('<span class="plata">{}</span>', texto)


def dia_y_mes(fecha):
    return f'{fecha.day} de {MESES[fecha.month - 1].lower()}'


def dia_corto(fecha):
    return f'{fecha.day} {MESES[fecha.month - 1][:3].lower()}'


def corto(valor, moneda):
    """En las frases alcanza con millones; el importe completo siempre está en la misma pantalla o en El mes."""
    if abs(valor) < 1_000_000:
        return mostrar(valor.quantize(Decimal(1), ROUND_HALF_UP), 'n', moneda).removesuffix(',00')
    millones = (valor / 1_000_000).quantize(Decimal('0.1'), ROUND_HALF_UP)
    texto = mostrar(millones, 'n', moneda).removesuffix(',00')
    return (texto[:-1] if ',' in texto else texto) + (' millón' if abs(millones) == 1 else ' millones')


def cajas(cliente, hoy):
    """Caja de cada moneda. Un día sin saldo informado repite el último de esa cuenta."""
    grupos = []
    cuentas = m.Cuenta.objects.filter(cliente=cliente, entidad__in=SALDOS).order_by('moneda', 'entidad', 'identificador')
    por_moneda = defaultdict(list)
    for cuenta in cuentas:
        fuente, campo = SALDOS[cuenta.entidad]
        saldos = dict(m.SaldoDiario.objects.filter(
            cliente=cliente, cuenta=cuenta, moneda=cuenta.moneda, fuente=fuente, fecha__lte=hoy,
        ).exclude(**{campo: None}).order_by('fecha').values_list('fecha', campo))
        por_moneda[cuenta.moneda].append(dict(cuenta=cuenta, saldos=saldos))
    for filas in por_moneda.values():
        entidades = [f['cuenta'].entidad for f in filas]
        for f in filas:
            c = f['cuenta']
            f['nombre'] = f'{c.entidad} {c.identificador}' if entidades.count(c.entidad) > 1 else c.entidad
            # El nombre cambia si aparece otra cuenta del mismo banco. Esto no.
            f['ids'] = [f'{c.entidad} {c.identificador}']
    propias, sueltos = cuentas_propias(cliente, hoy)
    dobles = sin_repetir(por_moneda['ARS'], propias) if propias else []
    if propias:
        por_moneda['ARS'] += propias
    for moneda in m.Moneda.values:
        if caja := efectivo(cliente, hoy, moneda):
            por_moneda[moneda].append(caja)
    for moneda, filas in por_moneda.items():
        con_dato = [(f, f['saldos'], sorted(f['saldos'])) for f in filas if f['saldos']]
        grupo = dict(moneda=moneda, faltan=[f['nombre'] for f in filas if not f['saldos']], sueltos=sueltos if moneda == 'ARS' else [], dobles=dobles if moneda == 'ARS' else [], total=None, cuentas=[])
        grupos.append(grupo)
        if not con_dato:
            continue
        ultimo = max(fechas[-1] for _, _, fechas in con_dato)
        dias = [ultimo - timedelta(days=n) for n in range(DIAS_GRAFICO, -1, -1)]
        serie, repite = [], set()
        for dia in dias:
            lugares = [(saldos, fechas, bisect_right(fechas, dia)) for _, saldos, fechas in con_dato]
            # La caja que se lleva acá, un día sin movimientos está quieta: no le falta el dato.
            quietas = [bool(c.get('desde') and dia >= c['desde']) for c, _, _ in con_dato]
            # Si una cuenta todavía no tenía saldo, sumar solo las otras mostraría un salto que no existió.
            total = sum((s[f[n - 1]] for s, f, n in lugares), Decimal(0)) if all(n for _, _, n in lugares) else None
            if total is not None and any(f[n - 1] != dia and not quieta for (_, f, n), quieta in zip(lugares, quietas)):
                repite.add(dia)
            serie.append((dia, total))
        # El primero de la lista es solo para comparar: el gráfico muestra los 30 de después.
        repite.discard(dias[0])
        grupo.update(total=serie[-1][1], ultimo=ultimo, hace_un_mes=serie[0][1], repetidos=len(repite), repite=repite, serie=serie[1:],
                     cuentas=[dict(nombre=c['nombre'], ids=c['ids'], detras=[(c['nombre'], c['ids'], s)], valor=mostrar(s[f[-1]], 'n', moneda), fecha=f[-1], caja=c.get('caja'), aca=c.get('aca', False), importe=s[f[-1]], cierre=c.get('cierre'),
                                   # Contra hoy: si todo se atrasó a la par, comparar entre ellas no lo mostraría.
                                   hasta=max(f[-1], c.get('hasta') or f[-1]), vieja=(hoy - max(f[-1], c.get('hasta') or f[-1])).days > DIAS_AVISO, limite=limite(s[f[-1]], c.get('descubierto'), moneda)) for c, s, f in con_dato])
        grupo['cuentas'] = juntar_efectivo(grupo['cuentas'], moneda)
    return grupos


def juntar_efectivo(cuentas, moneda):
    """Las cajas en efectivo van juntas: los pases de una a otra no siempre se registran, y por separado una puede dar negativa sin que falte plata."""
    efectivo = [c for c in cuentas if c['caja']]
    if len(efectivo) < 2:
        return cuentas
    # La fecha es la de la más atrasada: una caja al día no puede tapar a otra que no se cargó.
    fecha = min(c['hasta'] for c in efectivo)
    suma = sum(c['importe'] for c in efectivo)
    juntas = dict(nombre='Cajas en efectivo', ids=['efectivo'], detras=[x for c in efectivo for x in c['detras']], valor=mostrar(suma, 'n', moneda), importe=suma, fecha=fecha, hasta=fecha, caja=True, cierre=min((c['cierre'] for c in efectivo)),
                  vieja=any(c['vieja'] for c in efectivo), aca=False, limite=None, partes=[(c['nombre'], c['valor']) for c in efectivo])
    return [c for c in cuentas if not c['caja']] + [juntas]


def limite(saldo, descubierto, moneda):
    """Cuánto queda hasta el límite acordado con el banco. Es crédito, no plata propia: se dice y no se suma."""
    if descubierto is None:
        return None
    queda = saldo + descubierto
    usado = int(max(-saldo, 0) / descubierto * 100) if descubierto else 0
    return dict(pasado=queda < 0, texto=mostrar(abs(queda), 'n', moneda), usado=usado, ancho=min(usado, 100))


def reconocer(nombre):
    """De «Galicia 123-4» saca el logo, el banco y el número, para mostrarlos por separado."""
    simple = normalizar(nombre)
    for clave, (logo, entidad) in LOGOS.items():
        if simple == clave or simple.startswith(clave + ' '):
            return dict(logo=logo, entidad=entidad, numero=' '.join(nombre.split())[len(clave):].strip())
    return dict(logo='', entidad=nombre, numero='')


def marca_de(nombre):
    return sha256(nombre.encode()).hexdigest()[:10]


def presentar_caja(grupo, hoy, previsto=None):
    """Lo que la pantalla dibuja: un solo recorrido, con lo que pasó, hoy y lo previsto. «Hoy» es el saldo real, no el del cierre previsto."""
    moneda, total = grupo['moneda'], grupo['total']
    grupo['titulo'] = {'ARS': 'Caja', 'USD': 'Caja en dólares'}.get(moneda, f'Caja en {moneda}')
    if total is None:
        return grupo
    grupo['importe'] = importe(total, moneda)
    if grupo['hace_un_mes'] is not None:
        cambio = total - grupo['hace_un_mes']
        grupo['cambio'] = format_html('{} {} en 30 días', plata(importe(abs(cambio), moneda)['corto']), 'más' if cambio > 0 else 'menos') if cambio else 'Igual que hace 30 días'
        grupo['tono'] = 'sube' if cambio > 0 else 'baja' if cambio < 0 else ''
    for c in grupo['cuentas']:
        # Dos cuentas se distinguen por esta marca y no por su número, que no tiene por qué quedar guardado en el navegador.
        c.update(reconocer(c['nombre']), clave=marca_de(c['nombre']), dias=(hoy - c['hasta']).days, negativo=c['importe'] < 0)
    grupo['con_numero'] = any(c['numero'] for c in grupo['cuentas'])
    grupo['con_limite'] = any(c['limite'] for c in grupo['cuentas'])
    # Del último saldo hasta hoy no hay nada nuevo: se repite, como en el total.
    pasado = [(d, v, d in grupo['repite']) for d, v in grupo['serie'] if d < hoy] + [(grupo['ultimo'] + timedelta(days=n), total, True) for n in range(1, (hoy - grupo['ultimo']).days)]
    futuro = [(d['fecha'], d['termina']) for d in (previsto or [])[1:]]
    # Si el último saldo no es de hoy, el gráfico lo dice al lado de «Hoy».
    grupo['recorrido'] = dict(hoy=len(pasado), saldo=None if grupo['ultimo'] == hoy else dia_corto(grupo['ultimo']), puntos=[(d.isoformat(), None if v is None else float(v)) for d, v in [*((d, v) for d, v, _ in pasado), (hoy, total), *futuro]])
    grupo['id_datos'] = f'recorrido-{moneda}'
    grupo['dias'] = [dict(fecha=d, texto='Sin dato' if v is None else mostrar(v, 'n', moneda), repite=repite) for d, v, repite in [*pasado, (hoy, total, grupo['ultimo'] != hoy or hoy in grupo['repite'])]][::-1]
    grupo['previsto'] = [dict(fecha=d, texto=mostrar(v, 'n', moneda), negativo=v < 0) for d, v in futuro]
    return grupo


def por_liberar(cliente, grupos, hoy):
    """Lo que Mercado Pago todavía no liberó, con la misma cuenta que usa «Caja». Va al lado de la caja, nunca sumado. Un cero se muestra: es distinto de no saber."""
    from .caja_futura import sin_liberar  # Esa pantalla usa funciones de esta.
    for g in grupos:
        filas = list(sin_liberar(cliente, hoy, g['moneda']))
        g['liberar'] = [dict({} if cobros is None else importe(cobros.aggregate(suma=Sum('monto'))['suma'] or Decimal(0), g['moneda']), sin_dato=cobros is None,
                             cuenta=cuenta.identificador if len(filas) > 1 else '', desde=desde) for cuenta, desde, cobros in filas]


def dolares(cliente, hoy):
    """La última cotización creíble de cada tipo y la anterior del mismo archivo, para decir cuánto cambió."""
    encontrados = []
    for tipo, nombre in TIPOS_DOLAR:
        filas = m.Cotizacion.objects.filter(cliente=cliente, tipo=tipo, moneda_base='USD', moneda='ARS', fecha__lte=hoy)
        rara = filas.order_by('-fecha', 'origen', 'pk').first()
        # Ni una venta en cero, ni una compra más cara que la venta, ni las dos demasiado lejos.
        filas = filas.filter(venta__gt=0).exclude(compra__lte=0).exclude(compra__gt=F('venta')).exclude(compra__gt=0, venta__gt=F('compra') * BRECHA_CREIBLE)
        ultima = filas.order_by('-fecha', 'origen', 'pk').first()
        if ultima is None:
            continue
        anterior = filas.filter(origen=ultima.origen, fecha__lt=ultima.fecha).order_by('-fecha').first()
        cambio = ''
        if anterior and anterior.venta:
            diferencia = ((ultima.venta / anterior.venta - 1) * 100).quantize(Decimal('0.1'), ROUND_HALF_UP)
            cambio = ('sin cambios' if not diferencia else
                      f"{'subió' if diferencia > 0 else 'bajó'} {abs(diferencia)}%".replace('.', ','))
        if rara.fecha > ultima.fecha:
            cambio = f'el del {rara.fecha:%d/%m} vino mal y no se usa'
        encontrados.append(dict(tipo=tipo, nombre=nombre, fila=ultima, cambio=cambio))
    return encontrados


def pagos(cliente, hoy):
    """Lo que falta pagar: deudas sin marcar como pagadas, comprobantes cargados acá y pagos de contenedores marcados «previsto», sin lo que se marcó en «Por pagar».
    Una deuda con fecha de pago y sin marcar como pagada se contradice: se suma igual, y se avisa al lado del total."""
    lista, marcas = [], Marcas(cliente, hoy)
    filas = list(m.Carga.objects.filter(cliente=cliente, solapa__in=('Deudas', 'Contenedor_pagos')).values_list('solapa', 'clave', 'datos'))
    filas += [(COMPROBANTE, str(c.pk), dict(acreedor=c.quien, concepto=c.concepto, importe=c.importe, moneda=c.moneda, vencimiento=c.vence.isoformat(), pagada=False, propio=c.tipo == c.Tipo.PROPIO)) for c in por_su_cuenta(cliente, hoy)]
    for origen, clave, d in filas:
        deuda = origen != 'Contenedor_pagos'
        if (d.get('pagada') is not False) if deuda else str(d.get('estado') or '').strip().casefold() != 'previsto':
            continue
        figura = Decimal(d['importe'])
        queda = marcas.queda(origen, clave, figura)
        if figura and not queda:
            continue
        fecha = d.get('vencimiento' if deuda else 'fecha')
        vencia, previsto = datetime.fromisoformat(fecha).date() if fecha else None, marcas.dia(origen, clave)
        lista.append(dict(fecha=previsto or vencia, vencia=vencia, previsto=previsto, origen=origen, clave=clave, figura=figura, moneda=str(d['moneda']).strip().upper(),
            contradice=deuda and bool(d.get('fecha_pago')), cheque=origen == COMPROBANTE and d['propio'],
            importe=queda, deuda=deuda, socios=not deuda and normalizar(d.get('pagado_por')) in ('SOCIOS', 'SOCIO'),
            quien=d['acreedor'] if deuda else f"Contenedor {d['contenedor']}", concepto=d.get('concepto') or 'sin concepto',
            contenedor=None if deuda else d['contenedor']))
    # Lo que no tiene fecha va al final: no se puede saber si es urgente.
    return sorted(lista, key=lambda p: (p['fecha'] is None, p['fecha'] or datetime.max.date(), p['quien']))


def contenedores_en_camino(cliente):
    from .compras import renglones
    filas = [f.datos for f in m.Carga.objects.filter(cliente=cliente, solapa='Contenedores')] + renglones(cliente, 'Contenedores')
    return [d for d in filas if not d.get('llegada_real') and str(d.get('estado') or '').strip().casefold() not in YA_LLEGO]


def en_palabras(dias):
    return 'hoy' if dias == 0 else 'mañana' if dias == 1 else 'ayer' if dias == -1 else \
        f'en {dias} días' if dias > 0 else f'hace {-dias} días'


def afecta(fuentes):
    """Qué números pueden estar incompletos mientras esa bajada no ande."""
    que = {n for f in fuentes for a in getattr(f, 'archivos', ()) for archivo, numeros in AFECTA.items() if a.nombre.startswith(archivo) for n in numeros}
    lista = [n for n in ('la caja', 'el cash flow', 'el mes', 'las ventas', 'los márgenes', 'el stock', 'los pagos y cobros', 'lo que está en dólares') if n in que]
    return f" Puede estar incompleto: {', '.join(lista)}." if lista else ''


def por_resolver(cliente, fuentes, lista_pagos, contenedores, hoy, otros=(), interno=True):
    """Cada aviso dice qué pasa y lleva a donde se ve. Grave = 0, para mirar = 1.
    En la pantalla se ve corto: una etiqueta («chip»), lo importante («cabeza») y una línea («bajada»). La frase entera queda al pasar el mouse."""
    avisos = list(otros)
    # Los archivos y los motivos son nuestros: a la gente del cliente le sirve saber hasta qué día llegan los datos.
    detalle = lambda f: (f'{f.motivo}.' if interno else (f'Los datos llegan al {f.dato_hasta:%d/%m/%Y}. ' if f.dato_hasta else 'Todavía no llegaron datos. ') + 'finauto también lo ve.') + afecta([f])
    for color, grave, chip, uno, varios in (('rojo', 0, 'Sin datos nuevos', 'no se está actualizando', 'fuentes no se están actualizando'),
                                            ('amarillo', 1, 'Datos a revisar', 'necesita una mirada', 'fuentes necesitan una mirada')):
        malas = [f for f in fuentes if f.color == color]
        if malas:
            avisos.append(dict(orden=(grave, hoy), titulo=f'{malas[0].nombre} {uno}' if len(malas) == 1 else f'{len(malas)} {varios}',
                detalle=detalle(malas[0]) if len(malas) == 1 else ', '.join(f.nombre for f in malas) + '.' + afecta(malas),
                chip=chip, cabeza=malas[0].nombre if len(malas) == 1 else f'{len(malas)} conexiones', bajada=detalle(malas[0]) if len(malas) == 1 else ', '.join(f.nombre for f in malas),
                enlace=reverse('conexiones', args=[cliente.codigo]), accion='Ver conexiones'))
    for p in lista_pagos:
        if p['fecha'] is None or (p['fecha'] - hoy).days > DIAS_AVISO:
            continue
        dias = (p['fecha'] - hoy).days
        # Un pago previsto que pasó puede estar hecho y sin marcar: se pide mirarlo, no se lo da por vencido.
        verbo = ('Venció' if dias < 0 else 'Vence') if p['deuda'] else ('Estaba previsto' if dias < 0 else 'Está previsto')
        avisos.append(dict(orden=(0 if p['deuda'] and dias <= 1 else 1, p['fecha']),
            titulo=format_html('{}: {}', p['quien'], plata(mostrar(p['importe'], 'n', p['moneda']))),
            detalle=f"{p['concepto'][:1].upper()}{p['concepto'][1:]}. {verbo} {en_palabras(dias)}, el {dia_y_mes(p['fecha'])}.",
            chip=('Vencido' if dias < 0 and p['deuda'] else f"{'Previsto' if not p['deuda'] else 'Vence'} {en_palabras(dias) if -1 <= dias <= 1 else 'el ' + dia_corto(p['fecha'])}"),
            cabeza=plata(importe(p['importe'], p['moneda'])['corto']), bajada=f"{p['quien']} · {p['concepto']}" + (f" · {dia_corto(p['fecha'])}" if dias < 0 and p['deuda'] else ''),
            contenedor=p.get('contenedor'), enlace=reverse('pago', args=[cliente.codigo, p['origen'], p['clave']]), accion='Ver el pago', lista=reverse('pagos', args=[cliente.codigo]) + '?clase=contenedores'))
        avisos[-1]['junto'] = format_html('{} · {}', avisos[-1]['cabeza'], avisos[-1]['chip'].lower())
        avisos[-1]['resumen'] = format_html('{}: {}', plata(mostrar(p['importe'], 'n', p['moneda'])), avisos[-1]['detalle'])
    for c in contenedores:
        fecha = c.get('llegada_estimada')
        if fecha and datetime.fromisoformat(fecha).date() < hoy:
            fecha = datetime.fromisoformat(fecha).date()
            detalle = f'e esperaba el {dia_y_mes(fecha)} y no tiene llegada cargada.'
            avisos.append(dict(orden=(1, fecha), titulo=f"Contenedor {c['contenedor']}: pasó la fecha de llegada",
                detalle='S' + detalle, resumen='Pasó la fecha de llegada: s' + detalle, contenedor=c['contenedor'],
                chip='Llegada atrasada', cabeza=f"Contenedor {c['contenedor']}", bajada=f'Se esperaba el {dia_corto(fecha)}', junto=f'se esperaba el {dia_corto(fecha)}',
                enlace=reverse('compra', args=[cliente.codigo, c['compra']]) if c.get('compra') else reverse('tabla', args=[cliente.codigo, 'contenedores']), accion='Ver la compra' if c.get('compra') else 'Ver los contenedores'))
    for aviso in avisos:
        aviso['grave'] = aviso['orden'][0] == 0
    return sorted(juntar(avisos), key=lambda a: a['orden'])


def avisos_tango(cliente, tango, hoy):
    """Dos avisos y no uno por comprobante: pueden ser cientos. El detalle está en «Cuentas»."""
    if not tango:
        return []
    enlace = lambda clase: dict(enlace=f"{reverse('pagos', args=[cliente.codigo])}?clase={clase}", accion='Ver por pagar')
    avisos, pagar, propios = [], tango['pagar'], tango['propios']
    if pagar['vencido']:
        varios = pagar['atrasados'] != 1
        avisos.append(dict(enlace('proveedores'), orden=(0, hoy - timedelta(days=pagar['atraso'])), titulo=format_html('Vencido con proveedores: {}', plata(pagar['vencido']['corto'])),
            chip='Vencido', cabeza=plata(pagar['vencido']['corto']), bajada=f"{pagar['atrasados']} comprobante{'s' * varios} de proveedores",
            detalle=f"{pagar['atrasados']} comprobante{'s' * varios} en Tango. El más viejo venció {en_palabras(-pagar['atraso'])}."))
    if propios['semana_numero']:
        avisos.append(dict(enlace('cheques-propios'), orden=(1, propios['proximo']), titulo=format_html('Cheques propios por debitar: {}', plata(propios['semana']['corto'])),
            chip='Próximos 7 días', cabeza=plata(propios['semana']['corto']), bajada='Cheques propios por debitar',
            detalle=f"En los próximos 7 días. El primero, {en_palabras((propios['proximo'] - hoy).days)}."))
    return avisos


def avisos_cobros(cliente, hoy):
    """Lo que los clientes deben y ya venció, y los cheques que hay que mirar. Uno de cada uno: pueden ser decenas."""
    filas, avisos = [f for f in por_cobrar(cliente, hoy) if f['moneda'] == 'ARS'], []
    vencido, cheques = [f for f in filas if f['cuando'] < hoy and not f['aparte']], [f for f in filas if f['aparte']]
    for suyos, chip, bajada in ((vencido, 'Por cobrar', f"{len(vencido)} comprobante{'s' * (len(vencido) != 1)} vencido{'s' * (len(vencido) != 1)} de clientes"),
                                (cheques, 'Revisar', f"{len(cheques)} cheque{'s' * (len(cheques) != 1)} con fecha pasada en cartera")):
        if suyos:
            suma = plata(importe(sum(f['importe'] for f in suyos), 'ARS')['corto'])
            viejo = min(f['cuando'] for f in suyos)
            avisos.append(dict(orden=(1, viejo), titulo=format_html('{}: {}', bajada, suma), detalle=f'El más viejo es del {dia_y_mes(viejo)} de {viejo.year}.', chip=chip, cabeza=suma, bajada=bajada,
                enlace=reverse('cobros', args=[cliente.codigo]), accion='Ver por cobrar'))
    return avisos


def avisos_retenido(cliente, hoy):
    """La plata de ventas que Mercado Pago tiene apartada por un reclamo o una devolución: se destraba respondiendo en Mercado Libre."""
    from .liquidaciones import retenciones  # Usa funciones de «El mes», que usa esta.
    filas = retenciones(cliente)
    if not filas:
        return []
    suma, varias, viejo = plata(importe(sum(f['importe'] for f in filas), 'ARS')['corto']), 's' * (len(filas) != 1), min(f['desde'] for f in filas)
    return [dict(orden=(1, viejo), titulo=format_html('Mercado Pago retiene {}', suma), detalle=f'Por reclamos o devoluciones en {len(filas)} cobro{varias}. Lo más viejo, desde el {dia_y_mes(viejo)}.', chip='Retenido', cabeza=suma,
        bajada=f'Retenido por Mercado Pago, {len(filas)} cobro{varias}', enlace=reverse('liquidaciones', args=[cliente.codigo]) + '#retenido', accion='Ver cuáles')]


def avisos_caja(cliente, hoy, previsto):
    """El día que falta plata y los descubiertos que el banco sacó o que se vencen."""
    from .caja_futura import DIAS, mas_justo  # Esa pantalla usa funciones de esta.
    avisos, peor = [], mas_justo(previsto) if previsto else None
    if peor and peor['termina'] < 0:
        cuando = 'hoy' if peor['fecha'] == hoy else f"el {dia_y_mes(peor['fecha'])}, {en_palabras((peor['fecha'] - hoy).days)}"
        avisos.append(dict(orden=(0, hoy - timedelta(days=36500)), titulo=format_html('Falta plata en los próximos {} días: {}', DIAS, plata(importe(peor['termina'], 'ARS')['corto'])),
            detalle=f'Es el día más justo, {cuando}, con lo que ya se sabe. No cuenta ventas nuevas.',
            chip='Hoy' if peor['fecha'] == hoy else dia_y_mes(peor['fecha']).capitalize(), cabeza=format_html('Faltan {}', plata(importe(abs(peor['termina']), 'ARS')['corto'])), bajada=f'El peor día de los próximos {DIAS}',
            enlace=reverse('caja', args=[cliente.codigo]), accion='Ver cash flow'))
    for d in {d['cuenta']: d for d in segun_banco(cliente, hoy).values()}.values():
        if d['da'] > d['anotado']:
            continue  # Que dé más no es un problema: se ve en «Descubiertos».
        anotado, da = (plata(importe(d[c], 'ARS')['corto']) for c in ('anotado', 'da'))
        avisos.append(dict(orden=(0, d['desde'] or hoy), titulo=format_html('{} bajó el descubierto a {}', d['banco'], da) if d['da'] else format_html('{} ya no da el descubierto', d['banco']),
            detalle=format_html('{}Figura{} {}.', f"Desde el {dia_y_mes(d['desde'])}. " if d['desde'] else '', '' if d['da'] else ' todavía', anotado),
            chip=f"Desde el {dia_corto(d['desde'])}" if d['desde'] else 'Descubierto', cabeza=format_html('{} en vez de {}', da, anotado) if d['da'] else format_html('{} menos', anotado),
            bajada=f"{d['banco']} bajó el descubierto" if d['da'] else f"{d['banco']} ya no da el descubierto", enlace=reverse('descubiertos', args=[cliente.codigo]), accion='Ver descubiertos'))
    for vence, banco, acordado in acuerdos_por_vencer(cliente, hoy, DIAS_ACUERDO):
        faltan = (vence - hoy).days
        avisos.append(dict(orden=(0 if faltan <= DIAS_AVISO else 1, vence), titulo=format_html('{} el descubierto de {}: {}', 'Venció' if faltan < 0 else 'Vence', banco, plata(importe(acordado, 'ARS')['corto'])),
            detalle=f"{'Fue' if faltan < 0 else 'Es'} {en_palabras(faltan)}, el {dia_y_mes(vence)}. Hay que renovar el acuerdo o cubrir la cuenta.",
            chip=f"{'Venció' if faltan < 0 else 'Vence'} el {dia_corto(vence)}", cabeza=plata(importe(acordado, 'ARS')['corto']), bajada=f'Descubierto de {banco}', enlace=reverse('descubiertos', args=[cliente.codigo]), accion='Ver descubiertos'))
    return avisos


def avisos_impuestos(cliente, hoy):
    """Los impuestos con fecha cargada que nadie marcó todavía."""
    from .impuestos_fechas import proximos
    avisos = []
    for x in proximos(cliente, hoy, hoy + timedelta(days=DIAS_AVISO)):
        dias, cuanto = (x['vence'] - hoy).days, plata(importe(x['importe'], 'ARS')['corto']) if x['importe'] is not None else None
        verbo = 'Venció' if dias < 0 else 'Vence'
        avisos.append(dict(orden=(0 if dias <= 1 else 1, x['vence']), titulo=format_html('{}: {}', x['impuesto'], cuanto or 'falta el importe'), detalle=f"De {x['periodo']:%m/%Y}{', aproximado' * x['aproximado']}. {verbo} {en_palabras(dias)}, el {dia_y_mes(x['vence'])}.",
            chip='Vencido' if dias < 0 else f'Vence {en_palabras(dias)}' if dias <= 1 else f"Vence el {dia_corto(x['vence'])}", cabeza=cuanto or 'Falta el importe', bajada=f"{x['impuesto']} de {x['periodo']:%m/%Y}" + ', aproximado' * x['aproximado'],
            enlace=reverse('fechas_impuestos', args=[cliente.codigo]), accion='Ver impuestos'))
    return avisos


def avisos_decidir(cliente, hoy):
    from .propuestas import por_decidir
    filas = sorted(por_decidir(cliente, hoy), key=lambda f: f['propuesta'].dia)
    if not filas:
        return []
    suma = ' y '.join(mostrar(v, 'n', moneda) for moneda, v in sorted(sumar_monedas(filas).items()))
    pagos_ = f"{len(filas)} pago{'s' * (len(filas) > 1)}"
    return [dict(orden=(1, filas[0]['propuesta'].dia), titulo=f'{pagos_} para aprobar', detalle=f'Son {suma}.', chip='Para aprobar', cabeza=plata(suma), bajada=pagos_, enlace=reverse('aprobar', args=[cliente.codigo]), accion='Decidir')]


def avisos_por_mail(cliente, hoy):
    llegadas = list(m.Recibida.objects.filter(cliente=cliente, estado=m.Recibida.Estado.ESPERA).values_list('llego', flat=True))
    if not llegadas:
        return []
    cuantas = f"{len(llegadas)} factura{'s' * (len(llegadas) > 1)}"
    return [dict(orden=(1, timezone.localdate(min(llegadas))), titulo=f'{cuantas} por mail para cargar', detalle=f'La más vieja llegó el {dia_y_mes(timezone.localdate(min(llegadas)))}.', chip='Para cargar', cabeza=cuantas, bajada='Por mail, para cargar', enlace=reverse('por_mail', args=[cliente.codigo]), accion='Cargar')]


def sumar_monedas(filas):
    suma = defaultdict(Decimal)
    for f in filas:
        suma[f['moneda']] += f['importe']
    return suma


def avisos_revisar(cliente, hoy):
    from .fugas import TITULOS, buscar  # Esa pantalla usa funciones de esta.
    lista = buscar(cliente, hoy)
    if not lista:
        return []
    nombres, tipos = dict(TITULOS), list(dict.fromkeys(x['tipo'] for x in lista))
    return [dict(orden=(1, hoy), titulo=f"{len(lista)} cosa{'s' * (len(lista) > 1)} para revisar", detalle='. '.join(nombres[t] for t in tipos) + '.', chip='Para revisar', cabeza=f"{len(lista)} para revisar", bajada=', '.join(nombres[t].lower() if n else nombres[t] for n, t in enumerate(tipos)),
        enlace=reverse('fugas', args=[cliente.codigo]), accion='Revisar')]


def avisos_listas(cliente, hoy):
    """Cuotas o impuestos que la lista da por impagos y se parecen a un débito de una cuenta: alguien tiene que mirarlo."""
    parecen = con_fecha(cliente, hoy)[1] if hay_listas(cliente) else []
    if not parecen:
        return []
    varios, ultimo = len(parecen) != 1, max(f['debito']['fecha'] for f in parecen)
    return [dict(orden=(1, ultimo), titulo=f"Posible{'s' * varios} pago{'s' * varios} detectado{'s' * varios}: {len(parecen)} vencimiento{'s' * varios} que figura{'n' * varios} sin pagar",
        detalle=', '.join(dict.fromkeys(f['quien'] for f in parecen)) + f". Revisar antes de marcarlo{'s' * varios} pagado{'s' * varios}.",
        chip='A confirmar', cabeza=f"{len(parecen)} vencimiento{'s' * varios}", bajada=', '.join(dict.fromkeys(f['quien'] for f in parecen)) + f". Parece{'n' * varios} pagado{'s' * varios}",
        enlace=reverse('pagos', args=[cliente.codigo]) + '?clase=parecen', accion='Revisar')]


def avisos_cheques(cliente, hoy):
    """Cheques propios que el banco ya debitó y siguen figurando pendientes."""
    from .gestion import por_pagar
    if not tiene_tango(cliente) and not m.Comprobante.objects.filter(cliente=cliente, tipo=m.Comprobante.Tipo.PROPIO, borrado_en=None).exists():
        return []
    vistos, avisos = [f for f in por_pagar(cliente, hoy) if f.get('cheque') and f.get('debito')], []
    for seguro in (True, False):  # Con el número es ese cheque; por el importe solo, parece.
        suyos = [f for f in vistos if bool(f['debito'].get('seguro')) == seguro]
        if suyos:
            s, n, quienes = 's' * (len(suyos) != 1), 'n' * (len(suyos) != 1), ', '.join(dict.fromkeys(f['quien'] for f in suyos))
            cuantos = f'{len(suyos)} cheque{s} propio{s}'
            avisos.append(dict(orden=(1, max(f['debito']['fecha'] for f in suyos)), titulo=f'El banco ya debitó {cuantos} que figura{n} pendiente{s}' if seguro else f'{cuantos} parece{n} debitado{s}',
                detalle=f'{quienes}. Falta marcarlo{s} pagado{s}.' if seguro else f'{quienes}. Falta revisarlo{s}.', chip='Falta marcar' if seguro else 'Para revisar', cabeza=cuantos,
                bajada=f"{quienes}. {'Ya debitado' if seguro else 'Parece' + n + ' debitado'}{s}", enlace=reverse('pagos', args=[cliente.codigo]) + '?clase=parecen', accion='Marcar' if seguro else 'Revisar'))
    return avisos


def avisos_cruce(cliente, hoy):
    """Lo que el banco ya movió y en Tango no está. Uno solo: el detalle está en «Cruce»."""
    falta = aviso_guardado(cliente) if tiene_cruce(cliente) else None
    if falta is False:
        return [dict(orden=(2, hoy), titulo='Falta comparar los bancos con Tango', detalle='La cuenta de hoy todavía no se hizo.',
                     chip='Sin comparar', cabeza='Bancos y Tango', bajada='Falta la cuenta de hoy', enlace=reverse('cruce', args=[cliente.codigo]), accion='Comparar')]
    if not falta:
        return []
    varios = falta['cantidad'] != 1
    return [dict(orden=(1, hoy), titulo=format_html('Falta cargar en Tango: {}', plata(importe(falta['importe'], 'ARS')['corto'])),
        detalle=f"{falta['cantidad']} movimiento{'s' * varios} de los bancos, de hace una semana o más.",
        chip='Sin cargar en Tango', cabeza=plata(importe(falta['importe'], 'ARS')['corto']), bajada=f"{falta['cantidad']} movimiento{'s' * varios} de bancos", enlace=reverse('cruce', args=[cliente.codigo]) + f"?mes={falta['mes']:%Y-%m}", accion='Revisar')]


def juntar(avisos):
    """Un solo aviso por contenedor, con todo lo que le pasa. Manda la urgencia del más grave."""
    grupos = defaultdict(list)
    for n, a in enumerate(avisos):
        grupos[normalizar(a['contenedor']) if a.get('contenedor') else n].append(a)
    juntos = []
    for lista in grupos.values():
        lista.sort(key=lambda a: a['orden'])
        aviso = dict(lista[0], lineas=[lista[0]['detalle']], enlaces=[(lista[0]['enlace'], lista[0]['accion'])])
        if len(lista) > 1:
            # Con varios pagos, un botón a la lista y no uno por pago.
            varios = sum(a['accion'] == 'Ver el pago' for a in lista) > 1
            enlaces = dict.fromkeys((a['lista'], 'Ver los pagos') if varios and a['accion'] == 'Ver el pago' else (a['enlace'], a['accion']) for a in lista)
            aviso.update(titulo=f"Contenedor {aviso['contenedor']}", lineas=[a['resumen'] for a in lista], enlaces=list(enlaces),
                         cabeza=f"Contenedor {aviso['contenedor']}", bajada=format_html_join(' · ', '{}', ((a['junto'],) for a in lista)))
        juntos.append(aviso)
    return juntos


def ventas_del_mes(cliente, desde, hasta, canales=None):
    """Usa la misma cuenta que «El mes», con otro corte de días."""
    valores = {}
    zona = timezone.get_default_timezone()

    def anotar(nombre, valor, criterio, **detalle):
        if nombre == 'venta_sin_canceladas_ni_devueltas':
            valores[detalle['moneda']] = valor

    resumen_ventas(anotar, cliente, timezone.make_aware(datetime.combine(desde, time.min), zona),
                   timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min), zona), desde, solo=canales)
    return valores


def canales_comparables(cliente, anterior, primero, corte):
    """Los canales con datos completos en los dos tramos, y los que vendieron en alguno pero no se pueden comparar.
    Un canal al que le falta una parte haría creer que se vendió menos. Si no hay una bajada automática que lo asegure, varios días seguidos sin ventas son días que faltan."""
    tramos, vendio = ((anterior, anterior.replace(day=corte.day)), (primero, corte)), []
    for desde, hasta in tramos:
        por_canal = defaultdict(set)
        for canal, dia in m.Venta.objects.filter(cliente=cliente, moneda='ARS', fecha__date__gte=desde, fecha__date__lte=hasta).values_list('canal', 'fecha__date').distinct():
            por_canal[canal].add(dia)
        vendio.append(por_canal)
    si, no = [], []
    for canal, nombre in CANALES.items():
        archivo = FUENTES[canal][1] if canal in FUENTES else 'Ventas_mostrador'
        manana = corte + timedelta(days=1)
        if canal in FUENTES:
            completo = cubierto(cliente, archivo, manana, anterior)
        else:
            # El mostrador se carga a mano: su última venta no es el último día cargado.
            completo = m.Corrida.objects.filter(cliente=cliente, fuente=archivo, es_control=False, estado='ok', rechazadas=0, fin__gte=limite_cobertura(manana)).exists()
            # Si vendió en un solo tramo, puede ser que el otro todavía no se haya cargado: no se compara.
            completo = completo and bool(vendio[0][canal]) == bool(vendio[1][canal])
        if completo and not bajada_entera(cliente, archivo, manana):
            completo = all(sin_huecos(v[canal], desde, hasta, SIN_VENDER if canal in FUENTES else SIN_CARGAR) for (desde, hasta), v in zip(tramos, vendio))
        if completo:
            si.append(canal)
        elif any(v[canal] for v in vendio):
            no.append(nombre)
    return si, no


def comparar_ventas(cliente, primero, ultimo, hoy):
    """Contra los mismos días del mes anterior. El día de hoy no entra: todavía no terminó."""
    corte = min(ultimo, hoy - timedelta(days=1))
    anterior = (primero - timedelta(days=1)).replace(day=1)
    if corte < primero or corte.day > (primero - timedelta(days=1)).day:
        return ''
    canales, afuera = canales_comparables(cliente, anterior, primero, corte)
    antes = ventas_del_mes(cliente, anterior, anterior.replace(day=corte.day), canales).get('ARS')
    ahora = ventas_del_mes(cliente, primero, corte, canales).get('ARS')
    if not antes:
        return ''
    cambio = ((ahora / antes - 1) * 100).quantize(Decimal(1), ROUND_HALF_UP)
    dias = (f'del 1 al {corte.day}' if corte.day > 1 else 'el día 1') + (f", sin contar {' ni '.join(afuera)}" if afuera else '')
    if not cambio:
        return f'Igual que en {MESES[anterior.month - 1].lower()}, {dias}.'
    return f"{abs(cambio)}% {'más' if cambio > 0 else 'menos'} que en {MESES[anterior.month - 1].lower()}, {dias}."


def sumar(lista):
    totales = defaultdict(Decimal)
    for p in lista:
        totales[p['moneda']] += p['importe']
    return [importe(v, moneda) for moneda, v in sorted(totales.items())]


def para_revisar(lista, hoy):
    """Lo que está sumado en «Falta pagar» y quizás ya se pagó."""
    revisar = []
    for filas, texto in (([p for p in lista if p['contradice']], 'de deudas con fecha de pago cargada, pero sin marcar como pagadas.'),
                         ([p for p in lista if not p['deuda'] and p['fecha'] and p['fecha'] < hoy], 'de pagos previstos para una fecha que ya pasó: pueden estar hechos y sin marcar.')):
        if filas:
            revisar.append(format_html('Incluye {} {}', plata(' y '.join(s['exacto'] for s in sumar(filas))), texto))
    return revisar


def cinta_publica(cliente, hoy):
    """El dólar, para la cinta de todas las pantallas. Una cotización vieja lleva su fecha al lado: sin eso parecería la de hoy."""
    return [dict(que=d['nombre'] + ('' if d['fila'].fecha == hoy else f" al {d['fila'].fecha:%d/%m}"), valor=mostrar(d['fila'].venta, 'n', 'ARS'), extra=d['cambio'] if d['cambio'].startswith(('subió', 'bajó')) else '',
                 tono={'subió': 'sube', 'bajó': 'baja'}.get(d['cambio'].split(' ')[0], ''), publico=True) for d in dolares(cliente, hoy)]


def principales(grupos, mes, datos, tango, hoy):
    """Los números de arriba, con los nombres que eligió Thomas. Salen de los mismos lugares que cada pantalla: acá no se calcula nada."""
    numeros = [dict(nombre=g['titulo'] + ('' if g['total'] is None or g['ultimo'] == hoy else f" al {dia_corto(g['ultimo'])}"), importe=g.get('importe'), pie=g.get('cambio', ''), tono=g.get('tono', '')) for g in grupos] or [dict(nombre='Caja', importe=None)]
    if mes:
        nombre = mes['nombre'].capitalize()
        ventas_hasta = f"1 al {dia_corto(mes['dia'])}" if mes['dia'].day > 1 else dia_corto(mes['dia'])
        for tecnico, titulo in NOMBRES_MES:
            for i in (i for moneda, filas in datos['destacados'] if moneda == 'ARS' for i in filas if i['tecnico'] == tecnico):
                compara = tecnico == 'venta_sin_canceladas_ni_devueltas' and mes['comparacion']
                numeros.append(dict(nombre=titulo, importe=importe(i['numero'], 'ARS') if i['numero'] is not None else None, incompleto=' '.join(i['ojo']),
                                    pie=nombre if tecnico == 'caja_consolidada_neto' else f'{ventas_hasta} · {compara[0].lower()}{compara[1:]}'.rstrip('.') if compara else ventas_hasta, tono=mes['tono'] if compara else ''))
    for g in grupos:
        for l in g['liberar']:
            numeros.append(dict(nombre='Por liberar' + (f" · {l['cuenta']}" if l['cuenta'] else '') + ('' if g['moneda'] == 'ARS' else f" en {g['moneda']}"), importe=None if l['sin_dato'] else l,
                                pie=f"desde el {dia_corto(l['desde'])}" if not l['sin_dato'] and l['desde'] and l['desde'] < hoy else '',
                                incompleto='Falta el saldo de esta cuenta.' if l['sin_dato'] else ''))
    if tango:
        vencido = tango['pagar'].get('vencido')
        numeros.append(dict(nombre='Vencido con proveedores', importe=None if tango['pagar']['sin_dato'] else vencido or importe(Decimal(0), 'ARS'), malo=bool(vencido),
                            pie=f"{tango['pagar']['atrasados']} comprobante{'' if tango['pagar']['atrasados'] == 1 else 's'}" if vencido else '',
                            incompleto=f"Falta la lista de {', '.join(tango['pagar']['faltan'])}." if tango['pagar'].get('faltan') else ''))
        for nombre, t in (('A cobrar', tango['cobrar']), ('A pagar', tango['pagar'])):
            numeros.append(dict(nombre=nombre, importe=None if t['sin_dato'] else t, pie=f"{t['parte']}% vencido" if t.get('vencido') else '',
                                incompleto=f"Falta la lista de {', '.join(t['faltan'])}." if t.get('faltan') else ''))
    return numeros


def pantalla_inicio(cliente, interno=True):
    from .caja_futura import previsto  # Esa pantalla usa funciones de esta.
    hoy = timezone.localdate()
    zona = timezone.get_default_timezone()
    dias = previsto(cliente, hoy)
    grupos = [presentar_caja(g, hoy, dias if g['moneda'] == 'ARS' else None) for g in cajas(cliente, hoy)]
    fuentes = panel_bajadas([dict(id=cliente.pk, nombre=cliente.nombre)])[0]['fuentes']
    lista_pagos, contenedores = pagos(cliente, hoy), contenedores_en_camino(cliente)
    tango = resumen_inicio(cliente, hoy) if tiene_tango(cliente) else None
    avisos = por_resolver(cliente, fuentes, lista_pagos, contenedores, hoy, avisos_caja(cliente, hoy, dias) + avisos_impuestos(cliente, hoy) + avisos_decidir(cliente, hoy) + avisos_por_mail(cliente, hoy) + avisos_revisar(cliente, hoy) + avisos_tango(cliente, tango, hoy) + avisos_cobros(cliente, hoy) + avisos_retenido(cliente, hoy) + avisos_listas(cliente, hoy) + avisos_cheques(cliente, hoy) + avisos_cruce(cliente, hoy), interno)

    ultima = m.Venta.objects.filter(cliente=cliente, fecha__date__lte=hoy).aggregate(fecha=Max('fecha'))['fecha']
    mes, datos, cinta = None, None, cinta_publica(cliente, hoy)
    if ultima:
        dia = timezone.localtime(ultima, zona).date()
        clave = f'{dia:%Y-%m}'
        datos = pantalla_mes(cliente, clave)
        mes = dict(clave=clave, nombre=nombre_mes(clave).split()[0].lower(), dia=dia, comparacion=comparar_ventas(cliente, dia.replace(day=1), dia, hoy))
        mes['tono'] = 'sube' if '% más' in mes['comparacion'] else 'baja' if '% menos' in mes['comparacion'] else ''
        cinta += [dict(que=f'Ventas del {dia:%d/%m}', valor=mostrar(v, 'n', moneda), extra='') for moneda, v in sorted(ventas_del_mes(cliente, dia, dia).items()) if v]
    por_liberar(cliente, grupos, hoy)
    proximo = next((p for p in lista_pagos if p['fecha'] and p['fecha'] >= hoy), None)
    if proximo:
        cinta.append(dict(que=f"Próximo pago: {proximo['quien']}", valor=mostrar(proximo['importe'], 'n', proximo['moneda']),
                          extra=en_palabras((proximo['fecha'] - hoy).days)))
    for p in lista_pagos:
        p['texto'] = mostrar(p['importe'], 'n', p['moneda'])
        p['cuando'] = en_palabras((p['fecha'] - hoy).days) if p['fecha'] else 'sin fecha'
        p['vencido'] = bool(p['fecha'] and p['deuda'] and p['fecha'] < hoy)
    # Los urgentes van todos a la vista, aunque pasen el límite. Ya vienen primero.
    a_la_vista = max(AVISOS_A_LA_VISTA, sum(a['grave'] for a in avisos))
    # El punto al lado de la fecha tiene el color de la peor conexión.
    peor = max((f.color for f in fuentes), key=('verde', 'amarillo', 'rojo').index, default='')
    return dict(hoy=hoy, cinta=cinta, numeros=principales(grupos, mes, datos, tango, hoy), cajas=grupos, avisos=avisos[:a_la_vista], avisos_resto=avisos[a_la_vista:], avisos_total=len(avisos), avisos_mas=max(len(avisos) - a_la_vista, 0),
        ventas_mes=mes, tango=bool(tango), pagos=lista_pagos[:8], pagos_total=len(lista_pagos), pagos_sumas=sumar(lista_pagos), pagos_revisar=para_revisar(lista_pagos, hoy), datos_color=peor)
