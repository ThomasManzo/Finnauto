"""El comando y la pantalla usan los mismos números y criterios."""
import re
from datetime import date, datetime, time, timedelta
from django.core.management.base import CommandError
from django.utils import timezone
from datos.models import Cotizacion, Moneda
from datos.resumen_caja import resumen_caja
from datos.resumen_mes import resumen_publicidad, resumen_ventas


def limites_mes(mes):
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", mes):
            raise ValueError
        primero = date.fromisoformat(f"{mes}-01")
        if primero.year < 2000:  # No hay datos de antes, y con el año 1 no se puede restar un día.
            raise ValueError
        siguiente = date(primero.year + (primero.month == 12), primero.month % 12 + 1, 1)
    except ValueError:
        raise CommandError("Indicá un mes válido con el formato AAAA-MM.") from None
    return primero, siguiente


def indicadores_mes(cliente, mes):
    primero, siguiente = limites_mes(mes)
    zona = timezone.get_default_timezone()
    inicio = timezone.make_aware(datetime.combine(primero, time.min), zona)
    fin = timezone.make_aware(datetime.combine(siguiente, time.min), zona)
    indicadores = []

    def agregar(nombre, valor, criterio, **detalle):
        indicadores.append(dict(nombre=nombre, valor=valor, criterio=criterio, **detalle))

    resumen_ventas(agregar, cliente, inicio, fin, primero)
    resumen_publicidad(agregar, cliente, primero, siguiente)
    resumen_caja(agregar, cliente, primero, siguiente)
    dolar = Cotizacion.objects.filter(cliente=cliente,
        tipo=Cotizacion.Tipo.OFICIAL, moneda_base=Moneda.USD, moneda=Moneda.ARS,
        fecha__gte=primero, fecha__lt=siguiente, compra__gt=0,  # Un cero está mal cargado: vale el anterior.
    ).order_by("-fecha", "origen", "pk").first()
    agregar("dolar_oficial_comprador", dolar.compra if dolar else None,
            "Precio de compra del último dólar oficial del mes.",
            fecha=dolar.fecha if dolar else None, unidad="ARS por USD")
    return indicadores


# Las traducciones se concentran acá; un nombre nuevo sigue siendo visible en el detalle.
NOMBRES = {
    'venta_bruta': 'Venta con canceladas y devueltas', 'venta_sin_canceladas_ni_devueltas': 'Venta sin canceladas ni devueltas',
    'neto_cobrado_total': 'Neto de ventas', 'publicidad_mes': 'Publicidad del mes',
    'caja_consolidada_neto': 'Caja neta consolidada', 'galicia_saldo_csv': 'Saldo de Galicia',
    'mp_disponible_cierre': 'Disponible de Mercado Pago', 'mp_a_liberar': 'A liberar de Mercado Pago',
    'dolar_oficial_comprador': 'Dólar oficial comprador', 'ventas_cantidad': 'Cantidad de ventas',
    'ventas_total': 'Total de ventas', 'ventas_excluidas_cantidad': 'Cantidad excluida',
    'ventas_excluidas_importe': 'Total excluido', 'ventas_excluidas_bruto': 'Bruto excluido',
    'ventas_brutas_canal': 'Venta del canal con canceladas y devueltas', 'ml_neto_tablero': 'Neto de Mercado Libre',
    'tiendanube_neto': 'Neto de Tiendanube', 'mostrador_neto': 'Neto de mostrador',
    'publicidad_ml_elegida': 'Publicidad de Mercado Libre',
    'publicidad_planilla_plataforma': 'Publicidad por plataforma',
    'pase_mp_galicia': 'Pase entre cuentas propias', 'pases_neto_mes': 'Pases entre cuentas del mes',
    'flex': 'Flex', 'ml_cantidad_todos_los_estados': 'Ventas de Mercado Libre, todos los estados',
    'ml_cargos': 'Cargos de Mercado Libre', 'ml_otros_cargos': 'Otros cargos de Mercado Libre',
    'ml_neto_liquidaciones_referencia': 'Neto según las liquidaciones (referencia)',
    'publicidad_api': 'Publicidad de la bajada diaria', 'publicidad_planilla_ml': 'Publicidad de Mercado Libre en la planilla',
    'publicidad_planilla_total': 'Publicidad total de la planilla',
    'publicidad_diferencia_api_menos_planilla_ml': 'Diferencia entre la bajada diaria y la planilla',
    'galicia_saldo_extracto': 'Saldo de Galicia según el extracto',
    'galicia_saldo_diferencia_extracto_menos_csv': 'Diferencia entre el extracto y el saldo informado',
    'mp_disponible_inicial': 'Disponible inicial de Mercado Pago', 'mp_disponible_calculado': 'Disponible calculado de Mercado Pago',
    'mp_control_diferencia_calculado_menos_informado': 'Diferencia entre lo calculado y lo informado',
    'mp_saldo_csv': 'Saldo total de Mercado Pago', 'mp_a_liberar_csv_referencia': 'A liberar según el archivo (referencia)',
}
for prefijo, entidad in [('galicia', 'Galicia'), ('mp', 'Mercado Pago'), ('caja_consolidada', 'Caja consolidada')]:
    for sufijo, nombre in [('entradas', 'Entradas'), ('salidas', 'Salidas'), ('neto', 'Neto')]:
        NOMBRES.setdefault(prefijo+'_'+sufijo, nombre+' de '+entidad)
