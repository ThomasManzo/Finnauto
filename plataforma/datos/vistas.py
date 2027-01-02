# Todas las pantallas son de lectura. Quién ve cada una está en acceso.py.
from base64 import b64encode
from functools import wraps
from pathlib import Path
from urllib.parse import urlencode
import secrets
from datetime import date, timedelta
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import CommandError
from django.core.paginator import Paginator
from django.db.models import Max
from django.http import Http404, HttpResponse, HttpResponseNotFound
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from . import models as m
from .cargas import OPCIONALES, TANGO
from .tablas import CATALOGO, TABLAS, Tabla, filtrar, valor, mostrar
from .resumen import limites_mes, meses_disponibles, nombre_mes, pantalla_mes
from .buscador import MAXIMO, buscar, mirar, se_puede_buscar
from .caja_mensual import caja_mes_a_mes
from .extractos import vigentes
from .mes_categorias import FUENTES, cargado_a_mano, meses_con_movimientos, movimientos, pantalla_asientos, pantalla_categorias
from .caja_futura import pantalla_caja
from .y_si import leer, sumar
from .cruce import pantalla_cruce, tiene_cruce
from .cuentas import pantalla_cuentas, tiene_tango
from .stock import hay_productos, pantalla_stock
from .ventas import pantalla_ventas, tiene_ventas
from .excel import exportar
from .historial import consulta_historial, presentar
from .inicio import cinta_publica, pantalla_inicio
from .margenes import pantalla_margenes
from .noticias import para_la_cinta

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from .acceso import para_usuario
from .estado_bajadas import contar_colores, panel_bajadas
from .models import Cliente


@never_cache
@login_required
@require_safe
def estado(request):
    contexto = menu(request)
    # Los archivos y los motivos son nuestros: la gente del cliente tiene su pantalla de Conexiones.
    if not contexto["interno"]:
        return redirect('conexiones', codigo=contexto['cliente'].codigo) if contexto['cliente'] else render(request, 'datos/sin_empresa.html', contexto)
    panel = panel_bajadas(para_usuario(request.user, request).consultar(Cliente))
    colores = contar_colores(panel)
    return render(request, "datos/estado.html", {
        **contexto,
        "panel": panel,
        "total_fuentes": sum(colores.values()),
        "verdes": colores["verde"],
        "amarillos": colores["amarillo"],
        "rojos": colores["rojo"],
    })


BUSQUEDAS = 10


def ultimo_aviso(request):
    """Lo que se acaba de hacer, una sola vez y solo en la empresa donde se hizo: en otra pestaña puede estar abierta otra."""
    hecho = request.session.get('hecho')
    return request.session.pop('hecho') if hecho and hecho.get('codigo') == request.resolver_match.kwargs.get('codigo') else None


def menu(request, cliente=None, actual='conexiones', **otros):
    acceso = para_usuario(request.user, request)
    pantallas = acceso.pantallas()
    if cliente is None and pantallas:
        cliente = pantallas[0][0]
    permitidas = next((p for c, p in pantallas if c == cliente), set())
    clientes = [dict(codigo=c.codigo, nombre=c.nombre, entrada=entrada(c, p)) for c, p in pantallas]
    tango = bool(permitidas) and tiene_tango(cliente)
    from .propuestas import por_decidir  # Usa casi todo lo demás.
    hoy = timezone.localdate()
    return dict(otros, request=request, user=request.user, clientes_menu=clientes, cliente=cliente, actual=actual, pantallas=permitidas,
                interno=acceso.es_interno(), logo=logo_del_cliente(cliente) if permitidas else '', hoy=hoy,
                cinta=cinta_publica(cliente, hoy) if permitidas else [], noticias=para_la_cinta(timezone.now()), entrada=entrada(cliente, permitidas) if permitidas else '',
                menu_ventas='ventas' in permitidas and tiene_ventas(cliente),
                menu_facturas='facturas' in permitidas and m.Emisor.objects.filter(cliente=cliente).exists(),  # Quien factura en su sistema no la ve.
                por_aprobar=len(por_decidir(cliente, hoy)) if 'pagos' in permitidas else 0,
                con_tango=tango, con_cruce=bool(permitidas) and tiene_cruce(cliente),
                menu_stock=bool(permitidas) and (not tango or hay_productos(cliente)))


