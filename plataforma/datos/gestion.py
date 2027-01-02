"""Lo que se hace desde la plataforma con los pagos y los cobros: marcarlos, pasarlos a otra fecha y cargar comprobantes.

Lo marcado se anota encima de lo que llegó y nunca lo cambia: el importe pendiente se calcula juntando las dos cosas cada vez.
Así, cuando después aparece en Tango o en el banco, no se cuenta dos veces.
"""
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import hashlib
import re
import unicodedata

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import models as m
from .cargas import TANGO
from .lectura import leer_comprobante, misma_factura, numero_de

COMPROBANTE = 'Comprobante'
COBRO = 'Cobro'          # Lo mismo, pero para cobrar: una factura o un cheque cargados a mano.
MERCADO = 'Mercado_Pago'  # Lo que se libera solo: se ve en la lista y no hay nada que marcar.
COBRAR, PAGAR, TERCEROS, PROPIOS = TANGO
DE_COBRO = (COBRAR, TERCEROS, COBRO)
OTRA = 'otra'            # Una cuenta que la plataforma no ve: no toca la caja.
CHEQUE = 'cheque'        # Se cobró o se pagó con un cheque: no es caja hasta que se acredita o se debita.
SIN_CAJA = (OTRA, CHEQUE)
MEGAS = 10
DE_MAS = Decimal('1.20')  # Un pago con intereses puede ser mayor que lo que faltaba. Mucho mayor es un error de tipeo.
CERO = Decimal(0)
# La misma pantalla para los dos lados: cambia lo que dice.
PAGOS = dict(lista='pagos', cargar='cargar', corregir='corregir', cobro=False, titulo='Por pagar', hecho='Pagado', uno='pago', quien='A quién', marcar='Marcar pagado', cuanto='Cuánto se pagó', que_cuenta='De qué cuenta', cuando='Cuándo se va a pagar',
             pesos='Cuántos pesos salieron', movio='salieron', cheque='Ahora falta que se debite el cheque.', ya='Ya está pagado', nada='Todavía no se marcó ningún pago.', otra='Otra, que no está acá')
COBROS = dict(lista='cobros', cargar='cargar_cobro', corregir='corregir_cobro', cobro=True, titulo='Por cobrar', hecho='Cobrado', uno='cobro', quien='De quién', marcar='Marcar cobrado', cuanto='Cuánto se cobró', que_cuenta='En qué cuenta', cuando='Cuándo se va a cobrar',
              pesos='Cuántos pesos entraron', movio='entraron', cheque='Ahora falta cobrar el cheque.', ya='Ya está cobrado', nada='Todavía no se marcó ningún cobro.', otra='Otra, que no está acá')
FIRMAS = ((b'%PDF-', 'application/pdf'), (b'\xff\xd8\xff', 'image/jpeg'), (b'\x89PNG\r\n\x1a\n', 'image/png'))
TIPOS_COBRO = (m.Comprobante.Tipo.COBRAR, m.Comprobante.Tipo.CHEQUE)
NUMERO = re.compile(r'(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?|\d+\.\d{1,2}', re.ASCII)


# --- Lo marcado -----------------------------------------------------------------------------

def cuentas_de_pago(cliente, hoy):
    """Las cuentas que se ven en Inicio y hasta qué día llega el saldo de cada una."""
    from .inicio import cajas  # Esa pantalla usa funciones de esta.
    return {f"{g['moneda']} {c['ids'][0]}": dict(nombre=c['nombre'], moneda=g['moneda'], hasta=c['hasta'], aca=c['aca'], ids=[f"{g['moneda']} {i}" for i in c['ids']]) for g in cajas(cliente, hoy) for c in g['cuentas']}


def la_cuenta(cuentas, clave):
    """La misma cuenta puede haber entrado por la planilla y después bajarse del banco: vale cualquiera de sus dos claves."""
    return cuentas.get(clave) or next((c for c in cuentas.values() if clave in c['ids']), None)


def es_cobro(origen):
    return origen in DE_COBRO


def lado(origen):
    return COBROS if es_cobro(origen) else PAGOS


def origen_de(comprobante):
    return COBRO if comprobante.tipo in TIPOS_COBRO else COMPROBANTE


def en_el_saldo(marca, cuentas, hoy):
    """¿El saldo de esa cuenta ya tiene este pago o este cobro? El de hoy todavía puede ser de antes."""
    return marca.cuenta not in SIN_CAJA and ya_figura(marca.cuenta, marca.dia, cuentas, hoy)


def ya_figura(clave, dia, cuentas, hoy):
    cuenta = la_cuenta(cuentas, clave)
    if cuenta and cuenta['aca']:
        return True  # La caja en efectivo se lleva en la plataforma: se mueve en el momento.
    if dia >= hoy:
        return False
    # Si esa cuenta ya no está, no se sabe: se sigue restando y en «Pagado» dice que falta verlo.
    return cuenta is not None and cuenta['hasta'] >= dia


class Marcas:
    """Lo marcado de un cliente. `estimar`: solo los pagos que el banco ya muestra. Lo de todos los meses se estima restando lo que está en las listas
    y lo que salió del banco: un pago recién marcado salió de la lista y no llegó al banco, y sin esto se estimaría de nuevo."""

    def __init__(self, cliente, hoy, estimar=False):
        self.por_pago, self.sin_ver = defaultdict(list), set()
        marcas = list(m.Marca.objects.filter(cliente=cliente, deshecha_en=None).order_by('pk'))
        if not marcas:
            return
        if estimar:
            cuentas = cuentas_de_pago(cliente, hoy)
            marcas = [x for x in marcas if x.tipo == m.Marca.Tipo.PAGO]
            debitados = cheques_debitados(cliente, hoy, marcas, cuentas)
            self.sin_ver = {x.pk for x in marcas if x.grupo not in debitados and not en_el_saldo(x, cuentas, hoy)}
        for x in marcas:
            self.por_pago[x.origen, x.clave].append(x)
        # El mismo pago por dos caminos: lo que se marcó en uno vale para el otro, aunque haya llegado después.
        parejas = {(COMPROBANTE, str(pk)): f['pago'] for pk, f in vinculos(cliente).items()}
        parejas |= deudas_repetidas(cliente, set(parejas.values())) | {(COBRO, str(pk)): f['pago'] for pk, f in vinculos(cliente, cobros=True).items()}
        for uno, otro in parejas.items():
            suyas, ajenas = (list(self.por_pago.get(p, ())) for p in (uno, otro))
            for pago, propias, otras in ((uno, suyas, ajenas), (otro, ajenas, suyas)):
                grupos = {x.grupo for x in propias}
                juntas = sorted([*propias, *(x for x in otras if x.grupo not in grupos)], key=lambda x: x.pk)
                if juntas:
                    self.por_pago[pago] = juntas

    def queda(self, origen, clave, importe):
        """Lo que falta pagar o cobrar. Si el origen bajó después de marcar, ese descuento ya está hecho; si subió, se suma la diferencia."""
        pagos = [x for x in self.por_pago.get((origen, clave), ()) if x.tipo == m.Marca.Tipo.PAGO]
        if not pagos:
            return importe
        ultimo = pagos[-1]
        falta = max(ultimo.quedaba - ultimo.importe, CERO)
        falta = falta + importe - ultimo.figuraba if importe > ultimo.figuraba else min(importe, falta)
        # Para estimar, lo que el banco todavía no muestra cuenta como pendiente.
        return min(importe, falta + sum((min(x.importe, x.quedaba) for x in pagos if x.pk in self.sin_ver), CERO))

    def dia(self, origen, clave):
        """Para cuándo se pasó, si se pasó."""
        return next((x.dia for x in reversed(self.por_pago.get((origen, clave), ())) if x.tipo == m.Marca.Tipo.FECHA), None)