PRINCIPALES = ('venta_bruta', 'venta_sin_canceladas_ni_devueltas', 'neto_cobrado_total', 'publicidad_mes',
    'caja_consolidada_neto', 'galicia_saldo_csv', 'mp_disponible_cierre', 'mp_a_liberar', 'dolar_oficial_comprador')
CANALES = {'mercadolibre': 'Mercado Libre', 'tiendanube': 'Tiendanube', 'mostrador': 'Mostrador'}
SIN_VENTAS = 'Sin ventas este mes'
# Los cuatro de arriba, con los nombres que eligió Thomas (27/12/2026).
DESTACADOS = {'venta_sin_canceladas_ni_devueltas': 'Venta bruta', 'neto_cobrado_total': 'Ventas menos gastos operativos',
              'caja_consolidada_neto': 'Ingresos menos egresos', 'mp_a_liberar': 'Por liberar'}
PARA_MIRAR = ('Control:', 'Falta', 'Incompleto')
NETOS = {'mercadolibre': 'ml_neto_tablero', 'tiendanube': 'tiendanube_neto', 'mostrador': 'mostrador_neto'}


MESES = ('Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto',
         'Septiembre', 'Octubre', 'Noviembre', 'Diciembre')


def nombre_mes(mes):
    try:
        primero = limites_mes(mes)[0]
    except (CommandError, TypeError):
        return ''
    return f'{MESES[primero.month - 1]} {primero.year}'


def meses_disponibles(cliente):
    # Mandan las fuentes que arman esta pantalla. Con el dólar o las cargas a mano aparecerían meses
    # viejos o futuros que se verían vacíos; por eso solo se usan si el cliente no tiene nada de lo otro.
    from .tablas import CATALOGO
    from .models import FlexMensual, Liberacion, Movimiento, PublicidadDiaria, PublicidadMensual, SaldoDiario, Venta, VentaItem
    fuentes = (FlexMensual, Liberacion, Movimiento, PublicidadDiaria, PublicidadMensual, SaldoDiario, Venta)
    meses, ventas, otros = set(), set(), set()
    for t in CATALOGO:
        if not t.fecha or t.modelo is VentaItem:
            continue
        q = t.modelo.objects.filter(cliente=cliente, **t.propio)
        tipo = next((tipo for c, _, tipo in t.columnas if c == t.fecha), 'f')
        fechas = q.datetimes(t.fecha, 'month') if tipo == 'h' else q.dates(t.fecha, 'month')
        encontrados = {f'{d.year:04d}-{d.month:02d}' for d in fechas}
        (meses if t.modelo in fuentes else otros).update(encontrados)
        if t.modelo is Venta:
            ventas.update(encontrados)
    meses = meses or otros
    return sorted(meses, reverse=True), max(ventas) if ventas else max(meses, default='')