def logo_del_cliente(cliente):
    """El logo se guarda en esta máquina y no en el repositorio, que es público. Viaja adentro de la página: así no hace falta otra dirección que cuidar."""
    carpeta = settings.LOGOS_CLIENTES
    archivo = Path(carpeta) / f'{cliente.codigo}.png' if carpeta else None
    return 'data:image/png;base64,' + b64encode(archivo.read_bytes()).decode() if archivo and archivo.is_file() else ''


def entrada(cliente, permitidas):
    """La primera pantalla de cada persona. Quien no ve Inicio entra por lo que su cliente usa."""
    return 'inicio' if 'inicio' in permitidas else 'pagos' if 'pagos' in permitidas else 'cuentas' if tiene_tango(cliente) else 'stock'


def a_la_vista(contexto):
    """Lo que no todos usan (Tango, bancos, cierres de caja) solo se ofrece al cliente que lo tiene."""
    hay = set(m.Carga.todos.filter(cliente=contexto['cliente'], solapa__in=OPCIONALES).values_list('solapa', flat=True).distinct())
    if hay & TANGO.keys():
        hay |= TANGO.keys()
    return [t for t in CATALOGO if t.propio.get('solapa') not in OPCIONALES - hay]


def con_cliente(buscar_cliente, metodo=require_safe):
    def preparar(vista):
        @never_cache
        @login_required
        @metodo
        @wraps(vista)
        def atender(request, codigo, **kwargs):
            acceso = para_usuario(request.user, request)
            try:
                return vista(request, buscar_cliente(acceso, codigo), acceso, **kwargs)
            except Http404:
                # La respuesta también pasa por never_cache cuando se rechaza el acceso.
                return HttpResponseNotFound('No se encontró la página.')
        return atender
    return preparar


# Solo el equipo de finauto. Las demás pantallas las ve también la gente del cliente, según su rol.
def del_equipo(acceso, codigo):
    return acceso.consulta_interna(Cliente, codigo).get()


interna = con_cliente(del_equipo)


def pantalla(nombre):
    return con_cliente(lambda acceso, codigo: acceso.cliente_en_pantalla(codigo, nombre))


def anotar(acceso, cliente, modelo, filas, accion='consulta', tabla='', filtros=()):
    acceso._registrar(accion, modelo, cliente_id=cliente.pk, filas=filas,
                     detalle={'tabla': tabla, 'filtros': list(filtros)})


def filtros_usados(request):
    return [k for k in ('texto', 'desde', 'hasta', 'opcion', 'tabla', 'registro') if parametros(request).get(k)]


def parametros(request):
    """Los filtros de la dirección, con lo que se escribió para buscar. Eso no viaja en la dirección: ahí quedaría en el historial del navegador."""
    datos = request.GET.copy()
    if 'b' in datos:
        datos['texto'] = request.session.get('busquedas', {}).get(datos['b'], '')
    return datos


def busqueda_vencida(request):
    """Sin lo que se había escrito, la tabla saldría entera como si fuera el resultado."""
    return 'b' in request.GET and not request.session.get('busquedas', {}).get(request.GET['b'])


def recordar(request, texto):
    """Guarda lo que se buscó en la sesión y devuelve con qué palabra encontrarlo. Alcanza con las últimas: se borran al salir."""
    clave = secrets.token_hex(4)
    guardadas = list(request.session.get('busquedas', {}).items())[1 - BUSQUEDAS:]
    request.session['busquedas'] = dict(guardadas, **{clave: texto[:MAXIMO + 1]})
    return clave


@never_cache
@login_required
@require_safe
def portada(request):
    contexto = menu(request)
    cliente = contexto['cliente']
    if cliente:
        anotar(para_usuario(request.user, request), cliente, Cliente, 0)
        return redirect(contexto['entrada'], codigo=cliente.codigo)
    return redirect('estado')


@pantalla('inicio')
def inicio(request, cliente, acceso):
    contexto = menu(request, cliente, 'inicio')
    contexto |= pantalla_inicio(cliente, contexto['interno'])
    anotar(acceso, cliente, Cliente, len(contexto['avisos']))
    return render(request, 'datos/inicio.html', contexto)


@pantalla('caja')
def caja(request, cliente, acceso):
    return ver_caja(request, cliente, acceso, request.GET)


def ver_caja(request, cliente, acceso, datos, **extra):
    armados = prueba_armada(request, cliente, datos.get('p', ''))
    contexto = dict(menu(request, cliente, 'caja'), **pantalla_caja(cliente, datos.getlist('si'), armados or ()), **extra)
    contexto['prueba'] = datos.get('p', '') if armados else ''
    contexto['vencida'] = 'p' in datos and armados is None
    anotar(acceso, cliente, Cliente, len(contexto.get('detalle', [])))
    return render(request, 'datos/caja.html', contexto)


