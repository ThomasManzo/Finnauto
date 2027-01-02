"""«Cuentas»: qué falta cobrar y qué falta pagar, con las listas de pendientes de Tango.

La base guarda las listas como vinieron. Acá se decide qué suma y qué hay que revisar: nada se descarta en silencio.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from . import models as m
from .cargas import PROVEEDORES, TANGO, normalizar, partir_tango
from .gestion import Marcas
from .tablas import importe, mostrar

# Parámetro del cliente: lo que venció antes de ese día no suma. Se guarda como número (20260131), porque los parámetros son números.
# Es una fecha fija a propósito: se cambia a mano cuando alguien revisa lo viejo. Una deuda no desaparece por cumplir años.
CORTE = 'deuda_vieja_antes_de'
VIEJA = 365                       # Días para atrás, solo para el cliente que todavía no tiene su fecha.
RESTO = Decimal(1)                # Tango deja centavos pendientes por redondeo: hasta $1 no es deuda.
DIAS_CHEQUE = 30                  # Un cheque propio más viejo que esto se separa: puede haberse debitado sin que nadie lo marcara en Tango.
DIAS_FOTO = 2                     # A partir de acá se avisa que la lista está vieja.
PRIMEROS = 10
MONEDA = 'ARS'
CERO = Decimal(0)
COBRAR, PAGAR, TERCEROS, PROPIOS = TANGO
NOMBRES = {COBRAR: 'comprobantes a cobrar', PAGAR: 'comprobantes a pagar', TERCEROS: 'cheques de terceros', PROPIOS: 'cheques propios'}
MOTIVOS = {
    'vieja': '{vieja}: puede ser incobrable, o estar pagado y sin cargar.',
    'a_favor': 'Con importe negativo: puede ser un saldo a favor.',
    'no_real': 'No es deuda real, según la lista de la administración. Es el saldo que informaron, en lugar de lo que figura en Tango.',
    'fuera': 'De proveedores que no están en la lista de la administración: hay que preguntar si se les debe.',
    'pasado': 'Con fecha pasada y todavía en cartera: puede estar depositado y sin cargar en Tango.',
    'sin_debitar': 'Con fecha pasada y todavía «Al Cobro»: hay que mirar en el banco si se debitó.',
    'muy_viejo': f'«Al Cobro» desde hace más de {DIAS_CHEQUE} días: débito sin confirmar. Si ya salió del banco, falta marcarlo en Tango.',
    'otro_estado': 'En un estado que no es pendiente.',
}
CON_FECHA_PASADA = ('pasado', 'sin_debitar', 'muy_viejo')
# Desde y hasta qué día entra en cada tramo, contando desde hoy. Lo que vence hoy no está vencido.
TRAMOS = (('Vencido hace más de 90 días', None, -91), ('Vencido hace 31 a 90 días', -90, -31), ('Vencido hace hasta 30 días', -30, -1),
          ('De hoy a 7 días', 0, 7), ('De 8 a 30 días', 8, 30), ('Más adelante', 31, None))


def leer_corte(valor):
    """El día guardado como número (20260131), o None si ese número no es un día posible."""
    try:
        valor = Decimal(valor)
        dia = date.fromisoformat(str(int(valor))) if valor == int(valor) else None
        return dia if dia and date(2000, 1, 1) <= dia <= timezone.localdate() else None
    except (ValueError, OverflowError, ArithmeticError, TypeError):
        return None


def tiene_tango(cliente):
    return bool(cliente) and m.Carga.todos.filter(cliente=cliente, solapa__in=TANGO).exists()


def motivo(solapa, d, dias, vieja):
    """Por qué algo no suma. Vacío: suma. «resto»: ni se nombra. `dias` es cuánto falta; negativo, cuánto pasó. `vieja`: venció antes del corte."""
    monto = Decimal(d['importe'] if 'importe' in d else d['pendiente'])
    if solapa in (COBRAR, PAGAR):
        if abs(monto) <= RESTO:
            return 'resto'
        return 'a_favor' if monto < 0 else 'vieja' if vieja else ''
    estado, codigo = normalizar(d.get('estado')).casefold(), normalizar(d.get('codigo_estado')).casefold()
    if solapa == TERCEROS:
        # Si el código y el texto se contradicen, no se da por pendiente.
        if not (estado or codigo) or estado not in ('', 'en cartera') or codigo not in ('', 'c'):
            return 'otro_estado'
        return 'pasado' if dias < 0 else ''
    if estado != 'al cobro':
        return 'otro_estado'
    return '' if dias >= 0 else 'sin_debitar' if dias >= -DIAS_CHEQUE else 'muy_viejo'


def corte(cliente, hoy):
    """Desde qué vencimiento una factura impaga suma, y si es la fecha elegida para el cliente o la de respaldo."""
    valor = m.ParametroCliente.objects.filter(cliente=cliente, nombre=CORTE).values_list('valor', flat=True).first()
    dia = None if valor is None else leer_corte(valor)
    return (dia, True) if dia else (hoy - timedelta(days=VIEJA), False)


def fecha_lista(cliente):
    """Hasta qué día revisó la deuda la administración. Vacío si no hay lista."""
    return m.Carga.objects.filter(cliente=cliente, solapa=PROVEEDORES).values_list('fecha', flat=True).first()


def nombrar(solapa, d):
    """Con qué se reconoce: el número de la factura o del cheque."""
    if solapa in (COBRAR, PAGAR):
        return ' '.join(str(v) for v in (d.get('tipo'), d.get('comprobante')) if v) or 'factura'
    return ' '.join(str(v) for v in ('Cheque', d.get('numero'), d.get('banco')) if v)


def revisados(cliente, empresa=''):
    """La lista de la administración, si hay y es de la empresa que se mira."""
    filas = list(m.Carga.objects.filter(cliente=cliente, solapa=PROVEEDORES).order_by('pk').values_list('datos', flat=True))
    if not filas or empresa and filas[0]['empresa'] != empresa:
        return None
    return dict(empresa=filas[0]['empresa'], hasta=date.fromisoformat(filas[0]['hasta']), real={d['codigo']: Decimal(d['importe']) for d in filas if d['real']},
                no_real={d['codigo']: (d['proveedor'], Decimal(d['importe'])) for d in filas if not d['real']})


def ajustar(ajuste, facturas):
    """Cambia los importes de un proveedor y devuelve lo que no se pudo aplicar. Lo que hay de menos se descuenta de lo que vence primero; lo que hay de más va a lo último."""
    facturas = sorted(facturas, key=lambda f: f['fecha'])
    if ajuste > 0 and facturas:
        facturas[-1]['importe'] += ajuste
        return CERO
    for f in facturas:
        parte = min(-ajuste, f['importe'])
        f['importe'] -= parte
        ajuste += parte
    return ajuste


def pendientes(cliente, hoy, empresa='', estimar=False):
    """Un renglón por comprobante o cheque, con su motivo si no suma y sin lo que se marcó como pagado en «Por pagar»."""
    return sin_lo_marcado(cliente, hoy, armar(cliente, hoy, empresa)[0], estimar)


def sin_lo_marcado(cliente, hoy, filas, estimar=False):
    marcas = Marcas(cliente, hoy, estimar)
    filas = [dict(f, figura=f['importe'], importe=marcas.queda(f['solapa'], f['clave'], f['importe']), previsto=marcas.dia(f['solapa'], f['clave'])) for f in filas]
    for f in filas:
        if f['motivo'] in CON_FECHA_PASADA and f['previsto'] and f['previsto'] >= hoy:
            f.update(motivo='', dias=(f['previsto'] - hoy).days)  # Alguien dijo cuándo se deposita o se debita: ya no hay nada que revisar.
    return [f for f in filas if f['importe'] or not f['figura']]


def armar(cliente, hoy, empresa=''):
    """Los renglones como están en Tango y los ajustes de la administración que no tuvieron factura donde aplicarse."""
    desde, _ = corte(cliente, hoy)
    lista, ajustables = revisados(cliente, empresa), defaultdict(list)
    filas = m.Carga.objects.filter(cliente=cliente, solapa__in=TANGO)
    if empresa:
        filas = filas.filter(datos__empresa=empresa)
    resultado = []
    for solapa, clave, d, llego in filas.order_by('fecha', 'pk').values_list('solapa', 'clave', 'datos', 'corrida_alta__parametros__foto'):
        fecha = date.fromisoformat(d['vencimiento' if solapa in (COBRAR, PAGAR) else 'fecha'])
        dias = (fecha - hoy).days
        porque = motivo(solapa, d, dias, fecha < desde)
        # La administración revisó lo emitido hasta un día. Lo posterior, o sin fecha de emisión, sigue las reglas de siempre.
        revisada = lista and solapa == PAGAR and d['empresa'] == lista['empresa'] and d.get('emision') and date.fromisoformat(d['emision']) <= lista['hasta']
        codigo = d.get('codigo') or ''
        if revisada and codigo in lista['no_real']:
            continue  # Se reemplaza, más abajo, por el saldo que informaron.
        if revisada and porque in ('', 'vieja'):
            porque = '' if codigo in lista['real'] else 'fuera'
        if porque != 'resto':
            resultado.append(dict(solapa=solapa, clave=clave, detalle=nombrar(solapa, d), numero=d.get('numero'), empresa=d['empresa'], fecha=fecha, emision=d.get('emision'), dias=dias, motivo=porque, quien=d.get('cliente') or d.get('proveedor') or 'Sin nombre', codigo=codigo, llego=llego,
                                  importe=Decimal(d['importe'] if 'importe' in d else d['pendiente']), total=Decimal(d['total']) if d.get('total') else None))
            if revisada and not porque:
                ajustables[codigo].append(resultado[-1])
    if not lista:
        return resultado, []
    sobras = [s for codigo, ajuste in lista['real'].items() if (s := ajustar(ajuste, ajustables[codigo]))]
    resultado = [f for f in resultado if f['importe']]
    resultado += [dict(solapa=PAGAR, clave='', detalle='', numero=None, empresa=lista['empresa'], fecha=lista['hasta'], dias=(lista['hasta'] - hoy).days, motivo='no_real', quien=quien, codigo='', llego=None, importe=saldo, total=None)
                  for quien, saldo in lista['no_real'].values() if saldo]
    return resultado, sobras


def fotos(cliente):
    """De qué día es la última lista buena de cada empresa."""
    corridas = m.Corrida.objects.filter(cliente=cliente, estado='ok', fuente__startswith='Tango_').order_by('fuente', '-pk').distinct('fuente')
    return {partir_tango(c.fuente): date.fromisoformat(c.parametros['foto']) for c in corridas if partir_tango(c.fuente)[0] in TANGO}


def es_posterior(cheque, vieja):
    """¿Este cheque es posterior a la lista de facturas? Si ya estaba ese día, Tango lo había descontado. Del propio se sabe cuándo se hizo; del recibido, en qué lista apareció."""
    cuando = cheque['emision'] if cheque['solapa'] == PROPIOS else cheque['llego']
    return bool(cuando) and (cuando > str(vieja) or cheque['solapa'] == PROPIOS and cuando == str(vieja) and (cheque['llego'] or '') > cuando)


def sumar(filas):
    return sum((f['importe'] for f in filas), CERO)


def total(filas):
    """El total de una lista y cuánto de eso está vencido."""
    atrasados = [f for f in filas if f['dias'] < 0]
    suma, vencido, semana = sumar(filas), sumar(atrasados), sumar(f for f in filas if 0 <= f['dias'] <= 7)
    return dict(importe(suma, MONEDA), cantidad=len(filas), atrasados=len(atrasados), atraso=-min((f['dias'] for f in atrasados), default=0), vencido=importe(vencido, MONEDA) if vencido else None,
                parte=round(vencido * 100 / suma) if suma else 0, semana=importe(semana, MONEDA), semana_numero=semana,
                proximo=min((f.get('previsto') or f['fecha'] for f in filas if f['dias'] >= 0), default=None))


def por_nombre(filas):
    """Los que más pesan. Se junta por nombre: el mismo puede tener un código distinto en cada empresa."""
    grupos = defaultdict(list)
    for f in filas:
        grupos[normalizar(f['quien'])].append(f)
    orden = sorted(grupos.values(), key=lambda g: (-sumar(g), g[0]['quien']))
    suma, lista = sumar(filas), []
    for g in orden[:PRIMEROS]:
        vencido, atraso = sumar(f for f in g if f['dias'] < 0), -min(f['dias'] for f in g)
        lista.append(dict(quien=g[0]['quien'], texto=mostrar(sumar(g), 'n', MONEDA), vencido=mostrar(vencido, 'n', MONEDA) if vencido else '',
                          atraso=atraso if atraso > 0 else 0, parte=round(sumar(g) * 100 / suma)))
    resto = [f for g in orden[PRIMEROS:] for f in g]
    return dict(lista=lista, otros=len(orden[PRIMEROS:]), otros_texto=mostrar(sumar(resto), 'n', MONEDA))


def por_tramo(listas):
    filas = []
    for nombre, desde, hasta in TRAMOS:
        en = {s: sumar(f for f in listas[s] if (desde is None or f['dias'] >= desde) and (hasta is None or f['dias'] <= hasta)) for s in TANGO}
        filas.append(renglon(nombre, en))
    return filas, renglon('Total', {s: sumar(listas[s]) for s in TANGO})


def renglon(nombre, en):
    neto = en[COBRAR] + en[TERCEROS] - en[PAGAR] - en[PROPIOS]
    return dict(nombre=nombre, vencido=nombre.startswith('Vencido'), negativo=neto < 0, neto=mostrar(neto, 'n', MONEDA),
                columnas=[(titulo, mostrar(en[s], 'n', MONEDA) if en[s] else '—') for s, titulo in
                          ((COBRAR, 'A cobrar'), (TERCEROS, 'Cheques en cartera'), (PAGAR, 'A pagar'), (PROPIOS, 'Cheques emitidos'))])


def separar(filas):
    return {s: [f for f in filas if f['solapa'] == s and not f['motivo']] for s in TANGO}


def resumen_inicio(cliente, hoy):
    """Lo justo para Inicio: el mismo número que muestra «Cuentas»."""
    listas, llegaron = separar(pendientes(cliente, hoy)), fotos(cliente)
    empresas = sorted({e for _, e in llegaron})

    def tarjeta(solapa):
        # Sin la lista no se sabe: un $ 0 diría que no hay nada pendiente.
        faltan = [e for e in empresas if (solapa, e) not in llegaron]
        return dict(total(listas[solapa]), sin_dato=len(faltan) == len(empresas), faltan=faltan if len(faltan) < len(empresas) else [])
    return dict(cobrar=tarjeta(COBRAR), pagar=tarjeta(PAGAR), propios=tarjeta(PROPIOS))


def pantalla_cuentas(cliente, pedida=''):
    hoy, llegaron = timezone.localdate(), fotos(cliente)
    if not llegaron:
        return dict(error='Este cliente no tiene listas de Tango guardadas.')
    empresas = sorted({e for _, e in llegaron})
    empresa = pedida if pedida in empresas and len(empresas) > 1 else ''
    desde, fija = corte(cliente, hoy)
    vieja = f'Vencido antes del {desde:%d/%m/%Y}' if fija else f'Vencido hace más de {VIEJA} días'
    enteras, sobras = armar(cliente, hoy, empresa)
    filas = sin_lo_marcado(cliente, hoy, enteras)
    quedan = {(f['solapa'], f['clave']): f['importe'] for f in filas}
    marcado = lambda *solapas: sum((f['importe'] - quedan.get((f['solapa'], f['clave']), CERO) for f in enteras if f['solapa'] in solapas and not f['motivo']), CERO)
    marcados = [(mostrar(v, 'n', MONEDA), t, enlace) for v, t, enlace in ((marcado(PAGAR, PROPIOS), 'pagado', 'pagos'), (marcado(COBRAR, TERCEROS), 'cobrado', 'cobros')) if v]
    listas = separar(filas)
    mirar = {(s, e): d for (s, e), d in llegaron.items() if not empresa or e == empresa}
    ultima = max(mirar.values())
    tramos, suma = por_tramo(listas)
    revisar = []
    for s in TANGO:
        for clave, texto in MOTIVOS.items():
            estos = [f for f in filas if f['solapa'] == s and f['motivo'] == clave]
            if estos:
                revisar.append(dict(que='Proveedores' if clave == 'no_real' else NOMBRES[s].capitalize(), cantidad=len(estos), texto=mostrar(sumar(estos), 'n', MONEDA), porque=texto.format(vieja=vieja)))
    for estos, texto in (([-s for s in sobras if s < 0], 'Descuentos de la administración sin una factura en Tango de donde restarlos: puede que ya se haya pagado. No se restan.'),
                         ([s for s in sobras if s > 0], 'Deuda que agregó la administración, de proveedores que ya no tienen facturas en Tango: hay que preguntar si se sigue debiendo. No se suma.')):
        if estos:
            revisar.append(dict(que='Ajustes sin aplicar', cantidad=len(estos), texto=mostrar(sum(estos), 'n', MONEDA), porque=texto))
    de = lambda s, e: NOMBRES[s] + (f' de {e}' if len(empresas) > 1 else '')
    return dict(revisados=revisados(cliente, empresa), hoy=hoy, ultima=ultima, vieja=(hoy - ultima).days > DIAS_FOTO, empresas=empresas if len(empresas) > 1 else [], empresa=empresa, corte=dict(desde=desde, fija=fija, dias=VIEJA),
        atrasadas=[dict(que=de(s, e), fecha=d) for (s, e), d in mirar.items() if d < ultima],
        # Con listas de días distintos, una factura de ayer y el cheque de hoy que la pagó suman dos veces. Sin una de comprobantes, la resta no dice nada.
        # Una de cheques que nunca llegó puede ser de una empresa que no los usa: se avisa y no se tapa el resto.
        comparable=len(set(mirar.values())) == 1 and all((s, e) in mirar for s in (COBRAR, PAGAR) for e in {e for _, e in mirar}),
        # Que una lista no llegue no es lo mismo que no tener nada pendiente.
        faltan=[de(s, e) for e in ([empresa] if empresa else empresas) for s in TANGO if (s, e) not in llegaron],
        cobrar=total(listas[COBRAR]), pagar=total(listas[PAGAR]), terceros=total(listas[TERCEROS]), propios=total(listas[PROPIOS]),
        tramos=tramos, suma=suma, nombres=[('Quién más debe', 'Cliente', por_nombre(listas[COBRAR]), 'cobros'), ('A quién más se debe', 'Proveedor', por_nombre(listas[PAGAR]), 'pagos')],
        revisar=revisar, filas=len(filas), marcados=marcados)
