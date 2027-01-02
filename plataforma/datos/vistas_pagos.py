"""«Por pagar» y «Por cobrar»: ver todo lo pendiente, marcarlo y cargar comprobantes. Son la misma pantalla con otros textos (`PAGOS` y `COBROS`)."""
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID, uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.text import slugify
from django.views.decorators.http import require_http_methods

from . import models as m
from .cargas import TANGO
from .correo import Bandeja, buzon_de, en_espera, leer
from .cuentas import motivo
from .gestion import CHEQUE, COBROS, COMPROBANTE, COBRO, DE_COBRO, OTRA, PAGOS, SIN_CAJA, Gestion, adjuntos, buscar, comprobantes, cuentas_de_pago, en_el_saldo, es_cobro, la_cuenta, lado, por_cobrar, por_pagar, vinculos, visto
from .inicio import dia_corto, sumar
from .lectura import proponer
from .tablas import mostrar
from .vistas import anotar, con_cliente, menu, pantalla, ultimo_aviso

A_LA_VISTA = 10
DIAS_HECHOS = 90
CLASES = ('Proveedores', 'Cheques propios', 'Contenedores', 'Préstamos', 'Impuestos', 'Facturas', 'Cheques', 'Mercado Pago', 'Cargado a mano')


def pantalla_que_guarda(nombre):
    return con_cliente(lambda acceso, codigo: acceso.cliente_en_pantalla(codigo, nombre), require_http_methods(['GET', 'HEAD', 'POST']))


def texto(importe, moneda):
    return mostrar(importe, 'n', moneda)


def presentar(f, hoy):
    chips = []
    if f['previsto']:
        chips.append((f"Pasado al {dia_corto(f['previsto'])}", ''))
    if f['importe'] != f['figura']:
        chips.append((f"Queda de {texto(f['figura'], f['moneda'])}", ''))
    if f.get('pagado'):
        chips.append((f"Ya está marcado como {lado(f['origen'])['hecho'].lower()}", 'verde'))
    if f.get('debito'):
        seguro = f['debito'].get('seguro')
        chips.append((f"{'El banco lo debitó' if seguro else 'Parece pagado'} el {dia_corto(f['debito']['fecha'])}", 'verde' if seguro else 'ambar'))
    if f.get('socios'):
        chips.append(('Lo pagan los socios', ''))
    dias = (f['cuando'] - hoy).days if f['cuando'] else None
    return dict(f, texto=texto(f['importe'], f['moneda']), chips=chips, dias=dias, falta=falta(dias))


def falta(dias):
    if dias is None:
        return ''
    if -1 <= dias <= 1:
        return ('ayer', 'hoy', 'mañana')[dias + 1]
    cuanto = f'{abs(dias)} días' if abs(dias) < 365 else 'un año' if abs(dias) < 730 else f'{abs(dias) // 365} años'
    return f'hace {cuanto}' if dias < 0 else f'en {cuanto}'


def redondos(filas):
    """Los totales de arriba, sin centavos: el importe exacto está en cada pago y al pasar el mouse."""
    enteros = [dict(f, importe=f['importe'].quantize(Decimal(1), ROUND_HALF_UP)) for f in sumas(filas)]
    return [dict(s, corto=e['corto'].removesuffix(',00')) for s, e in zip(sumar(filas), sumar(enteros))]


def sumas(filas):
    totales = defaultdict(Decimal)
    for f in filas:
        totales[f['moneda']] += f['importe']
    return [dict(moneda=moneda, importe=v) for moneda, v in totales.items()]


def secciones(filas, hoy):
    """Por urgencia. Lo que está lejos queda cerrado."""
    dias = lambda f: (f['cuando'] - hoy).days if f['cuando'] else None
    lista, aparte = [], [f for f in filas if f.get('aparte')]
    filas = [f for f in filas if not f.get('aparte')]
    for nombre, sirve, abierta in (('Vencido', lambda d: d is not None and d < 0, True), ('Próximos 7 días', lambda d: d is not None and 0 <= d <= 7, True),
                                   ('De 8 a 30 días', lambda d: d is not None and 8 <= d <= 30, True), ('Más adelante', lambda d: d is not None and d > 30, False), ('Sin fecha', lambda d: d is None, True)):
        suyas = [f for f in filas if sirve(dias(f))]
        if nombre == 'Vencido':
            suyas = suyas[::-1]  # Primero lo que venció recién: es lo que se está por pagar.
        if suyas:
            lista.append(seccion(nombre, suyas, hoy, abierta=abierta, rojo=nombre == 'Vencido'))
    return lista + ([seccion('Cheques para revisar', aparte[::-1], hoy, abierta=True)] if aparte else [])