def prueba_armada(request, cliente, p):
    """Los cambios de un «¿Y si…?». Viven en la sesión de quien los armó: en la dirección solo va con qué palabra encontrarlos. None si ya no están."""
    guardada = request.session.get('pruebas_caja', {}).get(p)
    return guardada['cambios'] if guardada and guardada['cliente'] == cliente.codigo else None


def probar_caja(request, cliente, acceso):
    """Suma o saca un cambio y vuelve a Cash flow. No toca ningún dato."""
    p, fijas = request.POST.get('p', ''), [('si', c) for c in request.POST.getlist('si')]
    cambios = prueba_armada(request, cliente, p)
    if p and cambios is None:
        # Seguir sin los cambios de antes daría otro número sin que se note: la pantalla avisa que hay que armarla de nuevo.
        return redirect(reverse('caja', args=[cliente.codigo]) + '?' + urlencode([*fijas, ('p', p)]))
    cambios = cambios or []
    sacar = request.POST.get('sacar', '')
    if sacar:
        cambios = [c for n, c in enumerate(cambios) if str(n) != sacar]
    else:
        esta = pantalla_caja(cliente, armados=cambios)
        if 'error' in esta:
            return redirect('caja', codigo=cliente.codigo)
        try:
            # Los que ya no corresponden no se ven: tampoco cuentan para el máximo.
            cambios = sumar([c['cambio'] for c in esta['cambios']], leer(request.POST, esta['cobros'], esta['a_pagar'], esta['hoy'], esta['hasta']))
        except ValidationError as error:
            return ver_caja(request, cliente, acceso, request.POST, error_prueba=error.messages[0], puesto=request.POST)
    filtros = fijas
    if cambios:
        p = secrets.token_hex(4)
        guardadas = list(request.session.get('pruebas_caja', {}).items())[1 - BUSQUEDAS:]
        request.session['pruebas_caja'] = dict(guardadas, **{p: dict(cliente=cliente.codigo, cambios=cambios)})
        filtros.append(('p', p))
    return redirect(reverse('caja', args=[cliente.codigo]) + ('?' + urlencode(filtros) if filtros else ''))


probar_caja = con_cliente(lambda acceso, codigo: acceso.cliente_en_pantalla(codigo, 'caja'), require_POST)(probar_caja)


@pantalla('cuentas')
def cuentas(request, cliente, acceso):
    contexto = dict(menu(request, cliente, 'cuentas'), **pantalla_cuentas(cliente, request.GET.get('empresa', '')))
    anotar(acceso, cliente, Cliente, contexto.get('filas', 0))
    return render(request, 'datos/cuentas.html', contexto)


@pantalla('cruce')
def cruce(request, cliente, acceso):
    contexto = dict(menu(request, cliente, 'cruce'), **pantalla_cruce(cliente, request.GET.get('mes', '')))
    anotar(acceso, cliente, Cliente, contexto['falta']['cantidad'] + contexto['de_mas']['cantidad'] if 'falta' in contexto else 0)
    return render(request, 'datos/cruce.html', contexto)


@pantalla('stock')
def stock(request, cliente, acceso):
    contexto = menu(request, cliente, 'stock')
    contexto.update(pantalla_stock(cliente, request.GET.get('ver', ''), request.GET.get('plazo', ''), con_caja='caja' in contexto['pantallas']))
    anotar(acceso, cliente, Cliente, len(contexto.get('filas', [])))
    return render(request, 'datos/stock.html', contexto)


@pantalla('mes')
def margenes(request, cliente, acceso):
    if not hay_productos(cliente):
        raise Http404
    contexto = dict(menu(request, cliente, 'stock'), **pantalla_margenes(cliente, request.GET.get('dias', ''), request.GET.get('sube', '')))
    anotar(acceso, cliente, m.Venta, len(contexto.get('filas', [])))
    return render(request, 'datos/margenes.html', contexto)


@pantalla('ventas')
def ventas(request, cliente, acceso):
    contexto = dict(menu(request, cliente, 'ventas'), con_liquidaciones=m.Venta.objects.filter(cliente=cliente, canal=m.Venta.Canal.ML, moneda='ARS').exists(), **pantalla_ventas(cliente, request.GET))
    anotar(acceso, cliente, m.Venta, contexto.get('leidas', 0))
    return render(request, 'datos/ventas.html', contexto)


