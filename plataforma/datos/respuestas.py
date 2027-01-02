"""El motor que contesta preguntas: recibe un pedido con formato fijo y devuelve la frase con el número, el período y lo que hay que saber.

No hay ninguna IA acá. El día que la haya, va a entender la pregunta y armar el pedido; las cuentas y las frases con números son de este archivo.
A diferencia de la pantalla de Ventas, lo que no se entiende no se cambia por lo normal: sería contestar otra pregunta.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Callable
import unicodedata

from django.utils import timezone

from . import cuentas, models as m, ventas as v
from .inicio import DIAS_AVISO, cajas, dolares
from .resumen import CANALES, MESES, limites_mes, ventas_atrasadas
from .resumen_mes import CERO, bruto_caido, bruto_venta, motivo_exclusion, redondear, resumen_publicidad
from .tablas import mostrar

CUANTOS, MAXIMO, DENTRO, OPCIONES, LARGO = 10, 50, 5, 8, 200
COMPARAR = {'anterior': 'el período anterior', 'anio_anterior': 'el mismo período del año anterior'}
ORDEN = ('mayor', 'menor')
MOTIVOS = {'anuladas': 'canceladas', 'devueltas': 'devueltas', 'sin_pago': 'sin pagar'}
ONLINE, FACTURADO = 'online', 'tango'


class Frena(Exception):
    """La respuesta no es un número. `estado` dice por qué y `frase` se lo explica a la persona."""
    def __init__(self, estado, frase, opciones=()):
        super().__init__(frase)
        self.estado, self.frase, self.opciones = estado, frase, list(opciones)


# --- Cómo se escribe -------------------------------------------------------------------------------------------------------------------

plata = lambda n, moneda='ARS': mostrar(redondear(n), 'n', moneda)
numero = lambda n: mostrar(n, 'n')
fecha = lambda d: f'{d:%d/%m/%Y}'


def mes_largo(mes):
    return f'{MESES[int(mes[5:]) - 1].lower()} de {mes[:4]}'


def porcentaje(parte, total):
    return f"{(Decimal(parte) * 100 / total).quantize(Decimal('0.1'), ROUND_HALF_UP) + 0} %".replace('.', ',') if total else ''


def cuantas(n, uno, varios):
    return f'{numero(n)} {uno if n == 1 else varios}'


def juntar(cosas):
    cosas = list(cosas)
    return cosas[0] if len(cosas) == 1 else ', '.join(cosas[:-1]) + ' y ' + cosas[-1] if cosas else ''


# --- Cómo se lee el pedido -------------------------------------------------------------------------------------------------------------

def simple(texto):
    """Sin mayúsculas, acentos ni signos."""
    sin = ''.join(c for c in unicodedata.normalize('NFKD', str(texto)) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[a-z0-9]+', sin.casefold()))


def contiene(buscado, nombre):
    """Cada palabra buscada es el principio de alguna del nombre: «bici 29» encuentra «Bicicleta eléctrica rodado 29»."""
    palabras = simple(nombre).split()
    corta = lambda p: p[:-1] if len(p) > 3 and p.endswith('s') else p
    return all(any(p.startswith(corta(b)) for p in palabras) for b in simple(buscado).split())


def justos(que, texto, candidatos, nombre, codigo):
    """Los que se llaman exactamente así, o tienen ese código."""
    return [c for c in candidatos if texto == c or simple(texto) in (simple(codigo(que, c)), simple(nombre(que, c)))]


def elegir(que, texto, candidatos, nombre, codigo, donde):
    """La clave de lo que la persona nombró. Si hay más de uno, pregunta: nunca elige por su cuenta."""
    if not simple(texto):
        raise Frena('no_se_puede', f'No se entiende {que} «{texto}».')
    iguales = justos(que, texto, candidatos, nombre, codigo)
    encontrados = iguales or [c for c in candidatos if contiene(texto, f'{nombre(que, c)} {codigo(que, c)}')]
    if len(encontrados) == 1:
        return encontrados[0]
    if not encontrados:
        raise Frena('sin_dato', f'No aparece {que} «{texto}» en {donde}.')
    # El código va siempre: es lo que después permite pedir ese y no otro.
    opciones = [nombre(que, c) if simple(codigo(que, c)) in simple(nombre(que, c)) else f'{nombre(que, c)} ({codigo(que, c)})' for c in encontrados]
    de_mas = f' y {len(opciones) - OPCIONES} más' if len(opciones) > OPCIONES else ''
    raise Frena('aclarar', f"Hay más de uno que coincide con «{texto}»: {'; '.join(opciones[:OPCIONES])}{de_mas}. ¿Cuál?", opciones[:OPCIONES])


def leer_mes(texto):
    if not isinstance(texto, str) or not re.fullmatch(r'20\d\d-(0[1-9]|1[0-2])', texto):
        raise Frena('no_se_puede', 'El mes va como AAAA-MM, por ejemplo 2026-11.')
    return limites_mes(texto)[0]


def leer_dia(pedido, hoy):
    if pedido.get('dia') is None:
        return hoy
    try:
        dia = date.fromisoformat(pedido['dia']) if re.fullmatch(r'20\d\d-\d\d-\d\d', pedido['dia']) else None
    except (TypeError, ValueError):
        dia = None
    if dia is None:
        raise Frena('no_se_puede', 'El día va como AAAA-MM-DD, por ejemplo 2026-11-30.')
    if dia > hoy:
        raise Frena('sin_dato', f'El {fecha(dia)} todavía no llegó.')
    return dia


@dataclass
class Periodo:
    desde: date
    hasta: date
    entero: date            # El último día de los meses pedidos, aunque todavía no haya llegado.
    texto: str
    avisos: list


def leer_periodo(pedido, meses, primera, hoy, que):
    """Los meses pedidos, recortados a hoy. Sin mes, el último que tiene datos."""
    pedidos = [x for x in (pedido.get('desde'), pedido.get('hasta')) if x is not None] or [meses[-1]]
    desde, ultimo = leer_mes(pedidos[0]), leer_mes(pedidos[-1])
    if desde > ultimo:
        raise Frena('no_se_puede', 'El período está al revés: empieza después de que termina.')
    entero = limites_mes(f'{ultimo:%Y-%m}')[1] - timedelta(days=1)
    if desde > hoy:
        raise Frena('sin_dato', f'{mes_largo(f"{desde:%Y-%m}").capitalize()} todavía no llegó.')
    if entero < primera:
        raise Frena('sin_dato', f'No hay datos: {que} empiezan el {fecha(primera)}.')
    if f'{desde:%Y-%m}' > meses[-1]:
        raise Frena('sin_dato', f'No hay datos: {que} llegan hasta {mes_largo(meses[-1])}.')
    avisos = [f'Los datos empiezan el {fecha(primera)}: lo anterior no está.'] if desde < primera else []
    if entero > hoy:
        avisos.append(f'{mes_largo(f"{hoy:%Y-%m}").capitalize()} no terminó: va hasta el {fecha(hoy)}.')
    a, b = f'{desde:%Y-%m}', f'{ultimo:%Y-%m}'
    texto = mes_largo(a) if a == b else f'{mes_largo(a)} a {mes_largo(b)}' if a[:4] != b[:4] else f'{MESES[desde.month - 1].lower()} a {mes_largo(b)}'
    return Periodo(desde, min(entero, hoy), entero, texto, avisos)


def opcion(pedido, campo, validas, normal=None):
    valor = pedido.get(campo)
    if valor is None:
        return normal
    if not isinstance(valor, str) or valor not in validas:
        raise Frena('no_se_puede', f"«{campo}» tiene que ser {' o '.join(validas)}.")
    return valor


def leer_cuantos(pedido):
    n = pedido.get('cuantos')
    if n is None:
        return CUANTOS
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAXIMO:
        raise Frena('no_se_puede', f'«cuantos» va de 1 a {MAXIMO}.')
    return n


def sin_repetidos(avisos):
    return list(dict.fromkeys(a for a in avisos if a))


# --- Ventas ----------------------------------------------------------------------------------------------------------------------------

DE_VENTAS = {  # medida: (campo de `ventas.sumar`, cómo se escribe, cómo se lee en la frase)
    'vendido': ('plata', plata, {ONLINE: 'vendidos', FACTURADO: 'facturados sin IVA'}),
    'unidades': ('unidades', numero, {ONLINE: 'unidades vendidas', FACTURADO: 'unidades facturadas'}),
    'cantidad_ventas': ('ventas', numero, {ONLINE: 'ventas', FACTURADO: 'facturas'}),
    'precio_promedio': ('promedio', plata, {ONLINE: 'por unidad, en promedio', FACTURADO: 'por unidad, en promedio y sin IVA'}),
}
NO_TRAE = {'vendedor': 'el vendedor', 'cliente': 'el cliente', 'producto': 'el producto', 'provincia': 'la provincia', 'canal': 'el canal', 'empresa': 'la empresa'}


def origen(cliente, pedido):
    """De dónde sale lo vendido. Quien vende online y además factura por Tango tiene que elegir: sumarlas contaría dos veces."""
    pedido_de = opcion(pedido, 'de', (ONLINE, FACTURADO))
    online, facturado = v.meses_con_ventas(cliente), v.meses_con_ventas(cliente, tango=True)
    hay = [de for de, (meses, _) in ((ONLINE, online), (FACTURADO, facturado)) if meses]
    if not hay:
        raise Frena('sin_dato', 'Todavía no hay ventas cargadas.')
    if pedido_de and pedido_de not in hay:
        raise Frena('sin_dato', 'No hay ventas online cargadas.' if pedido_de == ONLINE else 'No hay ventas de Tango cargadas.')
    if len(hay) > 1 and not pedido_de:
        raise Frena('aclarar', 'Hay dos números distintos: lo vendido online y lo facturado en Tango. ¿Cuál?', hay)
    de = pedido_de or hay[0]
    return de, *(online if de == ONLINE else facturado)


def correr(dia, meses):
    """El mismo día, tantos meses antes. Un fin de mes sigue siendo fin de mes."""
    n = dia.year * 12 + dia.month - 1 - meses
    ultimo = lambda a, b: (limites_mes(f'{a}-{b:02d}')[1] - timedelta(days=1)).day
    anio, mes = n // 12, n % 12 + 1
    final = dia.day == ultimo(dia.year, dia.month)
    return date(anio, mes, ultimo(anio, mes) if final else min(dia.day, ultimo(anio, mes)))


def tramos(pedido, periodo, primera, hoy, llega):
    """(ahora, antes) para comparar los mismos días, o None y el motivo. El día de hoy no entra: todavía no terminó."""
    tope = min([periodo.hasta, hoy - timedelta(days=1), *([llega] if llega else [])])
    if tope < periodo.desde or (tope.year, tope.month) != (periodo.hasta.year, periodo.hasta.month):
        return None, 'No se puede comparar: al último mes pedido le faltan los datos.'
    largo = (periodo.hasta.year - periodo.desde.year) * 12 + periodo.hasta.month - periodo.desde.month + 1
    atras = 12 if pedido['comparar'] == 'anio_anterior' else largo
    antes = correr(periodo.desde, atras), correr(tope, atras)
    if antes[0] < primera:
        return None, f'No se puede comparar: los datos empiezan el {fecha(primera)}.'
    return ((periodo.desde, tope), antes), ''


def leer_cruces(pedido, de):
    suyos, por, y = v.ONLINE if de == ONLINE else v.TANGO, opcion(pedido, 'por', v.CRUCES), opcion(pedido, 'y', v.CRUCES)
    if y and (not por or y == por):
        raise Frena('no_se_puede', '«y» necesita un «por» distinto.')
    filtros = pedido.get('filtros') or {}
    if not isinstance(filtros, dict) or any(q not in v.CRUCES or q == 'mes' or not isinstance(t, str) or len(t) > LARGO for q, t in filtros.items()):
        raise Frena('no_se_puede', f"Se puede filtrar por {juntar([c for c in v.CRUCES if c != 'mes'])}.")
    for q in (por, y, *filtros):
        if q and q not in suyos:
            raise Frena('sin_dato', f"No se puede saber: {'las ventas online no registran' if de == ONLINE else 'lo facturado en Tango no trae'} {NO_TRAE[q]}.")
    return por, y, filtros


def de_ventas(cliente, pedido, hoy):
    campo, escribir, _ = DE_VENTAS[pedido['medida']]
    de, meses, primera = origen(cliente, pedido)
    tango = de == FACTURADO
    que = DE_VENTAS[pedido['medida']][2][de]
    por, y, filtros = leer_cruces(pedido, de)
    cuantos, orden = leer_cuantos(pedido), opcion(pedido, 'orden', ORDEN)
    comparar = opcion(pedido, 'comparar', COMPARAR)
    periodo = leer_periodo(pedido, meses, primera, hoy, 'las ventas cargadas')
    leido = v.reunir(cliente, periodo.desde, periodo.hasta, tango)
    if leido['error']:
        raise Frena('no_se_puede', leido['error'])
    codigo, nombre, _ = v.nombrar(leido['nombres'], leido['codigos'])
    avisos, solo, llega = list(periodo.avisos), '', None

    fotos, faltan = v.fotos_de_ventas(cliente) if tango else ({}, [])
    if tango:
        fijada = simple(filtros.get('empresa', ''))
        if fijada and fijada in map(simple, faltan):
            raise Frena('sin_dato', f"Las ventas de {filtros['empresa']} no están cargadas.")
        if faltan and not fijada:
            # Va en la frase y no solo en los avisos: el total de una empresa no puede pasar por el de todas.
            solo = f" (solo {juntar(sorted(fotos))}: faltan las ventas de {juntar(faltan)})"
        suyas = {e: f for e, f in fotos.items() if not fijada or simple(e) == fijada} or fotos
        llega = min(suyas.values(), default=None)
        for e, f in sorted(suyas.items()):
            if f < periodo.hasta:
                avisos.append(f'Las ventas de {e} llegan hasta el {fecha(f)}.')
    else:
        for canal, d in ventas_atrasadas(cliente, hoy, 1, periodo.desde):
            if d < periodo.hasta:
                avisos.append(f'{canal} no se actualiza desde el {fecha(d)}: puede faltar una parte.')
        if m.Venta.objects.filter(cliente=cliente, fecha__date__gte=periodo.desde, fecha__date__lte=periodo.hasta).exclude(moneda=m.Moneda.ARS).exists():
            avisos.append('Hay ventas en otra moneda que no están sumadas.')

    filas, elegidos = leido['filas'], {}
    del_periodo = {q: sorted({f[q] for f in leido['filas']}) for q in filtros}
    # «Mesa» puede no tener ventas este mes y «Mesa alta» sí: antes de buscar parecidos se mira si «Mesa» existe en toda la historia.
    if any(simple(t) and not justos(q, t, del_periodo[q], nombre, codigo) for q, t in filtros.items()):
        historia = v.reunir(cliente, primera, hoy, tango)
        codigo, nombre, _ = v.nombrar(historia['nombres'], historia['codigos'])
        for q, t in filtros.items():
            if not justos(q, t, del_periodo[q], nombre, codigo):
                del_periodo[q] = justos(q, t, sorted({f[q] for f in historia['filas']}), nombre, codigo) or del_periodo[q]
    for q, texto in filtros.items():
        elegidos[q] = elegir(q, texto, del_periodo[q], nombre, codigo, f'las ventas de {periodo.texto}')
        filas = [f for f in filas if f[q] == elegidos[q]]
    detalle = ''.join(f', {nombre(q, c)}' + (f' ({codigo(q, c)})' if q in ('producto', 'cliente') and c not in (v.VACIO, v.SIN_DETALLE) and codigo(q, c) not in nombre(q, c) else '') for q, c in elegidos.items())
    donde = periodo.texto.capitalize() + detalle + solo
    if not filas:
        return dict(frase=f'{donde}: no aparece ninguna venta.', avisos=avisos, renglones=[])
    for q in (por, y):
        if q and q != 'mes' and not {f[q] for f in filas} - {v.VACIO, v.SIN_DETALLE}:
            raise Frena('sin_dato', f'No se puede saber: {periodo.texto}{detalle}, ninguna venta trae {NO_TRAE[q]}.')

    total = v.sumar(filas)
    valor = lambda s: s[campo] if s else None
    texto_de = lambda s: 'sin dato' if valor(s) is None else escribir(valor(s))
    if valor(total) is None:
        raise Frena('sin_dato', f'No se puede saber: {periodo.texto}{detalle}, ninguna venta trae las unidades.')
    if campo in ('unidades', 'promedio') and (sin := [f for f in filas if f['unidades'] is None]):
        avisos.append(f"{plata(sum((f['plata'] for f in sin), CERO))} no dicen cuántas unidades fueron: no entran en esta cuenta.")
    if tango and leido['aparte'].get('debito') and not elegidos:
        avisos.append(f"Aparte hay notas de débito por {plata(leido['aparte']['debito'])}: no se cuentan como venta.")
    if tango and leido['aparte'].get('rechazo') and not elegidos:
        avisos.append(f"Aparte hay cheques rechazados facturados por {plata(leido['aparte']['rechazo'])}: no se cuentan como venta.")
    if tango and leido['aparte'].get('raro'):
        avisos.append(f"Hay comprobantes por {plata(leido['aparte']['raro'])} con un tipo o un signo que no se reconoce: no están sumados.")

    # Un paquete con dos productos es una venta en cada uno: las partes no suman el total y un porcentaje mentiría.
    con_parte = campo in ('plata', 'unidades') and valor(total) > 0
    ventas_de = lambda s: f", en {cuantas(s['ventas'], *(('factura', 'facturas') if tango else ('venta', 'ventas')))}" if campo == 'plata' and s['ventas'] else ''

    def junto(s):
        """El dato que acompaña al número: sin él, un promedio o una cantidad no se pueden controlar."""
        if campo == 'promedio' and s['unidades']:
            return f", {cuantas(s['unidades'], 'unidad', 'unidades')} por {plata(s['con_unidades'])}"
        if campo == 'unidades' and s['unidades'] is not None:
            return f", por {plata(s['con_unidades'])}"
        return ventas_de(s)
    frase, renglones = f'{donde}: {texto_de(total)} {que}{junto(total)}.', []
    if por:
        grupos = v.cruzar(filas, por, y or '')
        # Lo que no trae el dato no compite: va aparte, con su importe.
        sueltos = [c for c in grupos if c in (v.VACIO, v.SIN_DETALLE)]
        claves = [c for c in grupos if c not in sueltos and valor(grupos[c]['total']) is not None]
        if por == 'mes' and orden is None:
            claves.sort()
            cuantos = MAXIMO if pedido.get('cuantos') is None else cuantos
        else:
            claves.sort(key=lambda c: (valor(grupos[c]['total']) * (1 if orden == 'menor' else -1), nombre(por, c)))
        titulo = lambda q, c: mes_largo(c) if q == 'mes' else nombre(q, c)
        for n, c in enumerate(claves[:cuantos], 1):
            g = grupos[c]
            r = dict(puesto=n, nombre=titulo(por, c), codigo=codigo(por, c), valor=texto_de(g['total']), junto=junto(g['total']).removeprefix(', '), parte=porcentaje(valor(g['total']), valor(total)) if con_parte else '')
            if y:
                partes = sorted(((k, s) for k, s in g['cruce'].items() if valor(s) is not None), key=lambda x: x[0] if y == 'mes' else (-valor(x[1]), nombre(y, x[0])))
                r['detalle'] = [dict(nombre=titulo(y, k), valor=texto_de(s)) for k, s in (partes if y == 'mes' else partes[:DENTRO])]
                r['detalle_de_mas'] = 0 if y == 'mes' else max(0, len(partes) - DENTRO)
            renglones.append(r)
        numerar = por != 'mes' or orden
        lista = '; '.join((f"{r['puesto']}) " if numerar else '') + f"{r['nombre']}: {r['valor']}" + (f", {r['junto']}" if r['junto'] and (campo != 'plata' or len(claves[:cuantos]) == 1) else '') + (f" ({r['parte']})" if r['parte'] else '')
                          + (f" [{', '.join(d['nombre'] + ' ' + d['valor'] for d in r['detalle'])}{', y ' + str(r['detalle_de_mas']) + ' más' if r['detalle_de_mas'] else ''}]" if y else '') for r in renglones)
        resto = claves[cuantos:]
        if resto:
            lista += f"; y {len(resto)} más (son {len(claves)})"
            if campo in ('plata', 'unidades'):
                lista += f" por {escribir(sum(valor(grupos[c]['total']) for c in resto))}"
        nombre_total = 'Total' if campo != 'promedio' else 'Promedio general'
        frase = f'{donde}, {que}, por {v.CRUCES[por].lower()}: {lista}. {nombre_total}: {texto_de(total)}{junto(total)}.'
        for c in sueltos:
            if valor(grupos[c]['total']) is None:
                continue  # Sin unidades: ya está dicho cuánta plata es.
            avisos.append(f"{texto_de(grupos[c]['total'])} {'están cargados sin decir el producto' if c == v.SIN_DETALLE else 'no traen ' + NO_TRAE[por]}: no compiten en la lista.")
        if por == 'mes':
            vacios = [x for x in v.meses_entre(max(periodo.desde, primera), periodo.hasta)[0] if x not in grupos]
            if vacios:
                avisos.append(f"Sin ventas en {juntar(mes_largo(x) for x in vacios)}.")
    respuesta = dict(total=texto_de(total), renglones=renglones)
    if comparar:
        dos, motivo = tramos(pedido, periodo, primera, hoy, llega)
        if dos is None:
            avisos.append(motivo)
        else:
            antes = comparacion(cliente, dos, tango, elegidos, por, campo, escribir)
            avisos += antes['avisos']
            if 'frase' in antes:
                frase += ' ' + antes['frase']
                for r in renglones if por != 'mes' else ():
                    r.update(antes['por_codigo'].get(r['codigo'], dict(antes='nada', cambio='')))
                if por and por != 'mes':
                    # Sin porcentaje se dice cuánto era: pudo ser cero o negativo, por una nota de crédito.
                    cambios = [f"{r['nombre']} {r['cambio'] or 'antes ' + r['antes']}" for r in renglones]
                    frase += f" Uno por uno: {'; '.join(cambios)}."
                respuesta['antes'] = antes['antes']
    return dict(respuesta, frase=frase, avisos=avisos)


def cambio(ahora, antes):
    if not antes or antes < 0 or ahora is None:
        return ''
    dif = ((Decimal(ahora) / antes - 1) * 100).quantize(Decimal('0.1'), ROUND_HALF_UP)
    return f"{str(abs(dif)).replace('.', ',')} % {'más' if dif > 0 else 'menos'}" if dif else 'igual'


def comparacion(cliente, dos, tango, elegidos, por, campo, escribir):
    """Los mismos días de los dos tramos, con los mismos filtros."""
    sumas, lados, avisos = [], [], []
    escrito = lambda d: f'{fecha(d[0])} al {fecha(d[1])}'
    for desde, hasta in dos:
        leido = v.reunir(cliente, desde, hasta, tango)
        if leido['error']:
            raise Frena('no_se_puede', leido['error'])
        filas = [f for f in leido['filas'] if all(f[q] == c for q, c in elegidos.items())]
        codigo, _, _ = v.nombrar(leido['nombres'], leido['codigos'])
        # Un mes sin ninguna venta puede ser un mes sin cargar: contra eso no se compara, sería decir que antes hubo cero.
        suyas, meses = [f for f in leido['filas'] if all(f[q] == elegidos[q] for q in ('empresa', 'canal') if q in elegidos)], v.meses_entre(desde, hasta)[0]
        if vacios := [x for x in meses if x not in {f['mes'] for f in suyas}]:
            return dict(avisos=[f"No se puede comparar: del {escrito((desde, hasta))} no hay ninguna venta cargada en {juntar(map(mes_largo, vacios))}."])
        for e in sorted({f['empresa'] for f in suyas}) if tango else ():
            if vacios := [x for x in meses if x not in {f['mes'] for f in suyas if f['empresa'] == e}]:
                avisos.append(f"{e} no tiene ninguna venta en {juntar(map(mes_largo, vacios))}: puede faltar cargarla y cambiar la comparación.")
        lados.append(leido['filas'])
        sumas.append((v.sumar(filas)[campo], {codigo(por, c): g['total'][campo] for c, g in v.cruzar(filas, por).items()} if por else {}))
    if not tango:
        # Un canal con ventas en un solo tramo puede ser que todavía no se haya cargado en el otro.
        canales = [{f['canal'] for f in filas} for filas in lados]
        for c in sorted(canales[0] ^ canales[1]):
            avisos.append(f'{CANALES.get(c, c)} tiene ventas en un solo tramo: puede faltar cargar el otro.')
    else:
        # Lo mismo con una empresa que aparece de un solo lado.
        empresas = [{f['empresa'] for f in filas if elegidos.get('empresa') in (None, f['empresa'])} for filas in lados]
        for e in sorted(empresas[0] ^ empresas[1]):
            avisos.append(f'{e} tiene ventas en un solo tramo: puede faltar cargar el otro.')
    (ahora, uno), (antes, otro) = sumas
    if antes is None or ahora is None:
        frase = f'Del {escrito(dos[1])} no hay con qué comparar.'
    else:
        dif, cuanto = ahora - antes, cambio(ahora, antes)
        frase = f"Del {escrito(dos[1])} habían sido {escribir(antes)}: " + (f"{escribir(abs(dif))} {'más' if dif > 0 else 'menos'} ahora{f', {cuanto}' if cuanto and cuanto != 'igual' else ''}" if dif else 'igual que ahora')
        frase += f', comparando los mismos días (ahora, del {escrito(dos[0])}).'
    return dict(frase=frase, antes=None if antes is None else escribir(antes), avisos=avisos,
                por_codigo={c: dict(antes=escribir(x), cambio=cambio(uno.get(c), x)) for c, x in otro.items() if x is not None})


def solo_estos(pedido, *campos):
    """Un campo que esta medida no usa cambiaría la pregunta sin que se note: se dice."""
    de_mas = sorted(k for k, x in pedido.items() if k not in ('medida', *campos) and x not in (None, {}, ''))
    if de_mas:
        raise Frena('no_se_puede', f"Con «{MEDIDAS[pedido['medida']].nombre}» no se puede usar {juntar(f'«{c}»' for c in de_mas)}.")


def canceladas(cliente, pedido, hoy):
    solo_estos(pedido, 'desde', 'hasta')
    meses, primera = v.meses_con_ventas(cliente)
    if not meses:
        raise Frena('sin_dato', 'No hay ventas online cargadas.')
    periodo = leer_periodo(pedido, meses, primera, hoy, 'las ventas cargadas')
    grupos, caidos = defaultdict(lambda: [0, CERO]), CERO
    for venta in m.Venta.objects.filter(cliente=cliente, moneda=m.Moneda.ARS, fecha__date__gte=periodo.desde, fecha__date__lte=periodo.hasta).prefetch_related('items'):
        motivo = motivo_exclusion(venta)
        if motivo:
            g = grupos[venta.canal, motivo]
            g[0] += 1
            g[1] += bruto_venta(venta)
        else:
            caidos += sum(bruto_caido(venta).values(), CERO)
    avisos = [*periodo.avisos, 'No están dentro de lo vendido.']
    if m.Venta.objects.filter(cliente=cliente, fecha__date__gte=periodo.desde, fecha__date__lte=periodo.hasta).exclude(moneda=m.Moneda.ARS).exists():
        avisos.append('Hay ventas en otra moneda: acá van solo las que son en pesos.')
    if caidos:
        avisos.append(f'Además se cayeron productos por {plata(caidos)} de paquetes que siguen en pie.')
    if not grupos:
        return dict(frase=f'{periodo.texto.capitalize()}: no aparece ninguna venta en pesos cancelada ni devuelta.', avisos=avisos, renglones=[])
    renglones = [dict(nombre=f'{CANALES[c]}, {MOTIVOS[x]}', cantidad=n, valor=plata(s)) for (c, x), (n, s) in sorted(grupos.items(), key=lambda g: (-g[1][1], g[0]))]
    por_canal = [(CANALES[c], sum(n for (k, _), (n, _) in grupos.items() if k == c), sum(s for (k, _), (_, s) in grupos.items() if k == c)) for c in CANALES if any(k == c for k, _ in grupos)]
    detalle = '; '.join(f"{c}: {n} por {plata(s)}" for c, n, s in por_canal)
    return dict(frase=f"{periodo.texto.capitalize()}, ventas canceladas, devueltas o sin pagar: {detalle}.", renglones=renglones, avisos=avisos,
                total=plata(sum(s for _, s in grupos.values())))


def notas(cliente, pedido, hoy):
    """Notas de crédito (ya restadas de lo facturado) o de débito (aparte)."""
    solo_estos(pedido, 'desde', 'hasta')
    meses, primera = v.meses_con_ventas(cliente, tango=True)
    if not meses:
        raise Frena('sin_dato', 'No hay ventas de Tango cargadas.')
    periodo = leer_periodo(pedido, meses, primera, hoy, 'las ventas cargadas')
    leido = v.reunir(cliente, periodo.desde, periodo.hasta, True)
    if leido['error']:
        raise Frena('no_se_puede', leido['error'])
    fotos, faltan = v.fotos_de_ventas(cliente)
    solo = f" (solo {juntar(sorted(fotos))}: faltan las ventas de {juntar(faltan)})" if faltan else ''
    avisos = periodo.avisos + [f'Las ventas de {e} llegan hasta el {fecha(f)}.' for e, f in sorted(fotos.items()) if f < periodo.hasta]
    if pedido['medida'] == 'notas_debito':
        return dict(frase=f"{periodo.texto.capitalize()}{solo}: {plata(leido['aparte'].get('debito', CERO))} en notas de débito.", renglones=[],
                    avisos=[*avisos, 'No cuentan como venta: suelen ser cheques rechazados o recargos.'])
    suma = -sum((f['plata'] for f in leido['filas'] if f['venta'] is None), CERO)
    comprobantes = defaultdict(lambda: CERO)
    for d in m.Carga.objects.filter(cliente=cliente, solapa=v.LISTA, fecha__gte=periodo.desde, fecha__lte=periodo.hasta).values_list('datos', flat=True):
        if d['tipo'].upper().startswith('NC') and not v.es_rechazo(d):
            comprobantes[d['empresa'], d['tipo'].upper(), d['comprobante']] += Decimal(d['total']) - Decimal(d['bonificado'])
    # Una nota de crédito en positivo está mal cargada: «Ventas» no la resta, así que acá tampoco se cuenta.
    buenas, malas = [x for x in comprobantes.values() if x <= 0], [x for x in comprobantes.values() if x > 0]
    if malas:
        avisos.append(f"{cuantas(len(malas), 'nota de crédito está cargada', 'notas de crédito están cargadas')} con el signo al revés, por {plata(sum(malas))}: no se cuenta acá ni está descontada de lo facturado.")
        if not buenas:
            raise Frena('sin_dato', f"{periodo.texto.capitalize()}{solo}: no hay ninguna nota de crédito bien cargada. {avisos[-1]}")
    return dict(frase=f"{periodo.texto.capitalize()}{solo}: {plata(suma)} en {cuantas(len(buenas), 'nota de crédito', 'notas de crédito')}.", renglones=[], avisos=[*avisos, 'Ya están descontadas de lo facturado.'])


# --- Lo demás --------------------------------------------------------------------------------------------------------------------------

def publicidad(cliente, pedido, hoy):
    """La misma elección que «El mes»: la bajada diaria si cubre todo el mes y, si no, lo cargado a mano."""
    solo_estos(pedido, 'desde', 'hasta')
    fechas = [f for f in (m.PublicidadDiaria.objects.filter(cliente=cliente, fecha__year__gte=2000, fecha__lte=hoy).order_by('fecha').values_list('fecha', flat=True).first(),
                          m.PublicidadMensual.objects.filter(cliente=cliente, periodo__year__gte=2000, periodo__lte=hoy).order_by('periodo').values_list('periodo', flat=True).first()) if f]
    if not fechas:
        raise Frena('sin_dato', 'No hay publicidad cargada.')
    periodo = leer_periodo(pedido, v.meses_entre(min(fechas), hoy)[0], min(fechas), hoy, 'los gastos de publicidad')
    por_plataforma, avisos, faltan = defaultdict(lambda: CERO), list(periodo.avisos), []

    def anotar(nombre, valor, criterio, **d):
        if nombre == 'publicidad_ml_elegida' and valor is not None:
            por_plataforma[d['moneda'], 'Mercado Libre'] += valor
        elif nombre == 'publicidad_ml_elegida' and d['moneda'] == 'ARS':
            faltan.append(mes)
        elif nombre == 'publicidad_planilla_plataforma' and d['plataforma'] != 'mercado libre':
            por_plataforma['ARS', d['plataforma'].capitalize()] += valor
    for mes in v.meses_entre(periodo.desde, periodo.hasta)[0]:
        resumen_publicidad(anotar, cliente, *limites_mes(mes))
    if faltan:
        avisos.append(f'La de Mercado Libre no está completa en {juntar(map(mes_largo, faltan))}: ese mes no está sumado.')
    if not por_plataforma:
        raise Frena('sin_dato', f'No hay publicidad completa cargada en {periodo.texto}.')
    if {p for _, p in por_plataforma} == {'Mercado Libre'}:
        avisos.append('Es solo la de Mercado Libre: la de otros medios se carga a mano y no hay ninguna.')
    renglones = [dict(nombre=p, valor=plata(x, moneda)) for (moneda, p), x in sorted(por_plataforma.items(), key=lambda r: -r[1])]
    totales = defaultdict(lambda: CERO)
    for (moneda, _), x in por_plataforma.items():
        totales[moneda] += x
    total = juntar(plata(x, moneda) for moneda, x in sorted(totales.items()))
    partes = f" ({'; '.join(r['nombre'] + ' ' + r['valor'] for r in renglones)})" if len(renglones) > 1 else f" en {renglones[0]['nombre']}"
    return dict(frase=f'{periodo.texto.capitalize()}: {total} de publicidad{partes}.', renglones=renglones, avisos=avisos, total=total)


def saldo(cliente, pedido, hoy):
    solo_estos(pedido, 'dia')
    dia = leer_dia(pedido, hoy)
    grupos = [g for g in cajas(cliente, dia) if g['cuentas']]
    if not grupos:
        raise Frena('sin_dato', f'No hay saldos cargados al {fecha(dia)}.')
    frases, renglones, avisos = [], [], []
    for g in grupos:
        # Las cajas en efectivo vienen juntas, con la fecha de la más atrasada.
        # Cada una con su fecha: dos cuentas del mismo banco se llaman igual.
        hasta = lambda c: c.get('hasta') or c['fecha']
        suyos = [dict(nombre=c['nombre'], valor=c['valor'], al=fecha(hasta(c))) for c in g['cuentas']]
        renglones += suyos
        cuando = lambda c: '' if c['al'] == fecha(dia) else f", último dato del {c['al']}"
        frases.append('; '.join(f"{c['nombre']} {c['valor']}{cuando(c)}" for c in suyos) + (f". Total: {plata(g['total'], g['moneda'])}" if len(suyos) > 1 else ''))
        viejas = [f"{c['nombre']} (del {fecha(hasta(c))})" for c in g['cuentas'] if (dia - hasta(c)).days > DIAS_AVISO]
        if viejas:
            avisos.append(f"Hace varios días que no hay saldo nuevo de {juntar(viejas)}: el total puede haber cambiado.")
        if g['faltan']:
            avisos.append(f"Sin ningún saldo cargado: {juntar(g['faltan'])}.")
        if any('Mercado Pago' in c['nombre'] for c in g['cuentas']):
            avisos.append('No incluye lo que Mercado Pago todavía no liberó.')
    if cuentas.tiene_tango(cliente):
        avisos.append('No incluye los cheques en cartera.')
    return dict(frase=f"Al {fecha(dia)}: {'. '.join(frases)}.", renglones=renglones, avisos=avisos)


def dolar(cliente, pedido, hoy):
    solo_estos(pedido, 'dia')
    dia = leer_dia(pedido, hoy)
    encontrados = dolares(cliente, dia)
    if not encontrados:
        raise Frena('sin_dato', f'No hay cotizaciones cargadas al {fecha(dia)}.')
    precio = lambda n: mostrar(n, 'n', 'ARS')
    renglones = [dict(nombre=d['nombre'], compra=precio(d['fila'].compra) if d['fila'].compra else '', venta=precio(d['fila'].venta), al=fecha(d['fila'].fecha)) for d in encontrados]
    partes = [f"{r['nombre']}: venta {r['venta']}" + (f", compra {r['compra']}" if r['compra'] else '') + (f" (del {r['al']})" if r['al'] != fecha(dia) else '') for r in renglones]
    return dict(frase=f"Al {fecha(dia)}. {'; '.join(partes)}.", renglones=renglones, avisos=[f"{d['nombre']}: {d['cambio']}." for d in encontrados if 'vino mal' in d['cambio']])


DE_CUENTAS = {'por_cobrar': (cuentas.COBRAR, 'por cobrar', 'comprobantes'), 'por_pagar': (cuentas.PAGAR, 'por pagar', 'comprobantes'),
              'cheques_cartera': (cuentas.TERCEROS, 'en cheques de terceros en cartera', 'cheques'), 'cheques_emitidos': (cuentas.PROPIOS, 'en cheques propios sin debitar', 'cheques')}


def de_cuentas(cliente, pedido, hoy):
    """Lo mismo que muestra «Cuentas»: suma lo que esa pantalla suma y dice cuánto dejó para revisar."""
    solo_estos(pedido, 'por', 'filtros', 'cuantos')
    solapa, que, cosas = DE_CUENTAS[pedido['medida']]
    fotos = {e: d for (s, e), d in cuentas.fotos(cliente).items() if s == solapa}
    if not fotos:
        raise Frena('sin_dato', f'No están cargados los {cuentas.NOMBRES[solapa]}.')
    por = opcion(pedido, 'por', ('empresa', 'nombre'))
    filtros = pedido.get('filtros') or {}
    if not isinstance(filtros, dict) or set(filtros) - {'empresa', 'nombre'} or any(not isinstance(t, str) or len(t) > LARGO for t in filtros.values()):
        raise Frena('no_se_puede', 'Se puede filtrar por empresa o por nombre.')
    empresas = sorted({e for _, e in cuentas.fotos(cliente)})
    empresa = ''
    if 'empresa' in filtros:
        empresa = elegir('la empresa', filtros['empresa'], empresas, lambda _, c: c, lambda _, c: c, 'las listas de Tango')
        if empresa not in fotos:
            raise Frena('sin_dato', f'No están cargados los {cuentas.NOMBRES[solapa]} de {empresa}.')
    todas = [f for f in cuentas.pendientes(cliente, hoy, empresa) if f['solapa'] == solapa]
    detalle = f', {empresa}' if empresa else ''
    if 'nombre' in filtros:
        nombres = {cuentas.normalizar(f['quien']): f['quien'] for f in todas}
        # Si ese nombre justo está en otra lista y no en esta, no debe nada acá: contestar con uno parecido sería contestar otra cosa.
        parecidos = {} if simple(filtros['nombre']) in map(simple, nombres.values()) else {simple(f['quien']) for f in cuentas.pendientes(cliente, hoy, '')} | {simple(n) for n in v.fichas(cliente)[1]['cliente'].values()}
        if simple(filtros['nombre']) and simple(filtros['nombre']) in parecidos:
            raise Frena('sin_dato', f"No aparece «{filtros['nombre']}» en {cuentas.NOMBRES[solapa]}{detalle}.")
        elegido = elegir('el nombre', filtros['nombre'], sorted(nombres), lambda _, c: nombres[c], lambda _, c: nombres[c], cuentas.NOMBRES[solapa])
        todas, detalle = [f for f in todas if cuentas.normalizar(f['quien']) == elegido], f'{detalle}, {nombres[elegido]}'
    filas = [f for f in todas if not f['motivo']]
    suma, vencido, revisar = cuentas.sumar(filas), cuentas.sumar(f for f in filas if f['dias'] < 0), [f for f in todas if f['motivo']]
    suyas = {e: d for e, d in fotos.items() if not empresa or e == empresa}
    dias, avisos = sorted(set(suyas.values())), []
    al = fecha(dias[0]) if len(dias) == 1 else f'{fecha(dias[0])} la lista más vieja y al {fecha(dias[-1])} la más nueva'
    if len(dias) > 1:
        avisos.append('Las listas no son del mismo día: ' + juntar(f'{e}, {fecha(d)}' for e, d in sorted(suyas.items())) + '.')
    if viejas := [d for d in dias if (hoy - d).days > cuentas.DIAS_FOTO]:
        avisos.append(f'La lista es del {fecha(viejas[0])}: puede haber cambiado.')
    faltan = [e for e in empresas if e not in fotos] if not empresa else []
    solo = f" (solo {juntar(sorted(fotos))}: falta la lista de {juntar(faltan)})" if faltan else ''
    aparte = ''
    if revisar:
        # Va en la frase, por empresa: si todo lo de una quedó para revisar, no aparecería en ningún lado.
        de_cada = defaultdict(list)
        for f in revisar:
            de_cada[f['empresa']].append(f)
        aparte = ' Aparte, para revisar y sin sumar: ' + '; '.join((f'{e}, ' if len(empresas) > 1 else '') + f'{len(g)} por {plata(cuentas.sumar(g))}' for e, g in sorted(de_cada.items())) + '.'
        porque = {'pasado': 'con la fecha pasada', 'sin_debitar': 'con la fecha pasada', 'muy_viejo': 'con la fecha pasada', 'vieja': 'muy viejos', 'a_favor': 'a favor', 'fuera': 'fuera de la lista de la administración',
                  'no_real': 'corregidos por la administración', 'otro_estado': 'en otro estado'}
        avisos.append(f"Lo que está para revisar: {juntar(sorted({porque[f['motivo']] for f in revisar}))}. El detalle está en «Cuentas».")
    if solapa == cuentas.TERCEROS:
        avisos.append('Los cheques no son plata en el banco: no se suman a la caja.')
    frase = f"Al {al}{detalle}{solo}: {plata(suma)} {que}, en {cuantas(len(filas), cosas[:-1], cosas)}" + (f'. De eso, {plata(vencido)} ya vencido' if vencido else '') + '.'
    renglones = []
    if por:
        grupos = defaultdict(list)
        for f in filas:
            grupos[f['empresa'] if por == 'empresa' else cuentas.normalizar(f['quien'])].append(f)
        cuantos = leer_cuantos(pedido)
        orden = sorted(grupos.values(), key=lambda g: (-cuentas.sumar(g), g[0]['quien']))
        renglones = [dict(puesto=n, nombre=g[0]['empresa' if por == 'empresa' else 'quien'], cantidad=len(g), valor=plata(cuentas.sumar(g)), parte=porcentaje(cuentas.sumar(g), suma)) for n, g in enumerate(orden[:cuantos], 1)]
        frase += ' ' + '; '.join(f"{r['puesto']}) {r['nombre']}: {r['valor']}, en {r['cantidad']} ({r['parte']})" for r in renglones)
        resto = [f for g in orden[cuantos:] for f in g]
        frase += (f'; y {len(orden) - cuantos} más por {plata(cuentas.sumar(resto))}' if resto else '') + ('.' if renglones else '')
    return dict(frase=frase + aparte, renglones=renglones, avisos=avisos, total=plata(suma))


# --- El catálogo -----------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Medida:
    nombre: str             # Para la persona: «Tu usuario no puede ver …».
    explica: str            # Para la IA: cuándo usarla.
    pantalla: str           # Hay que poder abrir esta pantalla para pedirla.
    calcular: Callable
    hay: Callable           # Si este cliente tiene de dónde sacarla.


online = lambda c: bool(v.meses_con_ventas(c)[0])
con_ventas = lambda c: online(c) or v.tiene_tango_ventas(c)
con_lista = lambda solapa: lambda c: any(s == solapa for s, _ in cuentas.fotos(c))
MEDIDAS = {
    'vendido': Medida('las ventas', 'Plata vendida (online) o facturada sin IVA (Tango), sin canceladas ni devueltas.', 'ventas', de_ventas, con_ventas),
    'unidades': Medida('las ventas', 'Cuántas unidades se vendieron.', 'ventas', de_ventas, con_ventas),
    'cantidad_ventas': Medida('las ventas', 'Cuántas ventas o facturas hubo.', 'ventas', de_ventas, con_ventas),
    'precio_promedio': Medida('las ventas', 'Precio promedio por unidad: vendido dividido unidades.', 'ventas', de_ventas, con_ventas),
    'canceladas': Medida('las ventas', 'Ventas online canceladas, devueltas o sin pagar. Usa solo el período.', 'ventas', canceladas, online),
    'notas_credito': Medida('las ventas', 'Notas de crédito de Tango. Usa solo el período.', 'ventas', notas, v.tiene_tango_ventas),
    'notas_debito': Medida('las ventas', 'Notas de débito de Tango; no son ventas. Usa solo el período.', 'ventas', notas, v.tiene_tango_ventas),
    'publicidad': Medida('la publicidad', 'Gasto en publicidad. Usa solo el período.', 'mes', publicidad,
                         lambda c: m.PublicidadDiaria.objects.filter(cliente=c).exists() or m.PublicidadMensual.objects.filter(cliente=c).exists()),
    'saldo': Medida('los saldos', 'Plata en bancos, Mercado Pago y cajas en un día. Usa solo «dia».', 'caja', saldo, lambda c: any(g['cuentas'] for g in cajas(c, timezone.localdate()))),
    'dolar': Medida('el dólar', 'Cotización oficial, MEP y blue de un día. Usa solo «dia».', 'inicio', dolar, lambda c: m.Cotizacion.objects.filter(cliente=c).exists()),
    'por_cobrar': Medida('las cuentas', 'Lo que falta cobrar de clientes, hoy. Acepta «por» y «filtros» con empresa o nombre.', 'cuentas', de_cuentas, con_lista(cuentas.COBRAR)),
    'por_pagar': Medida('las cuentas', 'Lo que falta pagar a proveedores, hoy. Acepta «por» y «filtros» con empresa o nombre.', 'cuentas', de_cuentas, con_lista(cuentas.PAGAR)),
    'cheques_cartera': Medida('las cuentas', 'Cheques de terceros en cartera, hoy. No son caja. Acepta «por» y «filtros» con empresa o nombre.', 'cuentas', de_cuentas, con_lista(cuentas.TERCEROS)),
    'cheques_emitidos': Medida('las cuentas', 'Cheques propios que todavía no se debitaron, hoy. Acepta «por» y «filtros» con empresa o nombre.', 'cuentas', de_cuentas, con_lista(cuentas.PROPIOS)),
}
CAMPOS = ('medida', 'desde', 'hasta', 'dia', 'de', 'por', 'y', 'filtros', 'comparar', 'orden', 'cuantos')


def suyo(acceso, codigo):
    """El cliente y las pantallas de esta persona. Ni siquiera dice si el otro cliente existe."""
    for cliente, pantallas in acceso.pantallas():
        if cliente.codigo == codigo:
            return cliente, pantallas
    acceso._registrar('consulta_rechazada', m.Cliente, independiente=True, detalle={'pantalla': 'respuestas'})
    raise Frena('sin_permiso', 'No tenés acceso a esos datos.')


def contestar(cliente, pantallas, pedido):
    if not isinstance(pedido, dict) or set(pedido) - set(CAMPOS) or not isinstance(pedido.get('medida'), str):
        raise Frena('no_se_puede', 'No se entiende el pedido.')
    medida = MEDIDAS.get(pedido['medida'])
    if medida is None:
        raise Frena('no_se_puede', 'Eso no se puede contestar todavía. Solo se consultan datos: no se carga, no se borra y no se paga nada.')
    if medida.pantalla not in pantallas:
        raise Frena('sin_permiso', f'Tu usuario no puede ver {medida.nombre}.')
    if medida.calcular is de_ventas:
        solo_estos(pedido, *(c for c in CAMPOS if c != 'dia'))
    return medida.calcular(cliente, pedido, timezone.localdate())


def responder(acceso, codigo, pedido):
    """Siempre devuelve lo mismo: estado, frase, renglones, avisos y el pedido. Queda anotado, haya salido bien o no."""
    cliente = None
    try:
        cliente, pantallas = suyo(acceso, codigo)
        r = dict(estado='ok', opciones=[], total=None) | contestar(cliente, pantallas, pedido)
        r['avisos'] = sin_repetidos(r['avisos'])
    except Frena as f:
        r = dict(estado=f.estado, frase=f.frase, opciones=f.opciones, total=None, renglones=[], avisos=[])
    if cliente is not None:
        # Las que no se pudieron contestar dicen qué conviene sumar después.
        acceso._registrar('respuesta', m.Cliente, cliente_id=cliente.pk, filas=len(r['renglones']), detalle={'pedido': recortar(pedido), 'estado': r['estado']})
    return dict(r, pedido=pedido)


def recortar(pedido):
    """Lo que llega de afuera se anota con un límite."""
    texto = repr(pedido)
    return pedido if isinstance(pedido, dict) and len(texto) <= 2000 else texto[:2000]


def herramienta(acceso, codigo):
    """Cómo se arma un pedido, para la IA: solo lo que esta persona puede ver y este cliente tiene."""
    cliente, pantallas = suyo(acceso, codigo)
    medidas = {k: x for k, x in MEDIDAS.items() if x.pantalla in pantallas and x.hay(cliente)}
    ventas = any(x.calcular is de_ventas for x in medidas.values())
    desde_hasta, cruces, origenes = [], set(), []
    if ventas:
        for de, tango, suyos in ((ONLINE, False, v.ONLINE), (FACTURADO, True, v.TANGO)):
            meses, _ = v.meses_con_ventas(cliente, tango)
            if meses:
                desde_hasta.append(f'{de}: {meses[0]} a {meses[-1]}')
                cruces |= set(suyos)
                origenes.append(de)
    if any(x.calcular is de_cuentas for x in medidas.values()):
        cruces |= {'empresa', 'nombre'}
    texto = lambda ayuda: {'type': 'string', 'description': ayuda}
    campos = {'medida': {'type': 'string', 'enum': list(medidas), 'description': ' '.join(f'{k}: {x.explica}' for k, x in medidas.items())},
              'desde': texto('Primer mes, AAAA-MM. Sin período, vale el último mes con datos.'), 'hasta': texto('Último mes, AAAA-MM. Para un solo mes, igual a «desde».'),
              'dia': texto('AAAA-MM-DD, solo para saldo y dolar. Sin día, hoy.')}
    if len(origenes) > 1:
        campos['de'] = {'type': 'string', 'enum': origenes, 'description': 'online: lo vendido por internet y mostrador. tango: lo facturado. Son números distintos y no se suman.'}
    if cruces:
        orden = [c for c in (*v.CRUCES, 'nombre') if c in cruces]
        campos |= {'por': {'type': 'string', 'enum': orden, 'description': 'Por qué se reparte: «cuánto vendió cada vendedor» es vendedor; «mes a mes» o «el mejor mes» es mes. «nombre» es solo para cuentas y cheques.'},
                   'filtros': {'type': 'object', 'additionalProperties': False, 'properties': {c: texto(f'{c}, como lo dijo la persona') for c in orden if c != 'mes'}, 'description': 'Para mirar uno solo.'},
                   'cuantos': {'type': 'integer', 'description': f'Cuántos renglones, de 1 a {MAXIMO}. Sin decirlo, {CUANTOS}.'}}
    if ventas:
        campos |= {'y': {'type': 'string', 'enum': [c for c in v.CRUCES if c in cruces], 'description': 'Un segundo reparto adentro de «por»: «qué productos vendió cada vendedor» es por vendedor, y producto.'},
                   'comparar': {'type': 'string', 'enum': list(COMPARAR), 'description': 'Contra el período anterior o contra el mismo del año anterior.'},
                   'orden': {'type': 'string', 'enum': list(ORDEN), 'description': 'mayor: de más a menos. menor: de menos a más. Para «el mejor mes» usar mayor.'}}
    return dict(name='consultar', input_schema={'type': 'object', 'additionalProperties': False, 'required': ['medida'], 'properties': campos},
                description=f'Consulta los datos de {cliente.nombre}. Hoy es {timezone.localdate():%Y-%m-%d}. ' + (f"Ventas cargadas, {'; '.join(desde_hasta)}. " if desde_hasta else '')
                + 'Solo lee: no carga, no borra y no paga. Devuelve la frase ya escrita con el número: no hay que recalcular nada.')