def seccion(nombre, filas, hoy, **otros):
    return dict(otros, nombre=nombre, cantidad=len(filas), sumas=redondos(filas), filas=[presentar(f, hoy) for f in filas[:A_LA_VISTA]], resto=[presentar(f, hoy) for f in filas[A_LA_VISTA:]])


def hechos(cliente, hoy, cobro=False):
    """Lo marcado como pagado o cobrado, y qué falta para que quede asentado en los otros lados."""
    marcas = m.Marca.objects.filter(cliente=cliente, tipo=m.Marca.Tipo.PAGO, repetida=False, deshecha_en=None, creado__gte=timezone.now() - timedelta(days=DIAS_HECHOS)).select_related('creado_por').order_by('-dia', '-pk')
    marcas = list(marcas.filter(origen__in=DE_COBRO) if cobro else marcas.exclude(origen__in=DE_COBRO))
    if not marcas:
        return []
    cuentas = cuentas_de_pago(cliente, hoy)
    # Un cheque ya depositado sigue en la lista de Tango, con otro estado.
    siguen = {(s, c): Decimal(d.get('pendiente') or d.get('importe') or 0) for s, c, d in m.Carga.objects.filter(cliente=cliente, solapa__in=TANGO, clave__in=[x.clave for x in marcas]).values_list('solapa', 'clave', 'datos')
              if motivo(s, d, 0, False) != 'otro_estado'}
    archivos = set(adjuntos(cliente).values_list('origen', 'clave'))
    lista = []
    for x in marcas:
        cuenta, chips = la_cuenta(cuentas, x.cuenta), []
        if x.cuenta not in SIN_CAJA:
            chips.append(('Ya está en el saldo', 'verde') if en_el_saldo(x, cuentas, hoy) else ('Falta verlo en el banco', ''))
        if (x.origen, x.clave) in siguen and siguen[x.origen, x.clave] >= x.figuraba:
            chips.append(('Falta cargarlo en Tango', 'ambar'))
        lista.append(dict(pk=x.pk, origen=x.origen, clave=x.clave, quien=x.quien, concepto=x.concepto, dia=x.dia, texto=texto(x.importe, x.moneda), pesos=texto(x.pesos, 'ARS') if x.pesos else '', chips=chips,
                          cuenta=nombrar(x.cuenta, cuentas), por=x.creado_por, archivos=(x.origen, x.clave) in archivos))
    return lista


def nombrar(clave, cuentas):
    cuenta = la_cuenta(cuentas, clave)
    return {OTRA: 'Otra cuenta', CHEQUE: 'Cheque'}.get(clave) or (cuenta['nombre'] if cuenta else clave[4:])


def avisar(request, texto_, marca=None):
    request.session['hecho'] = dict(codigo=request.resolver_match.kwargs['codigo'], texto=texto_, marca=marca and dict(pk=marca.pk, origen=marca.origen, clave=marca.clave))


def base(request, cliente, acceso, t):
    llegadas = en_espera(cliente).count() if settings.FINAUTO_MAIL_FACTURAS and not t['cobro'] else 0
    por_mail = settings.FINAUTO_MAIL_FACTURAS and not t['cobro'] and (llegadas or acceso.puede_guardar(m.Buzon, cliente) or buzon_de(cliente))
    return dict(menu(request, cliente, t['lista']), t=t, hecho=ultimo_aviso(request), puede=acceso.puede_guardar(m.Marca, cliente), por_mail=dict(cuantas=llegadas) if por_mail else None)


@pantalla('pagos')
def pagos(request, cliente, acceso):
    return pendiente(request, cliente, acceso, PAGOS)


@pantalla('cobros')
def cobros(request, cliente, acceso):
    return pendiente(request, cliente, acceso, COBROS)