def cheques_debitados(cliente, hoy, marcas, cuentas):
    """Los pagos con cheque propio que la caja ya no espera: el cheque se debitó, o Tango lo sacó de los pendientes. Hasta entonces cuenta la factura, que dice de qué mes es."""
    suyas = [x for x in marcas if x.cuenta == CHEQUE and not es_cobro(x.origen)]
    if not suyas:
        return set()
    from .cuentas import pendientes
    from .inicio import pagos
    esperan = {(f['solapa'], f['clave']) for f in pendientes(cliente, hoy) if f['solapa'] == PROPIOS and not f['motivo'] and f['importe'] > 0} | {(p['origen'], p['clave']) for p in pagos(cliente, hoy)}
    de, marcado = cheques_de(cliente), Marcas(cliente, hoy).por_pago
    sin_ver = lambda pago: any(x.tipo == m.Marca.Tipo.PAGO and not en_el_saldo(x, cuentas, hoy) for x in marcado.get(pago, ()))
    return {x.grupo for x in suyas if not any(pago in esperan or sin_ver(pago) for pago in de.get(x.grupo, ()))}


def cheques_de(cliente, cobros=False):
    """Con qué cheque se hizo cada cobro o cada pago: {grupo: sus renglones}. El cheque cargado acá y el de Tango que es el mismo van juntos."""
    con_cheque = m.Marca.objects.filter(cliente=cliente, deshecha_en=None, cuenta=CHEQUE, repetida=False)
    con_cheque = {x.grupo: x.cheque for x in con_cheque if es_cobro(x.origen) == cobros}
    if not con_cheque:
        return {}
    unidos, juntos = vinculos(cliente, cobros), {}
    de = {grupo: {tuple(cheque.split(' ', 1))} for grupo, cheque in con_cheque.items() if cheque}
    for c in comprobantes(cliente, cobros):
        uno = (origen_de(c), str(c.pk))
        juntos[uno] = {uno, unidos[c.pk]['pago']} if c.pk in unidos else {uno}
        if c.envio in con_cheque:
            de[c.envio] = {uno}
    return {grupo: set().union(suyos, *(j for j in juntos.values() if j & suyos)) for grupo, suyos in de.items()}


def cheques_usados(cliente, cobros=False):
    return set().union(*cheques_de(cliente, cobros).values())


def de_hoy(cliente, hoy):
    """Lo que los bancos ya muestran hoy, por donde llega: el banco conectado y la planilla. Cada una es {(cuenta, importe): cuántas veces}. El saldo de hoy ya lo tiene."""
    from .bancos import datos, normalizar
    conectados = m.Movimiento.objects.filter(cliente=cliente, fuente='galicia_movimientos.csv', fecha=hoy).values_list('moneda', 'cuenta__entidad', 'cuenta__identificador', 'monto')
    return Counter((f'{moneda} {entidad} {numero}', monto) for moneda, entidad, numero, monto in conectados), Counter(
        (f"ARS {normalizar(d['cuenta'])}", Decimal(d['importe'])) for d in datos(cliente, 'Banco_movimientos') if d['fecha'] == str(hoy))


def visto(f):
    return f"{f['moneda']} {f['quien']}"


def falta_en_el_saldo(cliente, hoy, de='ARS'):
    """Lo marcado que el saldo de la cuenta todavía no muestra. Lo pagado se resta hoy, para no contar plata que ya salió; lo cobrado se suma."""
    from .gastos import CONTEO, PASE, patas, vigentes  # Usa funciones de acá.
    marcas = list(m.Marca.objects.filter(cliente=cliente, deshecha_en=None, tipo=m.Marca.Tipo.PAGO, repetida=False).exclude(cuenta__in=SIN_CAJA).order_by('pk'))
    gastos = list(vigentes(cliente).exclude(tipo=CONTEO).order_by('pk'))
    cuentas = cuentas_de_pago(cliente, hoy) if marcas or gastos else {}
    mercado = {f'{moneda} Mercado Pago {i}' for moneda, i in m.Cuenta.objects.filter(cliente=cliente, entidad='Mercado Pago').values_list('moneda', 'identificador')} if marcas or gastos else set()
    eventos = []
    vistos, usados = de_hoy(cliente, hoy) if cuentas else (), Counter()

    def ya_esta(clave, dia, valor):
        if ya_figura(clave, dia, cuentas, hoy):
            return True
        cuenta = la_cuenta(cuentas, clave)
        ids = cuenta['ids'] if cuenta and dia == hoy <= cuenta['hasta'] else ()  # Sin el saldo de hoy, el movimiento solo no alcanza.
        # El mismo movimiento puede llegar por los dos lados: vale el que trae más. Cada uno explica uno solo.
        hay = max((sum(v[i, valor] for i in ids) for v in vistos), default=0) > usados[tuple(ids), valor]
        usados[tuple(ids), valor] += hay
        return hay
    movio = [(x.cuenta, x.dia, (x.pesos or x.importe) * (1 if es_cobro(x.origen) else -1), 'ARS' if x.pesos else x.moneda, x.quien, False) for x in marcas]
    movio = [x for x in movio if not ya_esta(*x[:3])]
    for g in gastos:
        faltan = [(clave, g.dia, valor, g.moneda, g.concepto, g.tipo == PASE) for clave, valor in patas(g) if clave not in SIN_CAJA and not ya_esta(clave, g.dia, valor)]
        # Un pase no cambia cuánta plata hay: si ningún saldo lo muestra todavía, no se resta de un lado ni se suma del otro.
        if len(faltan) < 2 or not all(la_cuenta(cuentas, x[0]) for x in faltan):
            movio += faltan
    for clave, dia, valor, moneda, quien, pase in movio:
        cuenta, entra = la_cuenta(cuentas, clave), valor > 0
        if not clave.startswith(de):
            continue
        # Ante la duda, menos plata. Un pago se sigue restando aunque la cuenta ya no esté o el saldo sea de hoy: un cobro no se suma.
        # Lo que entra por Mercado Pago ya se cuenta con lo que libera.
        if entra and (cuenta is None or cuenta['hasta'] >= dia or not pase and mercado & set(cuenta['ids'])):
            continue
        eventos.append(dict(fecha=hoy, tipo='cobrados' if entra else 'pagados', quien=quien, concepto=f"{'cobrado' if entra else 'pagado'} el {dia:%d/%m}, falta verlo en {cuenta['nombre'] if cuenta else 'la cuenta'}",
                            importe=valor, moneda=moneda))
    return eventos