@pantalla('mes')
def mes(request, cliente, acceso):
    contexto = menu(request, cliente, 'mes')
    hoy = timezone.localdate()
    # Quien trae bancos y cajas clasificados ve el mes por categorías. Lo de ventas online aparece solo si alguna vez vendió así.
    movs = movimientos(cliente, hoy)
    a_mano = cargado_a_mano(cliente, date.min, hoy + timedelta(days=1))
    con_movs = meses_con_movimientos(movs, a_mano)
    online = not con_movs or m.Venta.objects.filter(cliente=cliente).exists()
    if online and con_movs and not m.Carga.objects.filter(cliente=cliente, solapa__in=FUENTES).exists():
        con_movs = []  # Un extracto suelto no es todo el mes: sus otras cuentas entran por otro lado.
    meses, ultimo = meses_disponibles(cliente) if online else (con_movs, meses_con_movimientos(movs)[0])
    # Un mes que por ahora solo tiene gastos cargados también se puede ver.
    meses = sorted({*meses, *con_movs, *(x for v in a_mano if (x := f"{v['fecha']:%Y-%m}") > (meses[-1] if meses else ''))}, reverse=True)
    elegido = request.GET.get('mes') or ultimo or next(iter(meses), None)
    contexto.update(meses=[(m, nombre_mes(m)) for m in meses], mes=elegido, nombre_mes=nombre_mes(elegido))
    try:
        if elegido:
            limites_mes(elegido)
            # Las flechas saltan los meses vacíos: llevan al mes con datos más cercano de cada lado.
            contexto.update(anterior=max((m for m in meses if m < elegido), default=''),
                            siguiente=min((m for m in meses if m > elegido), default=''))
            if elegido not in meses:
                contexto['error'] = 'No hay datos para ese mes.'
            else:
                if elegido in con_movs:
                    contexto['categorias'] = pantalla_categorias(cliente, elegido, hoy, movs, a_mano)
                    contexto['en_curso'] = contexto['categorias']['en_curso']
                if online:
                    contexto.update(pantalla_mes(cliente, elegido), caja_meses=caja_mes_a_mes(cliente, elegido, meses))
                    if 'categorias' not in contexto:
                        contexto['por_categoria'] = pantalla_asientos(cliente, elegido, hoy)
        else:
            tiene_otros = any(t.modelo.objects.filter(cliente=cliente, **t.propio).exists() for t in CATALOGO)
            contexto['error'] = ('Todavía no hay datos con fecha para elegir un mes. Lo cargado está en Tablas.' if tiene_otros
                                 else 'Este cliente todavía no tiene datos')
    except CommandError as error:
        contexto['error'] = str(error)
    anotar(acceso, cliente, Cliente, len(contexto.get('indicadores', [])) + len(contexto.get('categorias', {}).get('detalle', [])))
    return render(request, 'datos/mes.html', contexto)


def nueva_busqueda(request, cliente, acceso):
    """Recibe lo escrito en cualquiera de los formularios y lleva a la pantalla que lo muestra."""
    texto, tabla = request.POST.get('texto', '').strip(), request.POST.get('tabla', '')
    if tabla and tabla not in TABLAS:
        raise Http404
    filtros = {k: request.POST[k] for k in ('desde', 'hasta', 'opcion') if tabla and request.POST.get(k)}
    if texto:
        filtros['b'] = recordar(request, texto)
    destino = reverse('tabla', args=[cliente.codigo, tabla]) if tabla else reverse('buscar', args=[cliente.codigo])
    return redirect(destino + ('?' + urlencode(filtros) if filtros else ''))


nueva_busqueda = con_cliente(del_equipo, require_POST)(nueva_busqueda)


@interna
def buscador(request, cliente, acceso):
    contexto, texto = menu(request, cliente, 'buscar'), ' '.join(parametros(request).get('texto', '').split())
    error = mirar(texto) if texto else 'Esa búsqueda ya venció. Escribila de nuevo.' if busqueda_vencida(request) else ''
    grupos = buscar(acceso, cliente.codigo, a_la_vista(contexto), texto) if texto and not error else []
    total = sum(g['cantidad'] for g in grupos)
    anotar(acceso, cliente, Cliente, total, filtros=filtros_usados(request))
    return render(request, 'datos/buscar.html', dict(contexto, texto=texto[:MAXIMO], error=error, grupos=grupos, total=mostrar(total, 'n'),
        para_la_tabla=urlencode({'b': recordar(request, texto) if 'b' not in request.GET else request.GET['b']}) if grupos else ''))