def pendiente(request, cliente, acceso, t):
    hoy, contexto = timezone.localdate(), base(request, cliente, acceso, t)
    if request.GET.get('ver') == t['hecho'].lower():
        lista = hechos(cliente, hoy, t['cobro'])
        anotar(acceso, cliente, m.Marca, len(lista))
        return render(request, 'datos/pagos_hechos.html', dict(contexto, hechos=lista, dias=DIAS_HECHOS))
    todas = (por_cobrar if t['cobro'] else por_pagar)(cliente, hoy)
    # Los filtros que se ofrecen son los que tienen algo.
    clases = [(slugify(c), c) for c in CLASES if any(f['clase'] == c for f in todas)] + [('parecen', 'Ya debitados' if all(f['debito'].get('seguro') for f in todas if f.get('debito')) else 'Parecen pagados')] * any(f.get('debito') for f in todas)
    clase = request.GET.get('clase', '')
    clase = clase if clase in dict(clases) else ''
    filas = [f for f in todas if not clase or (f.get('debito') if clase == 'parecen' else slugify(f['clase']) == clase)]
    suman = [f for f in filas if not f.get('aparte')]
    con_fecha = [f for f in suman if f['cuando']]
    numeros = [(nombre, redondos(suyas), len(suyas), malo) for nombre, suyas, malo in (
        ('Vencido', [f for f in con_fecha if f['cuando'] < hoy], True), ('Próximos 7 días', [f for f in con_fecha if 0 <= (f['cuando'] - hoy).days <= 7], False),
        ('Próximos 30 días', [f for f in con_fecha if 0 <= (f['cuando'] - hoy).days <= 30], False), ('Total', suman, False))]
    anotar(acceso, cliente, m.Comprobante, len(filas))
    return render(request, 'datos/pagos.html', dict(contexto, secciones=secciones(filas, hoy), numeros=numeros, clases=clases if len(clases) > 1 else [], clase=clase, cantidad=len(filas), buscar=request.GET.get('buscar', '')[:120], buscador=bool(request.GET.get('buscar')) or len(filas) > A_LA_VISTA))


def armar_ficha(cliente, acceso, gestion, origen, clave):
    """Todo lo de un pago: qué es, qué se marcó y sus archivos. Sirve también para lo que ya está pagado."""
    hoy = gestion.hoy
    fila = buscar(cliente, hoy, origen, clave)
    claves = [(x['origen'], x['clave']) for x in (fila, *fila['gemelos'])] if fila else [(origen, clave)]
    if fila is None:  # Ya pagado: lo marcado o el archivo pueden estar en el comprobante que era lo mismo.
        parejas = [((COBRO if es_cobro(origen) else COMPROBANTE, str(pk)), f['pago']) for pk, f in vinculos(cliente, es_cobro(origen)).items()]
        claves += [otro for par in parejas for uno, otro in (par, par[::-1]) if uno == (origen, clave)]
    suyas = [x for o, c in claves for x in m.Marca.objects.filter(cliente=cliente, origen=o, clave=c, deshecha_en=None).select_related('creado_por').order_by('pk')]
    vistas, marcas = set(), []
    for x in sorted(suyas, key=lambda x: x.pk):
        if x.grupo not in vistas:
            vistas.add(x.grupo)
            marcas.append(x)
    propio = comprobantes(cliente, es_cobro(origen)).filter(pk=clave).first() if origen in (COMPROBANTE, COBRO) and clave.isdigit() else None
    if fila is None and not marcas and propio is None:
        return None
    cuentas = cuentas_de_pago(cliente, hoy)
    que = fila or (dict(quien=marcas[-1].quien, concepto=marcas[-1].concepto, fecha=marcas[-1].vencia, moneda=marcas[-1].moneda) if marcas else dict(quien=propio.quien, concepto=propio.concepto, fecha=propio.vence, moneda=propio.moneda))
    dias_pago = [x.dia for x in marcas if x.tipo == m.Marca.Tipo.PAGO]
    return dict(fila=fila and presentar(fila, hoy), que=que, origen=origen, clave=clave, puede=acceso.puede_guardar(m.Marca, cliente),
        importe=mostrar(fila['importe'], 'n') if fila else '', queda=str(fila['importe']) if fila else '', visto=visto(fila) if fila else '', sugerido=(fila['debito']['fecha'] if fila and fila.get('debito') else hoy), cuentas=[(k, c['nombre']) for k, c in cuentas.items() if que['moneda'] != 'ARS' or c['moneda'] == 'ARS'],
        en_dolares=que['moneda'] != 'ARS', es_cheque=bool(fila and fila.get('cheque')), manana=hoy + timedelta(days=1), hasta=max(dias_pago, default=None), cerrado=fila is None and not dias_pago,
        marcas=[dict(pk=x.pk, pago=x.tipo == m.Marca.Tipo.PAGO, dia=x.dia, texto=texto(x.importe, x.moneda) if x.importe else '', pesos=texto(x.pesos, 'ARS') if x.pesos else '', por=x.creado_por, cuenta=nombrar(x.cuenta, cuentas)) for x in marcas],
        archivos=[a for o, c in claves for a in adjuntos(cliente).filter(origen=o, clave=c).order_by('pk')],
        corregir=next((c for o, c in claves if o in (COMPROBANTE, COBRO) and gestion.propio(c, es_cobro(origen))), None))