def tablas_mes(indicadores, indice):
    """Ordena los mismos valores en tablas. No calcula nada: cada celda es un indicador del detalle."""
    from .tablas import mostrar

    def celda(nombre, moneda, de='', estado=''):
        fila = indice.get((nombre, moneda, de, estado))
        return fila['valor'] if fila else '—'

    ventas, caja, publicidad, pases = [], [], [], []
    for moneda in sorted({i['moneda'] for i in indicadores if i['nombre'] == 'ventas_cantidad'}):
        for canal, etiqueta in CANALES.items():
            neto = indice.get((NETOS[canal], moneda, '', ''))
            fila = dict(canal=etiqueta, moneda=moneda, cantidad=celda('ventas_cantidad', moneda, canal),
                        bruta=celda('ventas_brutas_canal', moneda, canal),
                        neto=neto['valor'] if neto else '—', avisos=neto['avisos'] if neto else [], excluidas=[])
            for estado in ('anuladas', 'devueltas', 'sin_pago'):
                cantidad = celda('ventas_excluidas_cantidad', moneda, canal, estado)
                importe = celda('ventas_excluidas_bruto', moneda, canal, estado)
                # De un paquete puede caerse un solo producto: ninguna venta entera, y sí plata.
                hay_importe = bool((indice.get(('ventas_excluidas_bruto', moneda, canal, estado)) or {}).get('numero'))
                fila['excluidas'].append((cantidad, '' if cantidad in ('—', 'Sin datos este mes', SIN_VENTAS) or cantidad == '0' and not hay_importe else importe))
            ventas.append(fila)
    for prefijo, etiqueta in (('galicia', 'Galicia'), ('mp', 'Mercado Pago'), ('caja_consolidada', 'Consolidada')):
        for i in indicadores:
            if i['nombre'] == prefijo + '_neto':
                de = i.get('cuenta') or ''
                caja.append(dict(nombre=etiqueta, cuenta=de, moneda=i['moneda'],
                    importes=[celda(f'{prefijo}_{s}', i['moneda'], de) for s in ('entradas', 'salidas', 'neto')],
                    # La explicación general ya va al pie de la tabla: acá solo lo que falta.
                    avisos=[a for a in indice[i['nombre'], i['moneda'], de, '']['avisos'] if a.startswith('Falta')]))
    for i in indicadores:
        if i['nombre'] == 'pase_mp_galicia':
            pases.append(dict(sale=i['fecha_mp'], entra=i['fecha_galicia'], de=i['cuenta_mp'], a=i['cuenta_galicia'],
                              importe=mostrar(i['valor'], 'n', i['moneda'])))
        elif i['nombre'] == 'publicidad_ml_elegida':
            fila = indice[i['nombre'], i['moneda'], '', '']
            publicidad.append(dict(nombre='Mercado Libre', valor=fila['valor'], avisos=fila['avisos']))
        elif i['nombre'] == 'publicidad_planilla_plataforma' and i['plataforma'] != 'mercado libre':
            publicidad.append(dict(nombre=i['plataforma'].title(), valor=mostrar(i['valor'], 'n', i['moneda']),
                                   avisos=['Fuente usada: planilla mensual.']))
    return dict(ventas=ventas, caja=caja, publicidad=publicidad, pases=pases)


def limite_cobertura(siguiente):
    """Desde cuándo una bajada ya vio todo el período. Si no terminó, tiene que ser de hoy: una de ayer a la mañana no vio la tarde."""
    return timezone.make_aware(datetime.combine(min(siguiente, timezone.localdate()), time.min), timezone.get_default_timezone())