def adjuntos(cliente):
    return m.Adjunto.objects.filter(cliente=cliente, borrado_en=None).exclude(clave='').defer('contenido')


# --- Lo cargado a mano ----------------------------------------------------------------------

def comprobantes(cliente, cobros=False):
    suyos = m.Comprobante.objects.filter(cliente=cliente, borrado_en=None).order_by('vence', 'pk')
    return suyos.filter(tipo__in=TIPOS_COBRO) if cobros else suyos.exclude(tipo__in=TIPOS_COBRO)


def candidatas(cliente, desde, hasta, vigentes=False, tipo=m.Comprobante.Tipo.PAGAR):
    """Lo que hay en las otras listas en esas fechas, con el importe que figura: {(nombre, importe): [renglones]}. Por orden de llegada."""
    from .compromisos import CUOTAS, IMPUESTOS, nombre_simple
    # Un cheque solo puede ser un cheque: la factura que paga suele tener el mismo nombre y el mismo importe.
    campos = {m.Comprobante.Tipo.COBRAR: {COBRAR: ('cliente', 'vencimiento')}, m.Comprobante.Tipo.CHEQUE: {TERCEROS: ('cliente', 'fecha')}, m.Comprobante.Tipo.PROPIO: {PROPIOS: ('proveedor', 'fecha')},
              m.Comprobante.Tipo.PAGAR: {PAGAR: ('proveedor', 'vencimiento'), PROPIOS: ('proveedor', 'fecha'), CUOTAS: ('banco', 'vencimiento'), IMPUESTOS: ('impuesto', 'vencimiento')}}[tipo]
    filas, lista = (m.Carga.objects if vigentes else m.Carga.todos).filter(cliente=cliente, solapa__in=campos), defaultdict(list)
    filas = list(filas.order_by('corrida_alta__fin', 'pk').values_list('solapa', 'clave', 'datos', 'baja_en', 'corrida_alta__fin', 'pk'))
    # Con un pago parcial cambia lo pendiente: los importes que tuvo antes también sirven para reconocerlo.
    tuvo = defaultdict(set)
    for pk, *antes in m.Cambio.objects.filter(cliente=cliente, tipo='carga', registro__in=[f[-1] for f in filas]).values_list('registro', 'antes__datos__pendiente', 'antes__datos__importe'):
        tuvo[pk].update(Decimal(x) for x in antes if x)
    for solapa, clave, d, baja, llego, pk in filas:
        nombre, fecha = d.get(campos[solapa][0]), date.fromisoformat(d[campos[solapa][1]])
        if not nombre or not desde <= fecha <= hasta:
            continue
        importes = {Decimal(d.get('capital') or 0) + Decimal(d.get('interes') or 0)} if solapa == CUOTAS else {Decimal(d[c]) for c in ('total', 'pendiente', 'importe') if d.get(c)} | tuvo[pk]
        fila = dict(pago=(solapa, clave), fecha=fecha, baja=baja is not None, llego=llego, estado=d.get('estado') or '', vigente=Decimal(d.get('importe') or 0))
        for importe in importes:
            lista[nombre_simple(nombre), importe].append(fila)
    return lista


def emparejar(cliente, propios, vigentes=False, fijos=None, ocupados=(), tipo=m.Comprobante.Tipo.PAGAR, con_cheque=()):
    """Cada cosa cargada a mano con su renglón de las otras listas: mismo nombre, mismo importe y casi el mismo día. Uno con uno.
    `propios`: (clave, nombres, importe, fecha, desde cuándo puede haber llegado el otro). `fijos`: las parejas que ya no se cambian.
    `con_cheque`: lo que se pagó con un cheque. Ese cheque suele tener el mismo nombre y el mismo importe, y es otra cosa."""
    from .compromisos import CERCA, nombre_simple
    if not propios:
        return {}
    # Dos cheques propios iguales de días seguidos son dos débitos.
    margen, fijos = timedelta(days=0 if tipo == m.Comprobante.Tipo.PROPIO else CERCA), fijos or {}
    otras = candidatas(cliente, min(p[3] for p in propios) - margen, max(p[3] for p in propios) + margen, vigentes, tipo)
    por_pago = {f['pago']: f for filas in otras.values() for f in filas}
    de = {fijos[p[0]]: p[0] for p in propios if fijos.get(p[0]) in por_pago}  # Renglón: a quién le tocó.
    quietos = {*de, *ocupados}
    sirven = {clave: [f['pago'] for n in dict.fromkeys(map(nombre_simple, nombres)) for f in otras.get((n, importe), ())
                      if f['pago'] not in quietos and not (clave in con_cheque and f['pago'][0] == PROPIOS) and abs(f['fecha'] - fecha) <= margen and (despues is None or f['llego'] and f['llego'] > despues)]
              for clave, nombres, importe, fecha, despues in propios if clave not in de.values()}

    def ubicar(clave, vistos):
        """Si el que sirve ya le tocó a otro que tiene más opciones, se corre el otro: así no queda ninguno suelto pudiendo tener pareja."""
        for pago in sirven[clave]:
            if pago not in vistos:
                vistos.add(pago)
                if pago not in de or ubicar(de[pago], vistos):
                    de[pago] = clave
                    return True
        return False

    for clave in sirven:
        ubicar(clave, set())
    return {clave: por_pago[pago] for pago, clave in de.items()}


def vinculos(cliente, cobros=False):
    """Los comprobantes cargados acá que después llegaron por otro lado: {comprobante: renglón}. Manda el otro, también cuando allá se paga y sale de la lista.
    Lo que ya estaba al cargarlo no cuenta: la pantalla lo mostró y se contestó que era otro."""
    suyos = defaultdict(list)
    for c in comprobantes(cliente, cobros):
        if c.moneda == 'ARS':
            suyos[c.tipo].append((c.pk, (c.quien, c.concepto), c.importe, c.vence, c.revisado))
    if not suyos:
        return {}
    # Si ya se marcaron juntos, quedan juntos.
    grupos, fijos = defaultdict(list), {}
    for grupo, origen, clave in m.Marca.objects.filter(cliente=cliente, deshecha_en=None).order_by('pk').values_list('grupo', 'origen', 'clave'):
        grupos[grupo].append((origen, clave))
    for juntos in grupos.values():
        otro = next((p for p in juntos if p[0] not in (COMPROBANTE, COBRO, 'Deudas')), None)
        if otro:
            fijos.update({int(clave): otro for origen, clave in juntos if origen in (COMPROBANTE, COBRO)})
    # Primero los cheques: una factura cargada a mano también puede ser un cheque de Tango, pero no uno que ya se sabe de quién es.
    con_cheque, ocupados = pagado_con_cheque(cliente)
    unidos, usados = {}, set(fijos.values())
    for tipo in sorted(suyos, key=lambda t: t != m.Comprobante.Tipo.PROPIO):
        nuevos = emparejar(cliente, suyos[tipo], fijos=fijos, ocupados=usados | (ocupados if tipo == m.Comprobante.Tipo.PAGAR else set()), tipo=tipo, con_cheque={int(c) for o, c in con_cheque if o == COMPROBANTE})
        unidos |= nuevos
        usados |= {f['pago'] for f in nuevos.values()}
    return unidos