@pantalla_que_guarda('pagos')
def pago(request, cliente, acceso, origen, clave):
    gestion, error = Gestion(acceso, cliente), ''
    ficha = armar_ficha(cliente, acceso, gestion, origen, clave)
    if ficha is None:
        raise Http404
    clase = request.POST.get('clase') or request.GET.get('clase', '')
    if request.method == 'POST':
        try:
            return hacer(request, cliente, gestion, ficha, origen, clave, clase)
        except ValidationError as e:
            error = e.messages[0]
            ficha = armar_ficha(cliente, acceso, gestion, origen, clave) or ficha
    accion = request.POST.get('accion') or request.GET.get('hacer', '')
    anotar(acceso, cliente, m.Marca, 1)
    return render(request, 'datos/pago.html', dict(base(request, cliente, acceso, lado(origen)), **ficha, error=error, hacer=accion if accion in ('pagar', 'pasar') else '', clase=clase, puesto=request.POST), status=400 if error else 200)


def hacer(request, cliente, gestion, ficha, origen, clave, clase):
    accion, quien, t = request.POST.get('accion'), ficha['que']['quien'], lado(origen)
    volver = reverse(t['lista'], args=[cliente.codigo]) + (f'?clase={slugify(clase)}' if clase else '')
    aca = reverse('pago', args=[cliente.codigo, origen, clave])
    if accion == 'pagar':
        marca = gestion.pagar(origen, clave, request.POST)
        parcial = marca.importe < marca.quedaba
        avisar(request, f"{t['uno'].capitalize() + ' parcial de' if parcial else t['hecho'] + ':'} {quien}, {texto(marca.importe, marca.moneda)}." + f" {t['cheque']}" * getattr(marca, 'falta_cheque', False), marca)
    elif accion == 'pasar':
        marca = gestion.pasar(origen, clave, request.POST)
        avisar(request, f'{quien} pasó al {dia_corto(marca.dia)}.', marca)
    elif accion == 'deshacer':
        gestion.deshacer(request.POST.get('marca') if (request.POST.get('marca') or '').isdigit() else 0)
        avisar(request, f'Deshecho: {quien} volvió a como estaba.')
        volver = volver if request.POST.get('desde') != 'hecho' else reverse(t['lista'], args=[cliente.codigo]) + f"?ver={t['hecho'].lower()}"
    elif accion == 'adjuntar':
        if 'archivo' not in request.FILES:
            raise ValidationError('Elegí un archivo.')
        gestion.adjuntar(request.FILES['archivo'], origen, clave)
        avisar(request, 'Archivo adjuntado.')
        volver = aca
    elif accion == 'soltar':
        gestion.soltar(request.POST.get('archivo') if (request.POST.get('archivo') or '').isdigit() else 0)
        avisar(request, 'Archivo quitado.')
        volver = aca
    elif accion == 'quitar':
        gestion.quitar(ficha['corregir'], t['cobro'])
        avisar(request, f'Se quitó el comprobante de {quien}.')
    else:
        raise ValidationError('No se entendió qué hacer.')
    return redirect(volver)


@pantalla_que_guarda('pagos')
def cargar(request, cliente, acceso, clave=None):
    return formulario(request, cliente, acceso, clave, PAGOS)


@pantalla_que_guarda('cobros')
def cargar_cobro(request, cliente, acceso, clave=None):
    return formulario(request, cliente, acceso, clave, COBROS)