def bajada_entera(cliente, archivo, siguiente):
    """La bajada automática dijo que terminó bien después del período. Es la única prueba de que un día sin datos fue un día sin movimiento."""
    from .estado_bajadas import FUENTES
    from .models import Bajada, Corrida
    fuente = next((f for f, (_, *archivos) in FUENTES.items() if archivo in archivos), None)
    limite = limite_cobertura(siguiente)
    if fuente is None:
        return False
    # Al activar o pausar una bajada también queda un control «bien», pero no trajo nada.
    controles = Corrida.objects.filter(cliente=cliente, fuente=fuente, es_control=True, estado=Corrida.Estado.OK, fin__gte=limite).values_list('detalle_control', flat=True)
    return any(not (d.get('esperando') or d.get('pausada')) for d in controles) or Bajada.objects.filter(cliente=cliente, fuente=fuente, ultimo_exito__gte=limite).exists()


def cubierto(cliente, archivo, siguiente, desde=None):
    """La última importación que guardó datos entró entera, es posterior al período y lo cubre: desde el primer día, si se pide, y hasta el último.
    Que sea reciente no alcanza: un archivo de hoy puede traer datos hasta la semana pasada. Un intento fallido no cuenta: no cambia nada."""
    from .models import Corrida
    ultima = Corrida.objects.filter(cliente=cliente, fuente=archivo, es_control=False).exclude(
        estado=Corrida.Estado.FALLO).order_by('-fin', '-pk').first()
    if ultima is None or ultima.estado != Corrida.Estado.OK or ultima.rechazadas or ultima.posteriores:
        return False
    empieza, termina = ultima.parametros.get('desde'), ultima.parametros.get('hasta')
    if ultima.fin < limite_cobertura(siguiente) or desde and (not empieza or empieza > str(desde)):
        return False
    ultimo_dia = min(siguiente, timezone.localdate()) - timedelta(days=1)
    return bajada_entera(cliente, archivo, siguiente) or bool(termina) and termina >= str(ultimo_dia)


def sin_huecos(dias, desde, hasta, tope):
    """Ningún tramo de más de `tope` días seguidos sin nada, contando las dos puntas."""
    marcas = [desde - timedelta(days=1), *sorted(d for d in dias if desde <= d <= hasta), hasta + timedelta(days=1)]
    return all((b - a).days <= tope + 1 for a, b in zip(marcas, marcas[1:]))


def ventas_atrasadas(cliente, hoy, dias, desde):
    """[(canal, hasta qué día)] de los que se bajan solos, vendieron después de `desde` y hace más de `dias` que no traen nada nuevo.
    Con un canal parado y otro al día, el total parece completo y no lo es. El mostrador se carga a mano: ahí no se puede saber."""
    from .estado_bajadas import FUENTES
    from .models import Corrida, Venta
    vendieron, zona, atrasados = set(Venta.objects.filter(cliente=cliente, fecha__date__gte=desde).values_list('canal', flat=True)), timezone.get_default_timezone(), []
    for canal in (c for c in CANALES if c in FUENTES and c in vendieron):
        fin = Corrida.objects.filter(cliente=cliente, fuente=FUENTES[canal][1], es_control=False).exclude(estado=Corrida.Estado.FALLO).order_by('-fin').values_list('fin', flat=True).first()
        if fin and (hoy - timezone.localtime(fin, zona).date()).days > dias:
            atrasados.append((CANALES[canal], timezone.localtime(fin, zona).date()))
    return atrasados


def canales_sin_ventas(cliente, canales, primero, siguiente):
    """De los canales vacíos, cuáles no vendieron de verdad. El resto queda como dato que falta.

    Solo lo afirmamos si la bajada del canal está en verde, lo bajado se importó después de ese mes (cada
    archivo trae toda la historia) y ya había ventas de antes. El mostrador se carga a mano: ahí no hay forma de saberlo.
    """
    from .estado_bajadas import FUENTES, panel_bajadas
    from .models import Venta
    canales = [c for c in canales if c in FUENTES]
    if not canales:
        return set()
    fuentes = panel_bajadas([{'id': cliente.pk, 'nombre': cliente.nombre}])[0]['fuentes']
    al_dia = {f.nombre for f in fuentes if f.color == 'verde' and f.bajada}
    return {c for c in canales if FUENTES[c][0] in al_dia and cubierto(cliente, FUENTES[c][1], siguiente)
            and Venta.objects.filter(cliente=cliente, canal=c, fecha__date__lt=primero).exists()}