def pagado_con_cheque(cliente):
    """Lo que se pagó con un cheque propio, y los cheques que ya estaban y se usaron para pagar."""
    marcas = m.Marca.objects.filter(cliente=cliente, deshecha_en=None, cuenta=CHEQUE).exclude(origen__in=DE_COBRO).values_list('origen', 'clave', 'cheque')
    return {(o, c) for o, c, _ in marcas}, {tuple(x.split(' ', 1)) for _, _, x in marcas if x}


def deudas_repetidas(cliente, ocupados=()):
    """Lo mismo para las deudas de la planilla que además están vigentes en otra lista. Un renglón que ya es de un comprobante no se usa dos veces."""
    deudas = [(('Deudas', clave), (d['acreedor'], d.get('concepto') or ''), Decimal(d['importe']), date.fromisoformat(d['vencimiento']), None)
              for clave, d in m.Carga.objects.filter(cliente=cliente, solapa='Deudas').order_by('fecha', 'pk').values_list('clave', 'datos')
              if d.get('pagada') is False and d.get('vencimiento') and d['moneda'] == 'ARS']
    con_cheque, usados = pagado_con_cheque(cliente) if deudas else ((), set())
    return {clave: f['pago'] for clave, f in emparejar(cliente, deudas, vigentes=True, ocupados={*ocupados, *usados}, con_cheque=con_cheque).items()}


def por_su_cuenta(cliente, hoy):
    """Los comprobantes que hay que sumar aparte: los que no están en otra lista, o están en una que hoy no se suma."""
    from .compras import pagos_reemplazados
    from .compromisos import vencimientos
    from .cuentas import armar
    ajenos = pagos_reemplazados(cliente)
    suyos, unidos = [c for c in comprobantes(cliente) if c.pk not in ajenos], vinculos(cliente)
    cuales = {f['pago'][0] for f in unidos.values() if not f['baja']}
    # Una factura que quedó para revisar y una cuota vencida no se restan en la caja: ahí el comprobante es lo único que la cuenta.
    aparte = {(f['solapa'], f['clave']) for f in armar(cliente, hoy)[0] if f['solapa'] == PAGAR and f['motivo']} if PAGAR in cuales else set()
    if PROPIOS in cuales:
        # Con un cheque anulado o rechazado se sigue debiendo.
        aparte |= {(PROPIOS, clave) for clave, estado in m.Carga.objects.filter(cliente=cliente, solapa=PROPIOS, clave__in=[f['pago'][1] for f in unidos.values()]).values_list('clave', 'datos__estado')
                   if re.search('anulad|rechazad', (estado or '').casefold())}
    if cuales - {PAGAR, PROPIOS}:
        aparte |= {(f['origen'], f['clave']) for f in vencimientos(cliente, hoy) if not f['pagado'] and (f['previsto'] or f['fecha']) < hoy}
    return [c for c in suyos if c.pk not in unidos or not unidos[c.pk]['baja'] and unidos[c.pk]['pago'] in aparte]


def deudas_cargadas(cliente, hoy, estimar=False):
    """Las deudas de la planilla y los comprobantes cargados acá, con la misma forma."""
    from .compras import pagos_reemplazados
    marcas = Marcas(cliente, hoy, estimar)
    ajenos = pagos_reemplazados(cliente)
    suyos = [c for c in comprobantes(cliente) if c.pk not in ajenos]
    if suyos:  # El cheque que paga una factura no es otro gasto: ya cuenta la factura, que es la que dice de qué mes es.
        usados = cheques_usados(cliente)
        suyos = [c for c in suyos if (COMPROBANTE, str(c.pk)) not in usados]
    cerrados = {pk for pk, f in vinculos(cliente).items() if f['baja']}
    filas = [('Deudas', clave, d) for clave, d in m.Carga.objects.filter(cliente=cliente, solapa='Deudas').order_by('fecha', 'pk').values_list('clave', 'datos')]
    filas += [(COMPROBANTE, str(c.pk), dict(fecha=c.fecha.isoformat(), acreedor=c.quien, concepto=c.concepto, moneda=c.moneda, importe=str(c.importe), vencimiento=c.vence.isoformat(),
                                            pagada=c.pk in cerrados)) for c in suyos]
    resultado = []
    for origen, clave, d in filas:
        queda = marcas.queda(origen, clave, Decimal(d['importe']))
        if queda != Decimal(d['importe']) and d.get('pagada') is False:
            d = dict(d, pagada=not queda, importe=str(queda or d['importe']))
        resultado.append(dict(d, origen=origen, clave=clave, previsto=marcas.dia(origen, clave)))
    return resultado


# --- La lista de todo lo que falta pagar ----------------------------------------------------

