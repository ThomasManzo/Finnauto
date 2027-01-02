"""Gastos y caja en efectivo: lo que se gasta, lo que entra y lo que se cuenta, cargado desde la plataforma en un renglón («nafta 45 mil, caja»).

La caja en efectivo vale lo último que se contó más lo que se movió después. Lo que sale de un banco se resta hasta que el saldo de ese banco lo muestre,
con la misma regla que lo marcado en «Por pagar»: así un gasto no se cuenta dos veces.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
import re
import unicodedata

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from . import models as m
from .bancos import normalizar
from .gestion import OTRA, Gestion, cuentas_de_pago, es_cobro, leer_dia, leer_importe

GASTO, INGRESO, PASE, CONTEO = (t.value for t in m.Gasto.Tipo)
EFECTIVO = 'efectivo'
DIAS_ANTES = 31  # Antes de contar la caja por primera vez no se sabe cuánto había: el gráfico repite ese número para no dibujar un salto que no existió.
SOCIOS, OTROS = 'Retiro de socios', 'Otros'
# Cada categoría con las palabras que la delatan. Si el mismo concepto ya se cargó, manda la que se eligió esa vez.
CATEGORIAS = {
    'Viajes y combustible': 'nafta gasoil combustible peaje peajes uber taxi remis estacionamiento cochera pasaje pasajes hotel viatico viaticos sube',
    'Comida': 'comida almuerzo cena cafe desayuno supermercado agua vianda viandas',
    'Fletes y envíos': 'flete fletes envio envios correo moto cadete mensajeria andreani oca',
    'Sueldos': 'sueldo sueldos jornal jornales adelanto adelantos aguinaldo changa',
    'Alquiler y servicios': 'alquiler expensas luz gas internet telefono celular edenor edesur metrogas aysa',
    'Mercadería e insumos': 'mercaderia insumo insumos embalaje cajas bolsas materiales',
    'Oficina y limpieza': 'libreria papeleria limpieza resma tinta toner oficina',
    'Arreglos': 'arreglo arreglos reparacion mecanico service plomero electricista pintura ferreteria repuesto repuestos',
    'Impuestos y honorarios': 'impuesto impuestos iva iibb patente multa contador contadora abogado abogada honorario honorarios monotributo sellado',
    'Publicidad y sistemas': 'publicidad sistema suscripcion licencia dominio hosting imprenta',
    SOCIOS: 'socio socios retiro retiros dividendo dividendos', OTROS: ''}
DE_LA_PALABRA = {palabra: nombre for nombre, palabras in CATEGORIAS.items() for palabra in palabras.split()}


# --- La caja en efectivo --------------------------------------------------------------------

def vigentes(cliente):
    return m.Gasto.objects.filter(cliente=cliente, borrado_en=None)


def patas(g):
    """De dónde sale y a dónde entra: un pase entre cuentas propias toca dos."""
    return [(g.cuenta, -g.importe), (g.hacia, g.importe)] if g.tipo == PASE else [(g.cuenta, g.importe if g.tipo == INGRESO else -g.importe)]


def lleva_caja(cliente, moneda):
    """Si las cajas en pesos ya llegan del sistema del cliente, acá no se lleva otra: sería la misma plata dos veces."""
    return moneda != 'ARS' or not m.Carga.objects.filter(cliente=cliente, solapa__in=('Cierres_caja', 'Caja_movimientos')).exists()


def arqueos(cliente, moneda):
    """Los conteos, con lo que tendría que haber habido en cada uno, y los movimientos posteriores al último.
    Un gasto que se carga tarde, con fecha anterior al conteo, no cambia lo que hay: explica la diferencia."""
    clave = f'{moneda} {EFECTIVO}'
    suyos = list(vigentes(cliente).filter(Q(cuenta=clave) | Q(hacia=clave)))
    movio = [((g.dia, g.creado), valor) for g in suyos if g.tipo != CONTEO for cuenta, valor in patas(g) if cuenta == clave]
    movio += [((x.dia, x.creado), (x.pesos or x.importe) * (1 if es_cobro(x.origen) else -1))
              for x in m.Marca.objects.filter(cliente=cliente, deshecha_en=None, tipo=m.Marca.Tipo.PAGO, repetida=False, cuenta=clave)]
    movio.sort(key=lambda x: x[0])
    conteos, anterior = [], None
    for g in sorted((g for g in suyos if g.tipo == CONTEO), key=lambda g: (g.dia, g.creado)):
        cuando = g.dia, g.creado
        esperado = None if anterior is None else anterior.importe + sum((v for c, v in movio if (anterior.dia, anterior.creado) < c < cuando), Decimal(0))
        conteos.append(dict(conteo=g, esperado=esperado, diferencia=None if esperado is None else g.importe - esperado))
        anterior = g
    return conteos, movio


def saldos(conteos, movio):
    """{día: con cuánto terminó}, desde el primer conteo."""
    if not conteos:
        return {}
    primero, por_dia = conteos[0]['conteo'], {}
    eventos = sorted([((c['conteo'].dia, c['conteo'].creado), 1, c['conteo'].importe) for c in conteos] + [(cuando, 0, valor) for cuando, valor in movio if cuando > (primero.dia, primero.creado)], key=lambda e: e[:2])
    saldo = Decimal(0)
    for (dia, _), contado, valor in eventos:
        saldo = valor if contado else saldo + valor
        por_dia[dia] = saldo
    return por_dia


def efectivo(cliente, hoy, moneda):
    """La caja con la misma forma que las demás cuentas, o None si nunca se contó."""
    if not lleva_caja(cliente, moneda):
        return None
    conteos, movio = arqueos(cliente, moneda)
    por_dia = {d: v for d, v in saldos(conteos, movio).items() if d <= hoy}
    if not por_dia:
        return None
    desde = min(por_dia)
    return dict(nombre='Efectivo', ids=[EFECTIVO], caja=True, aca=True, cierre=conteos[-1]['conteo'].dia, desde=desde, saldos={desde - timedelta(days=DIAS_ANTES): conteos[0]['conteo'].importe, **por_dia})


# --- Leer un renglón ------------------------------------------------------------------------

NUM = r'(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2}|\.\d{1,2})?(?![\d])'
VECES = {'mil': 1000, 'k': 1000, 'luca': 1000, 'lucas': 1000, 'millon': 10**6, 'millones': 10**6, 'palo': 10**6, 'palos': 10**6}
EN_DOLARES = r'u\$s|us\$|usd|dolares|dolar'
IMPORTE = re.compile(rf'(?<![\w.,/$-])(?P<antes>{EN_DOLARES}|\$)?\s*(?P<num>{NUM})\s*(?P<veces>{"|".join(sorted(VECES, key=len, reverse=True))})?(?![\w/-])(?:\s*(?:de\s+)?(?P<despues>{EN_DOLARES}|pesos|ars)\b)?', re.ASCII)
DIAS_SEMANA = ('lunes', 'martes', 'miercoles', 'jueves', 'viernes', 'sabado', 'domingo')
NEXOS = r'(?:de|del|desde|con|por|en|a|al|la|el|mi|para)'
CAJA = re.compile(rf'(?:\b{NEXOS}\s+)*\b(?:efectivo|cash|caja(?: chica)?(?!\s+de\b))\b')
ENTRA = re.compile(r'^\s*(?:(?:entro|entraron|ingreso|ingresaron|recibi|recibimos)\b|(?=(?:cobre|cobramos|venta|ventas|vendi|vendimos)\b))')
SALE = re.compile(r'^\s*(?:pague|pagamos|gaste|gastamos|gasto|pago|compre|compramos)\b')
RETIRA = re.compile(r'^\s*(?:saque|sacamos|retire|retiramos|retiro|extraje|extraccion)\b')
DEPOSITA = re.compile(r'^\s*(?:deposite|depositamos|deposito)\b')
PASA = re.compile(r'^\s*(?:pase|pasamos|transferi|transferimos|transferencia)\b')


def plano(texto):
    """Sin acentos y en minúsculas, con el mismo largo: lo encontrado se puede tachar en el texto original."""
    return ''.join(unicodedata.normalize('NFD', c)[0].lower()[:1] or ' ' for c in texto)


def leer_renglon(cliente, texto, cuentas, hoy):
    """Propone, nunca guarda. Lo que no está claro queda vacío para que lo complete la persona."""
    texto = unicodedata.normalize('NFC', ' '.join((texto or '').split()))[:200]
    bajo = plano(texto)

    def tachar(donde):
        nonlocal texto, bajo
        a, b = donde
        texto, bajo = (t[:a] + ' ' * (b - a) + t[b:] for t in (texto, bajo))

    dia = hoy
    leido = dia_del_renglon(bajo, hoy)
    if leido:
        dia, donde = leido
        tachar(donde)
    importe, moneda, donde = importe_del_renglon(bajo)
    for x in donde:
        tachar(x)
    halladas = []
    for nombre, claves in nombres_de(cuentas, moneda).items():
        hallada = re.search(rf'(?:\b{NEXOS}\s+)*\b{re.escape(nombre)}\b', bajo)
        if hallada:
            halladas.append((hallada.start(), claves))
            tachar(hallada.span())
    hallada, en_efectivo = CAJA.search(bajo), f'{moneda} {EFECTIVO}'
    if hallada:
        halladas.append((hallada.start(), {en_efectivo}))
        tachar(hallada.span())
    # Dos cuentas del mismo banco: no se elige por la persona.
    halladas = [next(iter(claves)) if len(claves) == 1 else '' for _, claves in sorted(halladas, key=lambda x: x[0])]
    halladas = [k if k in cuentas else '' for k in halladas]
    caja = en_efectivo if en_efectivo in cuentas else ''
    tipo, cuenta, hacia = GASTO, halladas[0] if halladas else None, ''
    banco = bool(halladas) and halladas != [caja]
    if banco and (verbo := RETIRA.search(bajo)):
        tipo, cuenta, hacia = PASE, next((k for k in halladas if k != caja), ''), caja
    elif banco and (verbo := DEPOSITA.search(bajo)):
        tipo, cuenta, hacia = PASE, caja, next((k for k in halladas if k != caja), '')
    elif len(halladas) > 1 and (verbo := PASA.search(bajo)):
        tipo, cuenta, hacia = PASE, halladas[0], halladas[1]
    elif verbo := ENTRA.search(bajo):
        tipo = INGRESO
    else:
        verbo = SALE.search(bajo)
    if verbo and verbo.end():
        tachar(verbo.span())
    concepto = re.sub(rf'^(?:(?:{NEXOS})\s+)+|(?:\s+(?:{NEXOS}))+$', '', ' '.join(re.sub(r'\s+([,;.])', r'\1', texto).split()).strip(' ,;.:-'), flags=re.I).strip(' ,;.:-')
    concepto = concepto[:1].upper() + concepto[1:]
    antes = de_antes(cliente, concepto, tipo) if concepto and tipo != PASE else None
    if cuenta is None:
        cuenta = antes.cuenta if antes and antes.moneda == moneda and (antes.cuenta in cuentas or antes.cuenta == OTRA) else caja
    return dict(tipo=tipo, concepto=concepto, importe=importe, moneda=moneda, dia=dia, cuenta=cuenta, hacia=hacia,
                categoria='' if tipo != GASTO else antes.categoria if antes else next((DE_LA_PALABRA[p] for p in re.findall(r'\w+', plano(concepto)) if p in DE_LA_PALABRA), ''))


def dia_del_renglon(bajo, hoy):
    if x := re.search(r'\b(anteayer|antes de ayer|ayer|hoy)\b', bajo):
        return hoy - timedelta(days={'hoy': 0, 'ayer': 1}.get(x[1], 2)), x.span()
    if x := re.search(r'(?:\b(?:el|del)\s+)?(?<![\d/.,-])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/])', bajo):
        try:
            anio = int(x[3]) + (2000 if len(x[3]) == 2 else 0) if x[3] else hoy.year
            dia = date(anio, int(x[2]), int(x[1]))
            return (dia.replace(year=anio - 1) if not x[3] and dia > hoy else dia), x.span()
        except ValueError:
            return None
    if x := re.search(rf'\b(?:el|del)\s+({"|".join(DIAS_SEMANA)})\b', bajo):
        return hoy - timedelta(days=(hoy.weekday() - DIAS_SEMANA.index(x[1])) % 7), x.span()
    if (x := re.search(rf'\b(?:el|del)\s+(\d{{1,2}})(?![\w.,/]|\s*(?:{"|".join(VECES)}|{EN_DOLARES}|pesos)\b)', bajo)) and 1 <= int(x[1]) <= 31:
        for atras in range(62):  # El último día con ese número.
            if (hoy - timedelta(days=atras)).day == int(x[1]):
                return hoy - timedelta(days=atras), x.span()
    return None


def importe_del_renglon(bajo):
    """El importe, la moneda y qué partes del texto son. Con dos números que podrían ser, no se elige."""
    hallados = []
    for x in IMPORTE.finditer(bajo):
        entero = x['num']
        entero = entero.replace('.', '').replace(',', '.') if ',' in entero or re.fullmatch(r'\d{1,3}(\.\d{3})+', entero) else entero
        hallados.append(dict(valor=Decimal(entero) * VECES.get(x['veces'], 1), veces=VECES.get(x['veces'], 1), con_marca=bool(x['antes'] or x['veces'] or x['despues']), donde=[x.span()],
                             moneda='USD' if any(re.fullmatch(EN_DOLARES, x[g] or '') for g in ('antes', 'despues')) else 'ARS'))
    for uno, otro in zip(hallados, hallados[1:]):  # «Un millón 200 mil» es uno solo.
        if uno['veces'] == 10**6 and otro['veces'] == 1000 and not bajo[uno['donde'][-1][1]:otro['donde'][0][0]].strip(' y'):
            uno.update(valor=uno['valor'] + otro['valor'], donde=uno['donde'] + otro['donde'], moneda=max(uno['moneda'], otro['moneda']))
            otro['valor'] = None
    hallados = [h for h in hallados if h['valor']]
    # Primero lo que dice «$» o «mil». Si no, los números chicos pueden ser una cantidad («2 bidones»).
    for sirven in ([h for h in hallados if h['con_marca']], hallados if len(hallados) == 1 else [h for h in hallados if h['valor'] >= 100]):
        if len(sirven) == 1:
            return sirven[0]['valor'], sirven[0]['moneda'], sirven[0]['donde']
        if sirven:
            break
    return None, 'USD' if any(h['moneda'] == 'USD' for h in hallados) else 'ARS', []


def nombres_de(cuentas, moneda):
    """Cómo puede nombrar la gente a cada cuenta: {nombre: claves}. El más largo primero."""
    from .inicio import reconocer
    nombres = defaultdict(set)
    for clave, c in cuentas.items():
        if c['moneda'] == moneda and clave != f'{moneda} {EFECTIVO}':
            for nombre in {c['nombre'], reconocer(c['nombre'])['entidad']}:
                nombres[normalizar(nombre).lower()].add(clave)
            if normalizar(c['nombre']).startswith('MERCADO PAGO'):
                nombres['mp'].add(clave)
    return dict(sorted(nombres.items(), key=lambda x: -len(x[0])))


def de_antes(cliente, concepto, tipo):
    from .compromisos import nombre_simple
    igual = nombre_simple(concepto)
    return next((g for g in vigentes(cliente).filter(tipo=tipo).order_by('-pk')[:500] if nombre_simple(g.concepto) == igual), None)


# --- Guardar --------------------------------------------------------------------------------

class Caja(Gestion):
    def leer_gasto(self, datos):
        tipo, concepto = datos.get('tipo'), ' '.join((datos.get('concepto') or '').split())
        if tipo not in (GASTO, INGRESO, PASE):
            raise ValidationError('Elegí si es un gasto, un ingreso o un pase.')
        if not concepto and tipo != PASE:
            raise ValidationError('Falta en qué se gastó.' if tipo == GASTO else 'Falta de qué es el ingreso.')
        if len(concepto) > 200:
            raise ValidationError('El concepto es demasiado largo.')
        importe, moneda = leer_importe(datos.get('importe')), datos.get('moneda')
        if moneda not in m.Moneda.values:
            raise ValidationError('Elegí la moneda.')
        dia = leer_dia(datos.get('dia'), 'el día', self.hoy - timedelta(days=365), self.hoy, 'El día no puede ser futuro. Lo que falta pagar va en «Por pagar».' if (datos.get('dia') or '') > str(self.hoy) else 'Revisá el día.')
        cuentas, cuenta, hacia = cuentas_de_pago(self.cliente, self.hoy), datos.get('cuenta') or '', (datos.get('hacia') or '') if tipo == PASE else ''
        for clave, que in ((cuenta, 'Elegí a dónde entró.' if tipo == INGRESO else 'Elegí de dónde salió.'), *([(hacia, 'Elegí a dónde fue.')] if tipo == PASE else [])):
            if clave != OTRA and clave not in cuentas:
                raise ValidationError(que)
            if clave != OTRA and cuentas[clave]['moneda'] != moneda:
                raise ValidationError(f"{cuentas[clave]['nombre']} no es una cuenta en {'dólares' if moneda == 'USD' else 'pesos'}.")
        if tipo == PASE and cuenta == hacia:
            raise ValidationError('Un pase va de una cuenta a otra distinta.')
        categoria = datos.get('categoria') or ''
        if categoria and categoria not in CATEGORIAS:
            raise ValidationError('Elegí una categoría de la lista.')
        return dict(tipo=tipo, concepto=concepto or 'Pase entre cuentas', importe=importe, moneda=moneda, dia=dia, cuenta=cuenta, hacia=hacia, categoria=(categoria or OTROS) if tipo == GASTO else '')

    def ya_estan(self, g):
        """Lo que ya está y puede ser lo mismo: algo de «Por pagar» o «Por cobrar», o el mismo renglón cargado antes."""
        from .compromisos import nombre_simple
        iguales = []
        if g['tipo'] != PASE:
            tipos = m.Comprobante.Tipo
            iguales = self.parecidos(dict(g, tipo=tipos.PAGAR if g['tipo'] == GASTO else tipos.COBRAR, quien=g['concepto']))[0]
        mismo = next((x for x in vigentes(self.cliente).filter(tipo=g['tipo'], dia=g['dia'], importe=g['importe'], moneda=g['moneda'], cuenta=g['cuenta']) if nombre_simple(x.concepto) == nombre_simple(g['concepto'])), None)
        return iguales, mismo

    @transaction.atomic
    def cargar_gasto(self, g, envio, archivo=None, borrador=None):
        self._trabar()
        ya = m.Gasto.objects.filter(cliente=self.cliente, envio=envio).first()
        if ya:
            return ya
        nuevo = self._guardar(m.Gasto, envio=envio, **g)
        if archivo:
            self.adjuntar(archivo, 'Gasto', str(nuevo.pk))
        elif borrador:
            self.asignar(borrador, 'Gasto', str(nuevo.pk))
        return nuevo

    @transaction.atomic
    def contar(self, datos, envio):
        self._trabar()
        moneda = datos.get('moneda')
        if moneda not in m.Moneda.values or not lleva_caja(self.cliente, moneda):
            raise ValidationError('Esa caja no se lleva acá.')
        ya = m.Gasto.objects.filter(cliente=self.cliente, envio=envio).first()
        if ya:
            return ya
        # Una caja vacía también se cuenta.
        importe = Decimal(0) if re.fullmatch(r'\s*\$?\s*0+([.,]0+)?\s*', datos.get('importe') or '', re.ASCII) else leer_importe(datos.get('importe'), 'cuánto hay')
        return self._guardar(m.Gasto, envio=envio, tipo=CONTEO, concepto='Conteo', importe=importe, moneda=moneda, dia=self.hoy, cuenta=f'{moneda} {EFECTIVO}')

    @transaction.atomic
    def quitar_gasto(self, pk):
        from django.utils import timezone
        self._trabar()
        g = vigentes(self.cliente).filter(pk=pk).first() if str(pk or '').isdigit() else None
        if g is None:
            raise ValidationError('Eso ya no está.')
        g.borrado_en = timezone.now()
        for archivo in m.Adjunto.objects.filter(cliente=self.cliente, origen='Gasto', clave=str(g.pk), borrado_en=None):
            archivo.borrado_en = g.borrado_en
            self.acceso.guardar(archivo)
        return self.acceso.guardar(g)