def dias(cantidad):
    return 'Falta 1 día' if cantidad == 1 else f'Faltan {cantidad} días'


def pantalla_mes(cliente, mes):
    from . import models as m
    from .tablas import importe, mostrar
    from django.db.models import Count, Max
    primero, siguiente = limites_mes(mes)
    indicadores = indicadores_mes(cliente, mes)
    ventas = m.Venta.objects.filter(cliente=cliente, fecha__date__gte=primero, fecha__date__lt=siguiente)
    cantidades = {(r['moneda'], r['canal']): r['cantidad'] for r in
                  ventas.values('moneda', 'canal').annotate(cantidad=Count('pk'))}
    fuentes = []
    con_ventas = {canal for _, canal in cantidades}
    sin_ventas = canales_sin_ventas(cliente, [c for c in CANALES if c not in con_ventas], primero, siguiente)
    for canal, etiqueta in CANALES.items():
        ultimo = SIN_VENTAS if canal in sin_ventas else ventas.filter(canal=canal).aggregate(fecha=Max('fecha'))['fecha']
        fuentes.append((etiqueta, ultimo))
    consultas = {
        'Galicia': m.Movimiento.objects.filter(cliente=cliente, fuente='galicia_movimientos.csv', cuenta__entidad='Galicia'),
        'Mercado Pago': m.Liberacion.objects.filter(cliente=cliente, fuente='mp_liberaciones.csv', cuenta__entidad='Mercado Pago'),
    }
    caja = {}
    for fuente, q in consultas.items():
        q = q.filter(fecha__gte=primero, fecha__lt=siguiente)
        fuentes.append((fuente, q.aggregate(fecha=Max('fecha'))['fecha']))
        caja[fuente] = list(q.values('moneda', 'cuenta__identificador').annotate(cantidad=Count('pk')))
    for modelo, campo, etiqueta in [(m.PublicidadDiaria, 'fecha', 'Publicidad diaria'),
            (m.PublicidadMensual, 'periodo', 'Publicidad mensual')]:
        q = modelo.objects.filter(cliente=cliente, **{campo+'__gte': primero, campo+'__lt': siguiente})
        fuentes.append((etiqueta, q.aggregate(fecha=Max(campo))['fecha']))
    # Cada tipo de dólar llega por su lado: uno al día no puede tapar a otro atrasado.
    dolares = dict(m.Cotizacion.objects.filter(cliente=cliente, fecha__gte=primero, fecha__lt=siguiente).values_list('tipo').annotate(Max('fecha')))
    fuentes += [(f'Dólar {nombre}', dolares.get(tipo)) for tipo, nombre in (('oficial', 'oficial'), ('mep', 'MEP'), ('blue', 'blue'))]
    for fuente, etiqueta in [('galicia_saldo.csv', 'Saldo de Galicia'), ('mp_saldo.csv', 'Saldo de Mercado Pago')]:
        q = m.SaldoDiario.objects.filter(cliente=cliente, fuente=fuente, fecha__gte=primero, fecha__lt=siguiente)
        fuentes.append((etiqueta, q.aggregate(fecha=Max('fecha'))['fecha']))
    arriba, detalle, indice = [], [], {}
    for i in indicadores:
        nombre, moneda = i['nombre'], i.get('moneda', 'ARS')
        avisos, faltan, vacios = [], [], []
        valor = i['valor']
        canal = i.get('canal') or ('mercadolibre' if nombre.startswith('ml_') else
                                   {'tiendanube_neto': 'tiendanube', 'mostrador_neto': 'mostrador'}.get(nombre))
        sin_fuente = canal and not cantidades.get((moneda, canal))
        if nombre in ('venta_bruta', 'venta_sin_canceladas_ni_devueltas', 'neto_cobrado_total'):
            sin_nada = [c for c in CANALES if not cantidades.get((moneda, c))]
            faltan = [CANALES[c] for c in sin_nada if c not in sin_ventas]
            vacios = [CANALES[c] for c in sin_nada if c in sin_ventas]
            if len(sin_nada) == len(CANALES):
                valor = None
        if nombre == 'neto_cobrado_total' and not any(
                r['valor'] is not None and cantidades.get((moneda, c)) for r in indicadores for c, n in NETOS.items()
                if r['nombre'] == n and r.get('moneda') == moneda):
            # Hay ventas, pero ninguna tiene neto: sumar cero haría creer que no se cobró nada.
            valor = None
        if nombre.startswith('caja_consolidada_') or nombre == 'pases_neto_mes':
            faltan = [f for f, filas in caja.items() if not any(r['moneda'] == moneda for r in filas)]
            if len(faltan) == len(caja):
                valor = None
        if nombre in {f'{p}_{s}' for p in ('galicia', 'mp') for s in ('entradas', 'salidas', 'neto')}:
            filas = caja['Galicia' if nombre.startswith('galicia') else 'Mercado Pago']
            sin_fuente = not any(r['moneda'] == moneda and r['cuenta__identificador'] == i.get('cuenta') for r in filas)
        if nombre == 'caja_consolidada_neto':
            avisos.append('Entradas menos salidas de Galicia y Mercado Pago, sin los pases entre ellas.')
        if faltan:
            avisos.append('Faltan datos de: '+', '.join(faltan)+'.')
        if vacios:
            avisos.append(SIN_VENTAS+': '+', '.join(vacios)+'.')
        if nombre == 'venta_bruta':
            avisos.append('Incluye las canceladas y devueltas de Mercado Libre.')
        if nombre in ('tiendanube_neto', 'neto_cobrado_total'):
            tn = next((r for r in indicadores if r['nombre'] == 'tiendanube_neto' and r.get('moneda') == moneda), {})
            if tn.get('ordenes_estimadas') or tn.get('ordenes_sin_neto'):
                avisos.append(f"Órdenes estimadas: {tn.get('ordenes_estimadas', 0)}; sin neto: {tn.get('ordenes_sin_neto', 0)}.")
        if nombre == 'publicidad_mes':
            # Si faltan días y tampoco hay planilla, el total queda sin dato: decimos por qué y cuánto hay.
            ml = next((r for r in indicadores if r['nombre'] == 'publicidad_ml_elegida' and r.get('moneda') == moneda), {})
            api = next((r['valor'] for r in indicadores if r['nombre'] == 'publicidad_api' and r.get('moneda') == moneda), None)
            if ml.get('dias_faltantes_api'):
                avisos.append(f"{dias(len(ml['dias_faltantes_api']))} de la bajada diaria de Mercado Libre"
                              + (f"; lo bajado suma {mostrar(api, 'n', moneda)}." if api is not None else '.'))
        if i.get('incompleto'):
            avisos.append('Incompleto: '+i['incompleto']+'.')
        if i.get('dias_faltantes_api'):
            avisos.append(f"{dias(len(i['dias_faltantes_api']))} de publicidad diaria.")
        if i.get('estado') == 'no cierra' or ('diferencia' in nombre and valor not in (None, 0)):
            avisos.append('Los valores comparados no coinciden.')
        if i.get('fecha'):
            avisos.append('Fecha del saldo o dato: '+mostrar(i['fecha'], 'f')+'.')
        if i.get('desde'):
            avisos.append('Desde el '+mostrar(i['desde'], 'f')+'.')
        if nombre == 'publicidad_ml_elegida':
            avisos.append('Fuente usada: '+{'api': 'publicidad diaria', 'planilla': 'planilla mensual'}.get(i.get('fuente'), 'Sin dato')+'.')
        if nombre.startswith('pase'):
            avisos.append('Son pases entre cuentas propias, no son ingresos ni gastos.')
        cantidad = 'cantidad' in nombre
        fila = dict(moneda=moneda, cuenta=i.get('cuenta', ''), titulo=NOMBRES.get(nombre, nombre),
            valor=(SIN_VENTAS if canal in sin_ventas else 'Sin datos este mes') if sin_fuente else mostrar(valor, 'n', '' if cantidad else moneda),
            numero=None if sin_fuente else valor,
            contexto=' · '.join(str(v) for v in (moneda, CANALES.get(canal, ''), i.get('cuenta'),
                                                i.get('plataforma'), i.get('estado')) if v),
            avisos=avisos, tecnico=nombre, criterio=i['criterio'],
            detalles=[(k, str(v)) for k, v in i.items() if k not in ('nombre', 'valor', 'criterio')])
        # Se conserva el valor original del cálculo: el detalle lo aclara cuando la pantalla dice que falta la fuente.
        fila['valor_calculado'] = mostrar(i['valor'], 'n', '' if cantidad else moneda)
        detalle.append(fila)
        indice[nombre, moneda, i.get('canal') or i.get('cuenta') or i.get('plataforma') or '', i.get('estado') or ''] = fila
        if nombre in PRINCIPALES:
            controles = [r for r in indicadores if 'diferencia' in r['nombre']
                         and r.get('cuenta') == i.get('cuenta') and r.get('moneda') == i.get('moneda')
                         and r['valor'] not in (None, 0)]
            if i.get('cuenta') and controles:
                avisos.extend(f"Control: hay {mostrar(abs(r['valor']), 'n', moneda)} de diferencia entre "
                              + ('el extracto y el saldo informado.' if r['nombre'].startswith('galicia')
                                 else 'lo calculado y lo informado.') for r in controles)
            arriba.append(fila)
    arriba.sort(key=lambda i: PRINCIPALES.index(i['tecnico']))
    monedas = sorted({i['moneda'] for i in arriba if i['tecnico'] != 'dolar_oficial_comprador'})
    # Los otros van plegados. Si alguno tiene algo para mirar, el recuadro se abre solo.
    destacados = [(moneda, [dict(i, titulo=DESTACADOS[i['tecnico']], **{'importe': importe(i['numero'], moneda)})
                            for i in arriba if i['moneda'] == moneda and i['tecnico'] in DESTACADOS]) for moneda in monedas]
    for _, filas in destacados:
        for i in filas:
            # Arriba solo se marca lo que hace dudar del número. Lo que explica cómo se arma está al pie de la pantalla.
            i['ojo'] = [a for a in i['avisos'] if a.startswith((*PARA_MIRAR, 'Órdenes estimadas'))]
            i['al'] = next((a.removeprefix('Fecha del saldo o dato: ').rstrip('.') for a in i['avisos'] if a.startswith('Fecha del saldo')), '')
            i['varias'] = sum(o['tecnico'] == i['tecnico'] for o in filas) > 1
    grupos_arriba = [(moneda, [i for i in arriba if i['moneda'] == moneda and i['tecnico'] not in (*DESTACADOS, 'publicidad_mes', 'dolar_oficial_comprador')])
                     for moneda in monedas]
    tablas = tablas_mes(indicadores, indice)
    plegado = [i for _, filas in grupos_arriba for i in filas] + tablas['caja']
    dolar = [i for i in arriba if i['tecnico'] == 'dolar_oficial_comprador']
    # La planilla mensual no tiene día: decir «01/11» haría creer que está cargada solo hasta esa fecha.
    fuentes = [(etiqueta, 'Sin datos este mes' if fecha is None else fecha if fecha == SIN_VENTAS else 'Cargada' if etiqueta == 'Publicidad mensual'
                else mostrar(timezone.localtime(fecha) if isinstance(fecha, datetime) else fecha, 'f')) for etiqueta, fecha in fuentes]
    return dict(arriba=arriba, grupos_arriba=grupos_arriba, dolar=dolar,
                **tablas, indicadores=detalle, fuentes=fuentes, destacados=destacados, avisos_arriba=[(i['titulo'], a) for _, filas in destacados for i in filas for a in i['ojo']],
                publicidad_mes=[i for i in arriba if i['tecnico'] == 'publicidad_mes'],
                abrir=any(a.startswith(PARA_MIRAR) for i in plegado for a in i['avisos']),
                en_curso=primero <= timezone.localdate() < siguiente)