def formulario(request, cliente, acceso, clave, t):
    gestion = Gestion(acceso, cliente)
    if not acceso.puede_guardar(m.Comprobante, cliente):
        raise PermissionDenied
    propio = gestion.propio(clave, t['cobro']) if clave else None
    if clave and propio is None:
        raise Http404
    bandeja, mail = Bandeja(acceso, cliente), None  # Si la factura llegó por mail, el archivo ya está: sale de la bandeja.
    if not clave and (pedida := request.POST.get('mail') or request.GET.get('mail')) and 'archivo' not in request.FILES:
        mail = bandeja.una(pedida)
        if mail is None and not gestion.cargado(leer_envio(request.POST.get('envio'))):
            avisar(request, 'Alguien ya resolvió esa factura.')
            return redirect('por_mail', codigo=cliente.codigo)
    hoy, error, aviso, cruzada, iguales, repetido, borrador, antes = gestion.hoy, '', None, False, [], None, None, None
    puesto = request.POST.dict() if request.method == 'POST' else dict(quien=propio.quien, concepto=propio.concepto, importe=mostrar(propio.importe, 'n'), moneda=propio.moneda, fecha=propio.fecha.isoformat(),
        vence=propio.vence.isoformat(), cheque=propio.tipo in (propio.Tipo.CHEQUE, propio.Tipo.PROPIO)) if propio else dict(moneda='ARS', fecha=hoy.isoformat(), vence='', dia=hoy.isoformat())
    if request.method == 'POST':
        try:
            borrador = gestion.borrador(puesto.get('borrador')) or mail and bandeja.borrador_de(leer(mail))
            if 'archivo' in request.FILES:
                antes, borrador = borrador, gestion.adjuntar(request.FILES['archivo'])
            if puesto.get('leer') and borrador and not clave:
                # Se acaba de elegir el archivo: se completa con lo que dice y se muestra. No se carga nada.
                aviso, cruzada = completar(cliente, puesto, borrador, antes, t['cobro'], hoy, puesto['leer'] == 'pasar')
            elif puesto.get('es') and '/' in puesto['es']:
                return adjuntar_a(request, cliente, gestion, borrador, *puesto['es'].split('/', 1), mail and bandeja, mail)
            else:
                respuesta, iguales, repetido = guardar(request, cliente, gestion, borrador, puesto, clave, t, mail and bandeja, mail)
                if respuesta:
                    return respuesta
        except ValidationError as e:
            error = e.messages[0]
    elif mail:
        aviso, cruzada = completar(cliente, puesto, leer(mail), None, t['cobro'], hoy)
    puesto['envio'] = leer_envio(puesto.get('envio')) or uuid4()
    cuentas = cuentas_de_pago(cliente, hoy)
    todas = [f for f in (por_cobrar if t['cobro'] else por_pagar)(cliente, hoy) if f['clase'] != 'Mercado Pago']
    return render(request, 'datos/cargar.html', dict(base(request, cliente, acceso, t), puesto=puesto, mail=mail, error=error, aviso=aviso, cruzada=cruzada and (PAGOS if t['cobro'] else COBROS), leyo=aviso is not None, falta=next((c for c in ('quien', 'importe', 'vence') if not puesto.get(c)), ''), borrador=borrador, corrige=clave, hoy=hoy, iguales=[presentar(f, hoy) for f in iguales],
        repetido=repetido and (repetido.origen, repetido.clave), cuentas=[(k, c['nombre'], c['moneda']) for k, c in cuentas.items()], nombres=sorted({f['quien'] for f in todas} | set(comprobantes(cliente, t['cobro']).values_list('quien', flat=True)))),
        status=400 if error else 200)


def completar(cliente, puesto, borrador, antes, cobro, hoy, pasada=False):
    """Pone en el formulario lo que dice el archivo. El nombre y el concepto escritos a mano quedan. Lo que había puesto un archivo anterior se va con él. Si se pasa de Pagos a Cobros o al revés, vale lo que ya se corrigió."""
    datos, aviso, cruzada = proponer(cliente, borrador.leido, cobro)
    previos = proponer(cliente, antes.leido, cobro)[0] if antes else {}
    if antes or pasada:  # Es otra factura: que la anterior estuviera pagada no dice nada de esta.
        puesto.update(pagado='', cuenta='', pesos='', dia=hoy.isoformat())
    for lista in (datos, previos):
        if 'importe' in lista:
            lista['importe'] = mostrar(Decimal(lista['importe']), 'n')
    comun = dict(moneda='ARS', fecha=hoy.isoformat())  # Lo que el formulario trae puesto: nadie lo escribió.
    for campo in ('quien', 'concepto', 'importe', 'moneda', 'fecha', 'vence', 'pagado'):
        escrito = puesto.get(campo, '').strip() and puesto[campo] != comun.get(campo)
        era_de_antes = puesto.get(campo) and puesto[campo] == previos.get(campo)
        if campo in datos and (campo not in ('quien', 'concepto') and not pasada or era_de_antes or not escrito):
            puesto[campo] = datos[campo]
        elif era_de_antes:
            puesto[campo] = comun.get(campo, '')
    return aviso or ('' if datos else 'No se pudo leer. Completalo a mano.'), cruzada