def por_pagar(cliente, hoy):
    """Un renglón por cosa a pagar, venga de donde venga. Lo que está por dos caminos es un renglón solo."""
    from .compromisos import CERCA, CUOTAS, buscar_cheques, buscar_debitos, hay_listas, nombre_simple, vencimientos
    from .cuentas import CON_FECHA_PASADA, pendientes, tiene_tango
    from .inicio import pagos
    filas = []
    if tiene_tango(cliente):
        filas += [dict(origen=f['solapa'], clave=f['clave'], clase='Proveedores' if f['solapa'] == PAGAR else 'Cheques propios', quien=f['quien'], concepto=f['detalle'], empresa=f['empresa'],
                       fecha=f['fecha'], previsto=f['previsto'], importe=f['importe'], figura=f['figura'], total=f['total'], moneda='ARS', cheque=f['solapa'] == PROPIOS,
                       numero=f['numero'], emision=f['emision'] and date.fromisoformat(f['emision']), aparte=bool(f['motivo']))
                  for f in pendientes(cliente, hoy) if f['solapa'] in (PAGAR, PROPIOS) and (not f['motivo'] or f['solapa'] == PROPIOS and f['motivo'] in CON_FECHA_PASADA) and f['importe'] > 0]
    if hay_listas(cliente):
        lista = vencimientos(cliente, hoy)
        buscar_debitos(cliente, lista, hoy)
        filas += [dict(origen=f['origen'], clave=f['clave'], clase='Préstamos' if f['origen'] == CUOTAS else 'Impuestos', quien=f['quien'], concepto=f['concepto'], empresa=f['empresa'],
                       fecha=f['fecha'], previsto=f['previsto'], importe=f['importe'], figura=f['figura'], moneda='ARS', debito=f.get('debito'))
                  for f in lista if not f['pagado'] and f['importe'] > 0]
    repetidas, usados = defaultdict(list), cheques_usados(cliente)
    for f in filas:
        f['gemelos'] = []
        if (f['origen'], f['clave']) in usados:
            continue  # Un cheque que ya pagó algo no es además otra deuda del mismo importe.
        if f.get('aparte'):
            continue  # No está sumado: juntarlo con lo cargado a mano lo haría desaparecer de la cuenta.
        # Lo vencido con bancos e impuestos no se resta en la caja: juntarlo con lo cargado a mano lo haría desaparecer de la cuenta.
        if f['clase'] in ('Proveedores', 'Cheques propios') or (f['previsto'] or f['fecha']) >= hoy:
            repetidas[nombre_simple(f['quien']), f['importe']].append(f)
    # Un comprobante que después llegó por otro lado va en ese renglón, aunque la caja lo cuente aparte.
    marcas, ya, estan = Marcas(cliente, hoy), set(), {(f['origen'], f['clave']): f for f in filas}
    unidos = vinculos(cliente)
    for c in comprobantes(cliente) if unidos else ():
        if c.pk in unidos and (f := estan.get(unidos[c.pk]['pago'])):
            f['gemelos'].append(dict(origen=COMPROBANTE, clave=str(c.pk), quien=c.quien, concepto=c.concepto or 'sin concepto', fecha=c.vence, moneda=c.moneda, figura=c.importe, importe=marcas.queda(COMPROBANTE, str(c.pk), c.importe)))
            ya.add(str(c.pk))
    for p in pagos(cliente, hoy):
        if p['origen'] == COMPROBANTE and p['clave'] in ya:
            continue
        fila = dict(origen=p['origen'], clave=p['clave'], clase='Contenedores' if not p['deuda'] else 'Cheques propios' if p['cheque'] else 'Cargado a mano', cheque=p['cheque'], quien=p['quien'], concepto=p['concepto'], empresa='', fecha=p['vencia'], previsto=p['previsto'],
                    importe=p['importe'], figura=p['figura'], moneda=p['moneda'], gemelos=[], socios=p['socios'], numero=None, emision=None)
        iguales = [f for n in {nombre_simple(p['quien']), nombre_simple(p['concepto'])} for f in repetidas.get((n, p['importe']), ())
                   if not f['gemelos'] and p['origen'] == 'Deudas' and p['moneda'] == 'ARS' and (p['vencia'] is None or abs((f['fecha'] - p['vencia']).days) <= CERCA)]
        if iguales:
            iguales[0]['gemelos'].append(fila)
        else:
            filas.append(fila)
    buscar_cheques(cliente, [f for f in filas if f.get('cheque') and f['fecha'] and f['moneda'] == 'ARS' and f['importe'] == f['figura']], hoy)
    return completar(cliente, hoy, filas)


def completar(cliente, hoy, filas):
    """Para cuándo es cada cosa y cuántos archivos tiene, por fecha."""
    archivos = defaultdict(int)
    for x in adjuntos(cliente).values_list('origen', 'clave'):
        archivos[x] += 1
    for f in filas:
        f['cuando'] = f['previsto'] or f['fecha']
        f['archivos'] = sum(archivos[x['origen'], x['clave']] for x in (f, *f['gemelos']))
    return sorted(filas, key=lambda f: (f['cuando'] is None, f['cuando'] or hoy, f['quien'], f['clave']))


def a_mano(cliente, hoy):
    """Lo que falta cobrar cargado acá y que no llegó por Tango. Si llegó, manda Tango, también para decir que ya se cobró."""
    suyos = list(comprobantes(cliente, cobros=True))
    if not suyos:
        return []
    unidos, marcas, filas = vinculos(cliente, cobros=True), Marcas(cliente, hoy), []
    for c in suyos:
        clave = str(c.pk)
        if c.pk not in unidos and (queda := marcas.queda(COBRO, clave, c.importe)):
            filas.append(dict(origen=COBRO, clave=clave, cheque=c.tipo == c.Tipo.CHEQUE, quien=c.quien, concepto=c.concepto or ('cheque' if c.tipo == c.Tipo.CHEQUE else 'sin concepto'), empresa='', fecha=c.vence,
                              previsto=marcas.dia(COBRO, clave), importe=queda, figura=c.importe, moneda=c.moneda))
    return filas


def por_cobrar(cliente, hoy):
    """Un renglón por cosa a cobrar. Los cheques con fecha pasada van aparte: no se sabe si ya se depositaron."""
    from .caja_futura import liberaciones  # Esa pantalla usa funciones de esta.
    from .cuentas import pendientes, tiene_tango
    filas = []
    if tiene_tango(cliente):
        filas += [dict(origen=f['solapa'], clave=f['clave'], cheque=f['solapa'] == TERCEROS, quien=f['quien'], concepto=f['detalle'], empresa=f['empresa'], fecha=f['fecha'], previsto=f['previsto'],
                       importe=f['importe'], figura=f['figura'], total=f['total'], moneda='ARS', aparte=f['motivo'] == 'pasado')
                  for f in pendientes(cliente, hoy) if es_cobro(f['solapa']) and f['motivo'] in ('', 'pasado') and f['importe'] > 0]
    for f in filas:
        f.update(gemelos=[], clase='Cheques' if f['cheque'] else 'Facturas')
    unidos = vinculos(cliente, cobros=True)
    if unidos:
        marcas, estan = Marcas(cliente, hoy), {(f['origen'], f['clave']): f for f in filas}
        for c in comprobantes(cliente, cobros=True):
            if c.pk in unidos and (f := estan.get(unidos[c.pk]['pago'])):
                f['gemelos'].append(dict(origen=COBRO, clave=str(c.pk), quien=c.quien, concepto=c.concepto or 'sin concepto', fecha=c.vence, moneda=c.moneda, figura=c.importe, importe=marcas.queda(COBRO, str(c.pk), c.importe)))
    filas += [dict(f, gemelos=[], clase='Cheques' if f['cheque'] else 'Cargado a mano', aparte=f['cheque'] and (f['previsto'] or f['fecha']) < hoy) for f in a_mano(cliente, hoy)]
    # Lo que se liberó después del último saldo todavía no se ve ahí: va junto, hoy, como en Cash flow.
    por_dia = defaultdict(list)
    for e in liberaciones(cliente, hoy):
        por_dia[max(e['fecha'], hoy)].append(e)
    for dia, suyos in por_dia.items():
        suma, n = sum(e['importe'] for e in suyos), sum(e['cuantos'] for e in suyos)
        filas.append(dict(origen=MERCADO, clave='', clase='Mercado Pago', cheque=False, quien='Mercado Pago libera', concepto=f"{n} venta{'' if n == 1 else 's'}", empresa='', fecha=dia, previsto=None, importe=suma, figura=suma, moneda=suyos[0]['moneda'], aparte=False, gemelos=[]))
    return completar(cliente, hoy, filas)


