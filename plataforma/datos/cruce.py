"""«Cruce»: lo que pasó por los bancos contra lo que está cargado en Tango.

Las reglas para emparejar no están acá: son las de `lector/cruce.py`, el mismo archivo que arma el cruce de los miércoles. Acá se le pasan los datos
de la base y se ordena lo que devuelve. Trabaja en centavos enteros.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
import importlib.util
import re

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from . import memoria, models as m
from .bajadas import candado_de
from .bancos import datos, nombre_banco
from .conectores import RAIZ
from .resumen import nombre_mes
from .tablas import importe, mostrar

BANCO, TESORERIA, CHEQUES = 'Banco_movimientos', 'Tango_tesoreria', 'Tango_cheques_propios'
ESPERA = 7            # La administración carga con días de atraso: lo más nuevo todavía no es un olvido.
LEJOS = 80            # Días alrededor del mes que se miran del banco: algo de Tango puede tener su par en otro mes.
A_LA_VISTA = 15
HUECO = 92            # Una fecha tan lejos de las demás está mal escrita: no dice desde cuándo trae datos Tango.
IMPORTE = re.compile(r'-?\$ ?-?\d[\d.]*(?:,\d+)?')
MONEDA = 'ARS'


@lru_cache
def reglas():
    """El archivo del cruce actual. Se abre por su ruta: la raíz del repo tiene otra carpeta «datos» y no puede quedar entre las del programa."""
    ficha = importlib.util.spec_from_file_location('finauto_cruce', RAIZ / 'lector' / 'cruce.py')
    modulo = importlib.util.module_from_spec(ficha)
    ficha.loader.exec_module(modulo)
    return modulo


def configuracion(cliente):
    """Qué cuenta de Tango es cada cuenta del banco, según el perfil del cliente. Vacío si no tiene."""
    try:
        return reglas().cargar_config(cliente.codigo)
    except (OSError, SystemExit):  # Sin perfil, o sin la parte del cruce.
        return None


def tiene_cruce(cliente):
    hay = lambda solapa: m.Carga.objects.filter(cliente=cliente, solapa=solapa).exists()
    return bool(cliente) and hay(TESORERIA) and hay(BANCO) and configuracion(cliente) is not None


def centavos(texto):
    """El mismo redondeo que el lector de siempre: si no, un importe con medio centavo daría distinto en cada lado."""
    return int(round(float(texto or 0) * 100))


def pesos(cantidad):
    return Decimal(cantidad) / 100


def codigo(texto):
    return int(texto) if (texto or '').isdigit() else None


def del_banco(cliente, cfg):
    """Los movimientos de cada cuenta con su cuenta de Tango, y los de cuentas que el perfil no nombra."""
    r, cuentas, filas, sin_par = reglas(), {}, [], defaultdict(list)
    for nombre, cod in cfg['cuentas'].items():
        cuentas[r._norm(nombre)] = nombre, cod
    for d in datos(cliente, BANCO):
        cantidad = centavos(d['importe'])
        if not cantidad or d.get('empresa') and cfg.get('empresa') and d['empresa'] != cfg['empresa']:
            continue
        dia = date.fromisoformat(d['fecha'])
        cuenta, cod = cuentas.get(r._norm(d['cuenta']), (None, None))
        if cuenta is None:
            sin_par[d['cuenta']].append(dia)
            continue
        concepto, notas = d.get('concepto') or '', d.get('notas') or ''
        filas.append(dict(lado='Banco', id=len(filas), fecha=dia, cuenta=cuenta, cod=cod, c=cantidad, categoria=d.get('categoria') or '', texto=concepto, obs=notas,
                          ref=d.get('referencia'), cuit=r.cuit_del_banco(concepto, notas, propio=cfg['cuit_propio'])))
    return filas, sin_par


def de_tango(cliente, cfg):
    r, filas = reglas(), []
    consulta = m.Carga.objects.filter(cliente=cliente, solapa=TESORERIA)
    if cfg.get('empresa'):
        consulta = consulta.filter(datos__empresa=cfg['empresa'])
    for n, d in enumerate(consulta.order_by('pk').values_list('datos', flat=True)):
        filas.append(dict(lado='Tango', fila=n, fecha=date.fromisoformat(d['fecha']), fecha_origen='movimiento', cod=codigo(d.get('codigo_cuenta')), tipo=d['tipo'],
                          comprobante=' '.join((d.get('comprobante') or '').split()), interno=d['numero_interno'], desc_cuenta=d.get('cuenta') or '', nombre_cuenta=d.get('cuenta_banco') or '',
                          banco=d.get('banco') or '', c=centavos(d.get('debe')) - centavos(d.get('haber')), total=centavos(d.get('total')),
                          cuit=r._cuit_de_tango(d.get('cuit_cliente')) or r._cuit_de_tango(d.get('cuit_proveedor')), contraparte=d.get('cliente') or d.get('proveedor') or '',
                          texto=d.get('leyenda') or ''))
    return filas


def cheques_propios(cliente, cfg, tango):
    """Los cheques que falta debitar, como si fueran renglones de Tango con la fecha del cheque."""
    r, por_nombre, filas, sin_cuenta = reglas(), {}, [], set()
    for t in tango:
        if t['nombre_cuenta'] and t['cod'] is not None:
            por_nombre.setdefault(r._norm(t['nombre_cuenta']), t['cod'])
    for d in datos(cliente, CHEQUES):
        cantidad, cuenta = centavos(d['importe']), d.get('cuenta_emision') or ''
        if not cantidad or cfg.get('empresa') and d['empresa'] != cfg['empresa']:
            continue
        cod = por_nombre.get(r._norm(cuenta))
        if cod is None:
            sin_cuenta.add(cuenta)
            continue
        emision = date.fromisoformat(d['emision']) if d.get('emision') else None
        filas.append(dict(lado='Tango', fila=None, fecha=date.fromisoformat(d['fecha']), emision=emision, cod=cod, tipo='CHP', comprobante=f"cheque {d.get('numero')}", interno=None,
                          desc_cuenta=cuenta, nombre_cuenta=cuenta, banco=d.get('banco') or '', c=-abs(cantidad), total=0, cuit='', contraparte=d.get('proveedor') or '',
                          texto='cheque propio' + (f' emitido el {emision:%d/%m/%Y}' if emision else ''), es_cheque=True))
    return filas, sorted(sin_cuenta)


def limites(mes):
    siguiente = (mes + timedelta(days=32)).replace(day=1)
    return mes, siguiente - timedelta(days=1)


def foto_tango(cliente, cfg):
    """De qué día es la última bajada de Tesorería."""
    if not cfg.get('empresa'):
        return None
    parametros = m.Corrida.objects.filter(cliente=cliente, estado='ok', fuente=f"{TESORERIA} {cfg['empresa']}").order_by('-pk').values_list('parametros', flat=True).first()
    return date.fromisoformat(parametros['foto']) if parametros else None


def leer(cliente, cfg):
    banco, sin_par = del_banco(cliente, cfg)
    tango = de_tango(cliente, cfg)
    # Hasta qué día se conoce cada cuenta. Una cuenta quieta no tiene movimientos nuevos, pero su saldo igual se lee.
    r, hasta = reglas(), {}
    nombres = {r._norm(nombre): nombre for nombre in cfg['cuentas']}
    for d in datos(cliente, 'Banco_saldos'):
        if d.get('empresa') and cfg.get('empresa') and d['empresa'] != cfg['empresa']:
            continue
        cuenta, dia = nombres.get(r._norm(f"{d['banco']} {d['cuenta']}")), date.fromisoformat(d['fecha'])
        if cuenta:
            hasta[cuenta] = max(hasta.get(cuenta, dia), dia)
    for b in banco:
        hasta[b['cuenta']] = max(hasta.get(b['cuenta'], b['fecha']), b['fecha'])
    return dict(banco=banco, sin_par=sin_par, tango=tango, cheques=cheques_propios(cliente, cfg, tango), hasta=hasta, foto=foto_tango(cliente, cfg))


def cruzar(fuentes, cfg, mes, hoy):
    """El informe de un mes, tal como lo arma el cruce actual. Cada mes trabaja con sus copias: las reglas anotan cosas en los renglones."""
    desde, hasta = limites(mes)
    # Hasta dónde se conoce cada código de Tango. `hasta` ya mira el último movimiento y el último saldo leído de cada cuenta.
    # Con varias cuentas en un código manda la que llega menos lejos: de ahí en adelante puede faltar su extracto.
    ultima = {}
    for nombre, cod in cfg['cuentas'].items():
        if nombre in fuentes['hasta']:
            ultima[cod] = min(ultima.get(cod, fuentes['hasta'][nombre]), fuentes['hasta'][nombre])
    cerca = [dict(b) for b in fuentes['banco'] if desde - timedelta(days=LEJOS) <= b['fecha'] <= hasta + timedelta(days=LEJOS)]
    cheques, sin_cuenta = fuentes['cheques']
    return reglas().armar_informe(cerca, [dict(t) for t in fuentes['tango']], cfg, desde, hasta, ultima, hoy, {}, [dict(c) for c in cheques], sin_cuenta)


def renglon_banco(b):
    return dict(fecha=b['fecha'], que=b['texto'] or b['categoria'] or 'Sin detalle', donde=' · '.join(p for p in (corta(b['cuenta']), b.get('contraparte')) if p),
                nota=(b.get('pista') or b.get('motivo') or '').strip(), c=b['c'])


def renglon_tango(t):
    return dict(fecha=t['fecha'], que=' · '.join(p for p in (f"{t['tipo']} {t['comprobante']}".strip(), t['contraparte']) if p),
                donde=' · '.join(p for p in (t['desc_cuenta'], t['texto']) if p), nota=(t.get('motivo') or '').strip(), c=t['c'])


def corta(cuenta):
    """«GALICIA 0001-2»: el banco como se escribe y el número como vino."""
    banco, _, numero = cuenta.partition(' ')
    return f'{nombre_banco(banco)} {numero}'.strip()


def suma(filas):
    """Sin signo: una entrada y una salida sin cargar no se compensan."""
    return sum(abs(f['c']) for f in filas)


def parece_gasto(t):
    """Intereses, comisiones e impuestos del banco cargados en Tango. Es la regla de `armar_informe`, que solo da el total del mes entero y acá hay que cortarlo."""
    norm = reglas()._norm
    leyenda = norm(t['texto'])
    return t['tipo'] in ('FPR', 'OPF') and t['c'] < 0 and (not t['cuit'] or 'BANCO' in norm(t['contraparte'])) and 'PRESTAMO' not in leyenda and 'CUOTA' not in leyenda


def resumir(fuentes, cfg, mes, hoy):
    """Lo que muestra la pantalla, en centavos. Vacío si la cuenta de control no da."""
    informe = cruzar(fuentes, cfg, mes, hoy)
    if not informe['control_ok']:
        return None
    # Lo que pasó después de la última bajada de Tango puede estar cargado y no haberse traído.
    limite = min(hoy, fuentes['foto'] or hoy) - timedelta(days=ESPERA)
    de_mayor = lambda filas: sorted(filas, key=lambda f: (-abs(f['c']), f['fecha'], f['que']))
    vigentes = [t for t in informe['solo_tango'] if not t.get('anulado')]
    # Si el extracto todavía no llega a esa fecha, no se puede decir que falte en el banco.
    # Lo de los últimos días espera igual que del lado del banco: puede aparecer con otra fecha.
    firmes = [t for t in vigentes if not t['estado'].startswith('todavía') and t['fecha'] <= limite]
    espera = [t for t in vigentes if t not in firmes]
    faltan = [renglon_tango(t) | dict(nota='' if t['estado'].startswith('no aparece') else t['estado']) for t in firmes]
    niveles = {n: sum(r['por_nivel'][n]['c'] for r in informe['resumen']) for n in reglas().NIVELES}
    hasta, por_cuenta, cuentas, principal = fuentes['hasta'], {r['cuenta']: r for r in informe['resumen']}, [], {}
    igual = lambda r: sum(n['c'] for n in r['por_nivel'].values())
    viejos = [b for b in informe['gastos'] if b['fecha'] <= limite]
    for nombre, cod in cfg['cuentas'].items():
        r = por_cuenta.get(nombre)
        if r is None and nombre not in hasta:
            continue
        principal.setdefault(cod, nombre)  # Lo de Tango va una sola vez, en la primera cuenta que se muestra.
        cuentas.append(dict(nombre=corta(nombre), hasta=hasta[nombre], movido=r['movido'] if r else 0, igual=igual(r) if r else 0, gastos=suma(b for b in viejos if b['cuenta'] == nombre),
                            falta=suma(b for b in informe['solo_banco'] if b['cuenta'] == nombre and b['fecha'] <= limite),
                            de_mas=suma(t for t in firmes if t['cod'] == cod) if principal[cod] == nombre else 0))
    return dict(
        movido=sum(r['movido'] for r in informe['resumen']), conciliado=sum(igual(r) for r in informe['resumen']), limite=limite, niveles=niveles, cuentas=cuentas,
        falta=de_mayor(renglon_banco(b) for b in informe['solo_banco'] if b['fecha'] <= limite), nuevos=de_mayor(renglon_banco(b) for b in informe['solo_banco'] if b['fecha'] > limite),
        de_mas=de_mayor(faltan), espera=(len(espera), suma(espera)),
        gastos=(len(viejos), suma(viejos)), gastos_nuevos=len(informe['gastos']) - len(viejos), gastos_tango=-sum(t['c'] for t in firmes if parece_gasto(t)),
        revisar=[renglon_banco(x) if x['lado'] == 'Banco' else renglon_tango(x) for x in sorted(informe['revisar'], key=lambda x: (x['motivo'], x['fecha']))],
        dudosos=[dict(fecha=p['banco'][0]['fecha'] if p['banco'] else p['tango'][0]['fecha'], c=sum(b['c'] for b in p['banco']), nota=p['criterio'],
                      banco=' + '.join(b['texto'] or 'Sin detalle' for b in p['banco'][:3]), tango=' + '.join(renglon_tango(t)['que'] for t in p['tango'][:3]))
                 for p in informe['pares'] if p['nivel'] == 'Posible'])


def meses_cruzables(fuentes):
    """Los meses con movimientos del banco que Tango trae enteros, del más nuevo al más viejo."""
    if not fuentes['tango']:
        return []
    imposibles = {t['fecha'] for t in reglas().fechas_imposibles(fuentes['tango'], timezone.localdate())}
    dias = sorted({t['fecha'] for t in fuentes['tango']} - imposibles, reverse=True)
    if not dias:
        return []
    desde = dias[0]
    for dia in dias:
        if (desde - dia).days > HUECO:
            break
        desde = dia
    return sorted({b['fecha'].replace(day=1) for b in fuentes['banco'] if b['fecha'].replace(day=1) >= desde}, reverse=True)


def ultima_lista(cliente):
    """La última importación que cambia el cruce, con los extractos cargados a mano. Las demás no obligan a emparejar de nuevo."""
    from .extractos import version
    ultima, cargados = m.Corrida.objects.filter(Q(fuente__in=(BANCO, 'Banco_saldos')) | Q(fuente__startswith=TESORERIA) | Q(fuente__startswith=CHEQUES), cliente=cliente,
                                    estado='ok', es_control=False).order_by('-pk').values_list('pk', flat=True).first(), version(cliente)
    return f'{ultima}+{cargados}' if ultima and cargados else ultima


def resultados(cliente, hoy, pedido=None):
    """Los meses que hay y el resumen de los pedidos. Se guarda en memoria hasta que entre otra lista: emparejar un mes lleva un par de segundos."""
    cfg = configuracion(cliente)
    ultima = ultima_lista(cliente)
    fuentes, clave = None, f'cruce-{cliente.pk}-{ultima}-{hoy}'

    def recordar(nombre, calcular):
        nonlocal fuentes
        valor = cache.get(f'{clave}-{nombre}') if ultima else None
        if valor is None:
            fuentes = fuentes or leer(cliente, cfg)
            valor = [calcular(fuentes)]  # En una lista: así un resultado vacío también se recuerda.
            cache.set(f'{clave}-{nombre}', valor, 24 * 60 * 60)
        return valor[0]

    meses = recordar('meses', meses_cruzables)
    ajenas = recordar('ajenas', lambda f: {k: sorted({d.replace(day=1) for d in dias}) for k, dias in f['sin_par'].items()})
    return meses, ajenas, {x: recordar(x, lambda f, x=x: resumir(f, cfg, x, hoy)) for x in (pedido(meses) if pedido else []) if x in meses}


def sin_cargar(cliente, hoy):
    """Para Inicio: lo que el banco muestra hace una semana o más y Tango no tiene, de este mes y el anterior. Es lo mismo que dice el mail de los miércoles."""
    este = hoy.replace(day=1)
    anterior = (este - timedelta(days=1)).replace(day=1)
    _, _, listos = resultados(cliente, hoy, lambda meses: [anterior, este])
    if not listos or None in listos.values():
        return None
    filas = [f for r in listos.values() for f in r['falta']]
    return dict(cantidad=len(filas), importe=pesos(suma(filas)), mes=max((x for x, r in listos.items() if r['falta']), default=None)) if filas else None


def preparar(cliente):
    """Deja hecha la cuenta del aviso de Inicio: emparejar dos meses lleva unos segundos y no puede demorar la primera pantalla."""
    if not tiene_cruce(cliente):
        return
    # De a uno: una tanda demorada pisaría con su cuenta vieja la que se acaba de hacer. Quien espera vuelve a mirar cuál es la última lista.
    with candado_de(f'finauto:cruce:{cliente.pk}', espera=30) as tomado:
        if not tomado:
            return  # Hasta la próxima tanda, Inicio dice que la cuenta no está hecha.
        ultima, hoy = ultima_lista(cliente), timezone.localdate()
        if guardado := memoria.leer_propio(cliente, 'cruce', 'aviso.json'):
            if (guardado['lista'], guardado['dia']) == (ultima, str(hoy)):
                return
        falta = sin_cargar(cliente, hoy)
        memoria.guardar_propio(cliente, 'cruce', 'aviso.json', dict(lista=ultima, dia=str(hoy), falta=falta and dict(falta, importe=str(falta['importe']), mes=str(falta['mes']))))


def aviso_guardado(cliente):
    """Lo que dejó `preparar`: lo que falta cargar, None si no falta nada o False si todavía no se hizo la cuenta con la última lista."""
    guardado = memoria.leer_propio(cliente, 'cruce', 'aviso.json')
    if not guardado or (guardado['lista'], guardado['dia']) != (ultima_lista(cliente), str(timezone.localdate())):
        return False
    falta = guardado['falta']
    return falta and dict(falta, importe=Decimal(falta['importe']), mes=date.fromisoformat(falta['mes']))


def tapar(texto):
    """Las pistas traen importes adentro del texto: también los tiene que tapar el ojo."""
    partes, desde = [], 0
    for x in IMPORTE.finditer(texto):
        partes += [texto[desde:x.start()], format_html('<span class="plata">{}</span>', x.group())]
        desde = x.end()
    return format_html_join('', '{}', ((p,) for p in (*partes, texto[desde:])))


def presentar(filas):
    return [dict(f, nota=tapar(f['nota']), texto=mostrar(pesos(f['c']), 'n', MONEDA), entra=f['c'] > 0) for f in filas]


def lista(filas):
    listas = presentar(filas)
    return dict(primeros=listas[:A_LA_VISTA], resto=listas[A_LA_VISTA:], cantidad=len(filas), total=importe(pesos(suma(filas)), MONEDA))


def porcentaje(parte, total):
    """Para abajo: «100%» solo si no falta nada."""
    return parte * 100 // total if total else None


def pantalla_cruce(cliente, pedido=''):
    hoy = timezone.localdate()
    if not tiene_cruce(cliente):
        return dict(error='Para cruzar hacen falta los movimientos de los bancos, los comprobantes de Tesorería de Tango y saber qué cuenta de Tango es cada banco.')
    elegido = []

    def cual(meses):
        elegido[:] = [x for x in meses if f'{x:%Y-%m}' == pedido] if pedido else meses[:1]
        return elegido

    meses, ajenas, listos = resultados(cliente, hoy, cual)
    contexto = dict(meses=[(f'{x:%Y-%m}', nombre_mes(f'{x:%Y-%m}')) for x in meses])
    if not elegido:
        return dict(contexto, error='No hay datos para ese mes.' if pedido else 'Todavía no hay un mes con datos del banco y de Tango.')
    mes = elegido[0]
    r = listos[mes]
    contexto.update(mes=f'{mes:%Y-%m}', nombre_mes=nombre_mes(f'{mes:%Y-%m}'), en_curso=mes == hoy.replace(day=1),
                    anterior=next((f'{x:%Y-%m}' for x in meses if x < mes), ''), siguiente=next((f'{x:%Y-%m}' for x in reversed(meses) if x > mes), ''))
    if r is None:
        return dict(contexto, error='La cuenta de control de este mes no da: no se muestra ningún número hasta revisarlo.')
    foto, fin = foto_tango(cliente, configuracion(cliente)), limites(mes)[1]
    return dict(contexto, foto=foto, espera_dias=ESPERA, limite=r['limite'], tango_viejo=bool(foto and foto < hoy - timedelta(days=ESPERA)),
        parte=porcentaje(r['conciliado'], r['movido']), movido=importe(pesos(r['movido']), MONEDA), a_mirar=porcentaje(r['niveles']['Posible'], r['movido']),
        falta=lista(r['falta']), nuevos=lista(r['nuevos']), de_mas=lista(r['de_mas']), espera=dict(cantidad=r['espera'][0], texto=mostrar(pesos(r['espera'][1]), 'n', MONEDA)),
        gastos=dict(importe(pesos(r['gastos'][1]), MONEDA), cantidad=r['gastos'][0], nuevos=r['gastos_nuevos']), gastos_tango=importe(pesos(r['gastos_tango']), MONEDA) if r['gastos_tango'] else None,
        cuentas=[dict(c, parte=porcentaje(c['igual'], c['movido']), movido=mostrar(pesos(c['movido']), 'n', MONEDA), falta=mostrar(pesos(c['falta']), 'n', MONEDA) if c['falta'] else '',
                      gastos=mostrar(pesos(c['gastos']), 'n', MONEDA) if c['gastos'] else '',
                      de_mas=mostrar(pesos(c['de_mas']), 'n', MONEDA) if c['de_mas'] else '', corto=c['hasta'] < min(fin, hoy - timedelta(days=ESPERA))) for c in r['cuentas']],
        revisar=presentar(r['revisar']), dudosos=presentar(r['dudosos']), ajenas=[cuenta for cuenta, cuando in ajenas.items() if mes in cuando])