@transaction.atomic
def adjuntar_a(request, cliente, gestion, borrador, origen, clave, bandeja=None, mail=None):
    if buscar(cliente, gestion.hoy, origen, clave) is None and not m.Marca.objects.filter(cliente=cliente, origen=origen, clave=clave, deshecha_en=None).exists():
        raise ValidationError(f"Ese {lado(origen)['uno']} ya no está pendiente.")
    if borrador:
        esta = adjuntos(cliente).filter(origen=origen, clave=clave, sha256=borrador.sha256).exists()
        if not esta:
            gestion.asignar(borrador, origen, clave)
        if mail:
            bandeja.cargada(mail.pk)
        avisar(request, f"Ese archivo ya estaba en este {lado(origen)['uno']}." if esta else f"Archivo adjuntado a este {lado(origen)['uno']}.")
    return redirect('pago', codigo=cliente.codigo, origen=origen, clave=clave)


def leer_envio(texto_):
    try:
        return UUID(texto_ or '')
    except ValueError:
        return None


@transaction.atomic
def guardar(request, cliente, gestion, borrador, puesto, clave, t, bandeja=None, mail=None):
    """Todo de una vez y de a uno por cliente: dos pedidos juntos no pueden pasar los dos el control de repetidos."""
    gestion._trabar()
    envio = None if clave else leer_envio(puesto.get('envio'))
    if gestion.cargado(envio):
        return redirect(t['lista'], codigo=cliente.codigo), [], None
    leido = gestion.leer(puesto, t['cobro'])
    if not puesto.get('igual'):
        iguales, repetido = gestion.parecidos(leido, borrador, clave)
        if iguales or repetido:
            return None, iguales, repetido
    if mail:
        bandeja.cargada(mail.pk)
    return asentar(request, cliente, gestion, leido, borrador, puesto, clave, envio, t), [], None


def asentar(request, cliente, gestion, leido, borrador, puesto, clave, envio, t):
    origen = COBRO if t['cobro'] else COMPROBANTE
    if clave:
        gestion.corregir(clave, leido)
        if borrador:
            gestion.asignar(borrador, origen, clave)
        avisar(request, 'Comprobante corregido.')
        return redirect('pago', codigo=cliente.codigo, origen=origen, clave=clave)
    nuevo, marca = gestion.cargar(leido, borrador, envio), None
    if puesto.get('pagado'):
        marca = gestion.pagar(origen, str(nuevo.pk), dict(puesto, queda=str(nuevo.importe), importe=mostrar(nuevo.importe, 'n')))
    avisar(request, f"{'Cargado y marcado como ' + t['hecho'].lower() if marca else 'Cargado'}: {nuevo.quien}, {texto(nuevo.importe, nuevo.moneda)}.", marca)
    return redirect(t['lista'], codigo=cliente.codigo)


@pantalla('cuentas')  # La tienen todos; el permiso de verdad es el de la pantalla de donde es el archivo.
def adjunto(request, cliente, acceso, pk):
    archivo = m.Adjunto.objects.filter(~Q(clave='') | Q(creado_por=request.user), cliente=cliente, pk=pk, borrado_en=None).first()  # Un borrador lo ve solo quien lo subió.
    if archivo is None:
        raise Http404
    if archivo.clave:
        acceso.cliente_en_pantalla(cliente.codigo, {'Gasto': 'gastos', 'Compra': 'stock', COBRO: 'cobros'}.get(archivo.origen, 'pagos'))
    anotar(acceso, cliente, m.Adjunto, 1, 'descarga')
    # El tipo sale del contenido, no de lo que dijo quien lo subió: el navegador nunca lo abre como una página.
    return HttpResponse(bytes(archivo.contenido), content_type=archivo.tipo, headers={'Content-Disposition': content_disposition_header(False, archivo.nombre)})