def buscar(cliente, hoy, origen, clave):
    return next((f for f in (por_cobrar if es_cobro(origen) else por_pagar)(cliente, hoy) if any((x['origen'], x['clave']) == (origen, clave) for x in (f, *f['gemelos']))), None)


# --- Lo que se puede hacer ------------------------------------------------------------------

def leer_importe(texto, que='el importe'):
    limpio = re.sub(r'(?i)^(u\$s|us\$|usd|ars|\$)', '', re.sub(r'\s+', '', texto or ''))
    if not limpio:
        raise ValidationError(f'Falta poner {que}.')
    if not NUMERO.fullmatch(limpio):
        raise ValidationError(f'No se entiende {que}. Escribilo así: 1.250.000,50')
    limpio = limpio.replace('.', '').replace(',', '.') if ',' in limpio or re.fullmatch(r'\d{1,3}(\.\d{3})+', limpio) else limpio
    try:
        valor = Decimal(limpio)
    except InvalidOperation:
        raise ValidationError(f'No se entiende {que}.') from None
    if not 0 < valor < Decimal('1e13'):
        raise ValidationError(f'Revisá {que}.')
    return valor


def leer_dia(texto, que, desde, hasta, fuera):
    try:
        dia = type(desde).fromisoformat(texto or '')
    except ValueError:
        raise ValidationError(f'Falta {que}.') from None
    if not desde <= dia <= hasta:
        raise ValidationError(fuera)
    return dia


def limpiar_nombre(nombre, si_no):
    return ''.join(c for c in unicodedata.normalize('NFC', nombre.replace('\\', '/').split('/')[-1]) if c.isprintable() and c not in '"<>')[-150:].strip() or si_no


def leer_archivo(archivo):
    """Se mira el contenido y no el nombre: un archivo cualquiera puede llamarse «factura.pdf»."""
    if archivo.size > MEGAS * 1024 * 1024:
        raise ValidationError(f'El archivo pesa más de {MEGAS} MB.')
    contenido = archivo.read()
    tipo = next((t for firma, t in FIRMAS if contenido.startswith(firma)), None)
    if tipo is None:
        raise ValidationError('El archivo tiene que ser PDF, JPG o PNG.')
    return dict(nombre=limpiar_nombre(archivo.name, 'comprobante'), tipo=tipo, contenido=contenido, sha256=hashlib.sha256(contenido).hexdigest())