@interna
def tablas(request, cliente, acceso):
    filas, contexto = [], menu(request, cliente, 'tablas')
    for t in a_la_vista(contexto):
        q = t.consulta(acceso, cliente.codigo)
        filas.append(dict(tabla=t, cantidad=mostrar(q.count(), 'n'), ultimo=q.aggregate(ultimo=Max(t.fecha))['ultimo'] if t.fecha else None))
    anotar(acceso, cliente, Cliente, len(filas))
    return render(request, 'datos/tablas.html', dict(contexto, tablas=filas))


@interna
def tabla(request, cliente, acceso, tabla, excel=False):
    if tabla not in TABLAS:
        acceso._registrar('consulta_rechazada', Cliente, independiente=True)
        raise Http404
    t = TABLAS[tabla]
    q = t.consulta(acceso, cliente.codigo)
    # El filtro usa el valor guardado y muestra su nombre en criollo.
    nombres = dict(t.modelo._meta.get_field(t.lista).choices or ()) if t.lista and '__' not in t.lista else {}
    opciones = [(o, nombres.get(o, o)) for o in q.order_by(t.lista).values_list(t.lista, flat=True).distinct()] if t.lista else []
    error = ''
    try:
        if busqueda_vencida(request):
            raise ValueError('Esa búsqueda ya venció. Escribila de nuevo.')
        q = filtrar(q, t, parametros(request))
        if excel:
            contenido = exportar(t, q)
            anotar(acceso, cliente, t.modelo, q.count(), 'descarga', tabla, filtros_usados(request))
            respuesta = HttpResponse(contenido, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            respuesta['Content-Disposition'] = f'attachment; filename="{cliente.codigo}-{tabla}-{timezone.localdate().isoformat()}.xlsx"'
            return respuesta
    except ValueError as e:
        error = str(e)
        q = q.none()
    pagina = Paginator(q, 50).get_page(request.GET.get('pagina'))
    filas = []
    for r in pagina:
        filas.append(dict(valores=[('—' if dato is None else mostrar(dato, tipo), tipo) for dato, tipo in
                ((valor(r, c, tipo), tipo) for c, _, tipo in t.columnas)],
            registro=r.venta_id if t.modelo is m.VentaItem else r.pk,
            historial='ventas' if t.modelo is m.VentaItem else tabla))
    de_la_direccion = request.GET.copy()
    de_la_direccion.pop('pagina', None)
    anotar(acceso, cliente, t.modelo, len(filas), tabla=tabla, filtros=filtros_usados(request))
    return render(request, 'datos/tabla.html', dict(menu(request, cliente, 'tablas'), tabla=t, con_extractos=t.propio.get('solapa') in ('Banco_saldos', 'Banco_movimientos') and vigentes(cliente).exists(),
        filas=filas, pagina=pagina, total=mostrar(pagina.paginator.count, 'n'), parametros=de_la_direccion.urlencode(), texto=parametros(request).get('texto', ''), con_busqueda=se_puede_buscar(t), error=error, opciones=opciones, etiqueta_lista={'cuenta__identificador': 'cuenta', 'canal': 'canal', 'tipo': 'tipo'}.get(t.lista, 'opción')))


@interna
def historial(request, cliente, acceso):
    error = ''
    try:
        q = consulta_historial(acceso, cliente.codigo, request.GET)
        t = Tabla('historial', 'Historial', '', m.Cambio, [('momento', 'Fecha', 'h')], 'momento')
        q = filtrar(q, t, request.GET)
    except ValueError as e:
        error = str(e)
        q = acceso.consulta_interna(m.Cambio, cliente.codigo).none()
    pagina = Paginator(q, 50).get_page(request.GET.get('pagina'))
    cambios = presentar(list(pagina), acceso, cliente.codigo)
    parametros = request.GET.copy()
    parametros.pop('pagina', None)
    anotar(acceso, cliente, m.Cambio, len(cambios), filtros=filtros_usados(request))
    contexto = menu(request, cliente, 'historial')
    return render(request, 'datos/historial.html', dict(contexto,
        cambios=cambios, pagina=pagina, total=mostrar(pagina.paginator.count, 'n'), parametros=parametros.urlencode(), error=error, tablas=a_la_vista(contexto)))