class Gestion:
    """Cada cosa que se guarda pasa por `acceso`, que mira el permiso y anota quién fue. Todo o nada."""

    def __init__(self, acceso, cliente):
        self.acceso, self.cliente, self.hoy = acceso, cliente, timezone.localdate()

    def _guardar(self, modelo, **datos):
        return self.acceso.guardar(modelo(cliente=self.cliente, creado_por=self.acceso.usuario, **datos))

    def _trabar(self):
        # Dos toques seguidos en el botón entran de a uno: el segundo ya ve lo que hizo el primero.
        m.Cliente.objects.select_for_update().get(pk=self.cliente.pk)

    def _pendiente(self, origen, clave, datos):
        queda = datos.get('queda')
        fila = buscar(self.cliente, self.hoy, origen, clave)
        if fila is None:
            raise ValidationError(f"Este {lado(origen)['uno']} ya no está pendiente.")
        # Se comparan como números: «100» y «100.00» son lo mismo.
        if not re.fullmatch(r'\d{1,13}(\.\d{1,6})?', queda or '', re.ASCII) or Decimal(queda) != fila['importe'] or datos.get('visto', visto(fila)) != visto(fila):
            raise ValidationError('Este pendiente cambió mientras lo mirabas. Fijate y volvé a confirmarlo.')
        return fila

    def _marcar(self, fila, tipo, dia, importe=None, pesos=None, cuenta=''):
        primera = None
        for n, x in enumerate((fila, *fila['gemelos'])):
            datos = dict(grupo=primera.grupo) if primera else {}
            marca = self._guardar(m.Marca, origen=x['origen'], clave=x['clave'], tipo=tipo, dia=dia, importe=importe, pesos=pesos, cuenta=cuenta, repetida=bool(n), figuraba=x['figura'], quedaba=x['importe'],
                                  quien=x['quien'], concepto=x['concepto'], moneda=x['moneda'], vencia=x['fecha'], **datos)
            primera = primera or marca
        return primera

    @transaction.atomic
    def pagar(self, origen, clave, datos):
        self._trabar()
        fila, t = self._pendiente(origen, clave, datos), lado(origen)
        dia = leer_dia(datos.get('dia'), f"el día del {t['uno']}", self.hoy - timedelta(days=365), self.hoy, f"El día del {t['uno']} no puede ser futuro. Si es más adelante, usá «Otra fecha»." if (datos.get('dia') or '') > str(self.hoy) else f"Revisá el día del {t['uno']}.")
        importe = leer_importe(datos.get('importe'))
        if importe > fila['importe'] * DE_MAS:
            raise ValidationError(f"Es bastante más de lo que falta {'cobrar' if t['cobro'] else 'pagar'}. Revisá el importe.")
        cuentas, cuenta = cuentas_de_pago(self.cliente, self.hoy), datos.get('cuenta') or ''
        # Un cheque no se cobra ni se paga con otro cheque.
        con_cheque = cuenta == CHEQUE and not fila.get('cheque')
        if cuenta != OTRA and not con_cheque and cuenta not in cuentas:
            raise ValidationError('Elegí en qué cuenta entró.' if t['cobro'] else 'Elegí de qué cuenta salió.')
        pesos, moneda = None, 'ARS' if con_cheque else cuentas[cuenta]['moneda'] if cuenta != OTRA else fila['moneda']
        if fila['moneda'] != 'ARS' and moneda == 'ARS':
            pesos = leer_importe(datos.get('pesos'), 'de cuántos pesos es el cheque' if con_cheque else t['pesos'][0].lower() + t['pesos'][1:])
        elif fila['moneda'] == 'ARS' and moneda != 'ARS':
            raise ValidationError(f"Es un {t['uno']} en pesos: elegí una cuenta en pesos.")
        elif fila['moneda'] == 'ARS' and datos.get('saldar') and importe < fila['importe']:
            # Lo que falta fue una retención o un descuento: no queda nada pendiente y a la caja va lo que se movió.
            importe, pesos = fila['importe'], importe
        vence = leer_dia(datos.get('vence_cheque'), 'la fecha del cheque', self.hoy - timedelta(days=60), self.hoy + timedelta(days=730), 'Revisá la fecha del cheque.') if con_cheque else None
        marca = self._marcar(fila, m.Marca.Tipo.PAGO, dia, importe, pesos, cuenta)
        if con_cheque:
            self._anotar_cheque(fila, marca, pesos or importe, dia, vence, t['cobro'])
        return marca

    def _anotar_cheque(self, fila, marca, importe, dia, vence, cobro):
        """La factura queda cobrada o pagada y ahora falta el cheque. Si ese cheque ya estaba, de Tango o cargado a mano, no se carga otro: se anota cuál es."""
        from .compromisos import CERCA, nombre_simple
        # Un cheque propio tiene que ser del mismo día: tomar uno por otro haría desaparecer un débito.
        quien, margen, tipo = nombre_simple(fila['quien']), timedelta(days=CERCA if cobro else 0), m.Comprobante.Tipo.CHEQUE if cobro else m.Comprobante.Tipo.PROPIO
        usados, posibles = cheques_usados(self.cliente, cobro), None if cobro else self._cheques_de_despues(fila)
        # Un cheque de Tango sirve si no lo rechazaron y hoy figura por ese importe, no por uno que tuvo antes.
        sirve = lambda f: f['vigente'] == importe and not re.search('anulad|rechazad', f['estado'].casefold()) and (posibles is None or f['pago'][1] in posibles)
        unidos, a_mano = vinculos(self.cliente, cobro), []
        for c in comprobantes(self.cliente, cobro).filter(tipo=tipo):
            uno, par = (origen_de(c), str(c.pk)), unidos.get(c.pk)
            if uno not in usados and (par is None or sirve(par)) and c.moneda == 'ARS' and c.importe == importe and nombre_simple(c.quien) == quien and abs(c.vence - vence) <= margen:
                a_mano.append((par['pago'] if par else uno, c.vence))
        de_tango = [(f['pago'], f['fecha']) for f in candidatas(self.cliente, vence - margen, vence + margen, tipo=tipo).get((quien, importe), ()) if sirve(f)]
        pendientes = {(x['origen'], x['clave']) for f in (por_cobrar if cobro else por_pagar)(self.cliente, self.hoy) for x in (f, *f['gemelos'])}
        # Uno que ya se depositó tiene que ser del mismo día: si no, el cheque nuevo de un cliente que paga siempre lo mismo se confundiría con el anterior.
        sirven = sorted((pago not in pendientes, abs(dia_ - vence), pago) for pago, dia_ in {*a_mano, *de_tango} if pago not in usados and (pago in pendientes or dia_ == vence))
        marca.falta_cheque = not sirven or not sirven[0][0]
        if sirven:
            marca.cheque = ' '.join(sirven[0][2])
            self.acceso.guardar(marca)
            return
        self._guardar(m.Comprobante, tipo=tipo, envio=marca.grupo, revisado=timezone.now(), quien=fila['quien'][:120], concepto=f"Cheque por {fila['concepto']}"[:200], importe=importe, moneda='ARS', fecha=min(dia, vence), vence=vence)

    def _cheques_de_despues(self, fila):
        """Los cheques de Tango que pueden haber pagado esta factura de Tango: los hechos después de la lista de facturas. Si ya estaban y la factura sigue pendiente, pagaron otra cosa."""
        if fila['origen'] != PAGAR:
            return None
        from .cuentas import armar, es_posterior, fotos
        vieja = fotos(self.cliente).get((PAGAR, fila['empresa']))
        return {f['clave'] for f in armar(self.cliente, self.hoy)[0] if f['solapa'] == PROPIOS and f['empresa'] == fila['empresa'] and vieja and es_posterior(f, vieja)}

    @transaction.atomic
    def pasar(self, origen, clave, datos):
        self._trabar()
        fila = self._pendiente(origen, clave, datos)
        dia = leer_dia(datos.get('dia'), 'la fecha nueva', self.hoy, self.hoy + timedelta(days=730), 'La fecha nueva tiene que ser de hoy en adelante.')
        return self._marcar(fila, m.Marca.Tipo.FECHA, dia)

    @transaction.atomic
    def deshacer(self, pk):
        self._trabar()
        marca = m.Marca.objects.filter(cliente=self.cliente, pk=pk, deshecha_en=None).first()
        if marca is None:
            raise ValidationError('Eso ya estaba deshecho.')
        juntas = list(m.Marca.objects.filter(cliente=self.cliente, grupo=marca.grupo, deshecha_en=None))
        for x in juntas:
            # Cada pago parcial se calculó sobre el anterior: se deshacen del último al primero.
            if x.tipo == m.Marca.Tipo.PAGO and m.Marca.objects.filter(cliente=self.cliente, origen=x.origen, clave=x.clave, tipo=x.tipo, deshecha_en=None, pk__gt=x.pk).exclude(grupo=x.grupo).exists():
                raise ValidationError(f"Hay un {lado(x.origen)['uno']} posterior. Deshacé primero ese.")
            if x.cheque and m.Marca.objects.filter(cliente=self.cliente, tipo=x.tipo, deshecha_en=None, pk__gt=x.pk, **dict(zip(('origen', 'clave'), x.cheque.split(' ', 1)))).exists():
                raise ValidationError('El cheque de este ' + ('cobro ya está cobrado' if es_cobro(x.origen) else 'pago ya está debitado') + '. Deshacé primero eso.')
        cheque = comprobantes(self.cliente, es_cobro(marca.origen)).filter(envio=marca.grupo).first()
        if cheque:  # Nació con esta marca y se va con ella.
            if self._marcado(cheque):
                raise ValidationError(f"El cheque de este {lado(marca.origen)['uno']} ya tiene algo marcado. Deshacé primero eso.")
            self._sacar(cheque)
        for x in juntas:
            x.deshecha_en, x.deshecha_por = timezone.now(), self.acceso.usuario
            self.acceso.guardar(x)
        return marca

    @transaction.atomic
    def adjuntar(self, archivo, origen='', clave=''):
        datos = leer_archivo(archivo)
        datos['leido'] = leer_comprobante(self.cliente, datos['contenido'], datos['tipo'])  # Antes de trabar: puede tardar.
        self._trabar()
        # Los borradores que nadie confirmó no se guardan más de un día.
        m.Adjunto.objects.filter(cliente=self.cliente, clave='', creado__lt=timezone.now() - timedelta(days=1)).delete()
        if clave and adjuntos(self.cliente).filter(origen=origen, clave=clave, sha256=datos['sha256']).exists():
            raise ValidationError('Ese archivo ya está adjunto.')
        return self._guardar(m.Adjunto, origen=origen, clave=clave, **datos)

    def borrador(self, pk):
        """El archivo ya subido de un formulario que todavía no se terminó. Solo el propio."""
        return m.Adjunto.objects.filter(cliente=self.cliente, clave='', creado_por=self.acceso.usuario, pk=pk).first() if str(pk or '').isdigit() else None

    def leer(self, datos, cobro=False):
        quien, concepto = (' '.join((datos.get(c) or '').split()) for c in ('quien', 'concepto'))
        if not quien:
            raise ValidationError('Falta quién tiene que pagar.' if cobro else 'Falta a quién hay que pagarle.')
        if len(quien) > 120 or len(concepto) > 200:
            raise ValidationError('El nombre o el concepto es demasiado largo.')
        if datos.get('moneda') not in m.Moneda.values:
            raise ValidationError('Elegí la moneda.')
        importe, lejos = leer_importe(datos.get('importe')), timedelta(days=1825)
        fecha = leer_dia(datos.get('fecha'), 'la fecha del comprobante', self.hoy - lejos, self.hoy + timedelta(days=60), 'Revisá la fecha del comprobante.')
        vence = leer_dia(datos.get('vence'), 'cuándo vence', self.hoy - lejos, self.hoy + lejos, 'Revisá cuándo vence.')
        if vence < fecha:
            raise ValidationError('El vencimiento no puede ser anterior a la fecha del comprobante.')
        tipos = m.Comprobante.Tipo
        tipo = (tipos.CHEQUE if cobro else tipos.PROPIO) if datos.get('cheque') else tipos.COBRAR if cobro else tipos.PAGAR
        return dict(tipo=tipo, quien=quien, concepto=concepto, importe=importe, moneda=datos['moneda'], fecha=fecha, vence=vence)

    def parecidos(self, leido, archivo=None, menos=None):
        """Lo que ya está y puede ser lo mismo, pendiente o recién marcado: coinciden dos cosas entre importe, nombre y número. O la misma factura, en el mismo archivo o en otro."""
        from .compromisos import nombre_simple
        cobro = leido['tipo'] in TIPOS_COBRO
        nombre, concepto, menos = nombre_simple(leido['quien']), nombre_simple(leido['concepto']), (COBRO if cobro else COMPROBANTE, str(menos))
        filas = [f for f in (por_cobrar if cobro else por_pagar)(self.cliente, self.hoy) if f['origen'] != MERCADO]
        estan = {(x['origen'], x['clave']) for f in filas for x in (f, *f['gemelos'])}
        for x in m.Marca.objects.filter(cliente=self.cliente, tipo=m.Marca.Tipo.PAGO, repetida=False, deshecha_en=None, creado__gte=timezone.now() - timedelta(days=90)).order_by('-pk'):
            if es_cobro(x.origen) == cobro and (x.origen, x.clave) not in estan:
                estan.add((x.origen, x.clave))
                filas.append(dict(origen=x.origen, clave=x.clave, quien=x.quien, concepto=x.concepto, importe=x.figuraba, figura=x.figuraba, moneda=x.moneda, cuando=x.vencia, previsto=None, gemelos=[], pagado=True))
        iguales, numero = [], numero_de(leido['concepto'])
        for f in filas:
            otro = nombre_simple(f['quien'])
            importe = f['moneda'] == leido['moneda'] and leido['importe'] in (f['importe'], f['figura'], f.get('total'))
            coinciden = importe, bool(otro) and (nombre in otro or otro in nombre or otro == concepto), numero is not None and any(numero == numero_de(x['concepto']) for x in (f, *f['gemelos']))
            if sum(coinciden) > 1 and (f['origen'], f['clave']) != menos:
                iguales.append(f)
        repetido = None
        if archivo:
            misma = misma_factura(archivo.leido)
            repetido = adjuntos(self.cliente).exclude(origen='Compra').filter(Q(sha256=archivo.sha256) | Q(**misma) if misma else Q(sha256=archivo.sha256)).exclude(origen=menos[0], clave=menos[1]).first()
        return iguales, repetido

    def cargado(self, envio):
        """Lo que ya cargó este mismo formulario, si llegó dos veces."""
        return m.Comprobante.objects.filter(cliente=self.cliente, envio=envio).first() if envio else None

    @transaction.atomic
    def cargar(self, leido, archivo=None, envio=None):
        self._trabar()
        nuevo = self._guardar(m.Comprobante, envio=envio, revisado=timezone.now(), **leido)
        if archivo:
            self.asignar(archivo, origen_de(nuevo), str(nuevo.pk))
        return nuevo

    @transaction.atomic
    def asignar(self, archivo, origen, clave):
        self._trabar()
        if not m.Adjunto.objects.filter(pk=archivo.pk, cliente=self.cliente, clave='', creado_por=self.acceso.usuario).exists():
            raise ValidationError('Ese archivo ya se usó. Elegilo de nuevo.')
        if adjuntos(self.cliente).filter(origen=origen, clave=clave, sha256=archivo.sha256).exists():
            raise ValidationError('Ese archivo ya está adjunto.')
        archivo.origen, archivo.clave = origen, clave
        self.acceso.guardar(archivo)

    @transaction.atomic
    def soltar(self, pk):
        """Quita un archivo adjunto por error. En la base queda, con la fecha en que se quitó."""
        archivo = adjuntos(self.cliente).filter(pk=pk).first()
        if archivo is None:
            raise ValidationError('Ese archivo ya no está.')
        archivo.borrado_en = timezone.now()
        self.acceso.guardar(archivo)

    def _marcado(self, c):
        return m.Marca.objects.filter(cliente=self.cliente, origen=origen_de(c), clave=str(c.pk), deshecha_en=None).exists()

    def _sacar(self, c):
        c.borrado_en = timezone.now()
        # Sus archivos se van con él: si no, volver a cargar el mismo avisaría que ya está.
        for archivo in adjuntos(self.cliente).filter(origen=origen_de(c), clave=str(c.pk)):
            archivo.borrado_en = c.borrado_en
            self.acceso.guardar(archivo)
        return self.acceso.guardar(c)

    def propio(self, clave, cobro=False):
        """Un comprobante que todavía se puede corregir o quitar: nadie marcó nada sobre él y no nació al cobrar o pagar una factura."""
        c = comprobantes(self.cliente, cobro).filter(pk=clave).first() if str(clave).isdigit() else None
        activas = m.Marca.objects.filter(cliente=self.cliente, deshecha_en=None)
        if c is None or self._marcado(c) or c.envio and activas.filter(grupo=c.envio).exists() or activas.filter(cheque=f'{origen_de(c)} {c.pk}').exists():
            return None
        return c

    @transaction.atomic
    def corregir(self, clave, leido):
        self._trabar()
        c = self.propio(clave, leido['tipo'] in TIPOS_COBRO)
        if c is None:
            raise ValidationError('Este comprobante tiene algo marcado. Deshacelo primero.')
        for campo, valor in leido.items():
            setattr(c, campo, valor)
        c.revisado = timezone.now()
        return self.acceso.guardar(c)

    @transaction.atomic
    def quitar(self, clave, cobro=False):
        self._trabar()
        c = self.propio(clave, cobro)
        if c is None:
            raise ValidationError('Este comprobante tiene algo marcado. Deshacelo primero.')
        return self._sacar(c)
