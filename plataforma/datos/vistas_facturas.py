"""«Facturas»: hacerlas, mandarlas a autorizar y verlas para imprimir."""
import re
from datetime import date
from decimal import ROUND_DOWN, Decimal
from uuid import uuid4

import zxingcpp
from django.core.exceptions import PermissionDenied, SuspiciousOperation, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.safestring import mark_safe

from . import arca, models as m
from .acceso import es_del_equipo
from .facturas import A_MONOTRIBUTO, CLASES, CONCEPTOS, CONDICIONES, CREDITO, CUIT, DE_TIPO, DNI, CIRCUITOS, FACTURA, FINAL, IVA, MONOTRIBUTO, PRODUCTOS, RENGLONES, SIN_IVA, Facturador, es_mipyme, falta_cambio, titulo
from .lectura import con_guiones
from .tablas import mostrar
from .vistas import anotar, menu, ultimo_aviso
from .vistas_pagos import avisar, leer_envio, pantalla_que_guarda

TASAS = [(k, f"{k.replace('.', ',')} %") for k in IVA] + [(SIN_IVA, 'Exento')]
BASICOS = 2


def plata(n, moneda='ARS'):
    return mostrar(Decimal(n), 'n', moneda)


def cantidad(n):
    """Con hasta tres decimales: cortarla en dos cambiaría el importe al volver a guardar."""
    entero, _, resto = f'{Decimal(n):,f}'.partition('.')
    return entero.replace(',', '.') + (f',{resto}' if (resto := resto.rstrip('0')) else '')


def en_lista(f):
    return dict(pk=f.pk, titulo=titulo(f), fecha=f.fecha, quien=f.receptor or 'Consumidor final', total=plata(f.total, f.moneda), resta=DE_TIPO[f.tipo][1] == CREDITO, estado=f.get_estado_display(), color={'borrador': 'gris', 'enviando': 'ambar', 'autorizada': ''}[f.estado],
                fallo=f.estado == 'borrador' and bool(f.motivo))


@pantalla_que_guarda('facturas')
def facturas(request, cliente, acceso):
    filas = m.Factura.objects.filter(cliente=cliente, borrado_en=None).order_by('-fecha', '-pk')[:200]
    anotar(acceso, cliente, m.Factura, len(filas))
    f = Facturador(acceso, cliente)
    return render(request, 'datos/facturas.html', dict(menu(request, cliente, 'facturas'), hecho=ultimo_aviso(request), emisor=f.emisor(), filas=[en_lista(x) for x in filas], conectado=arca.conectado(),
                                                       puede=acceso.puede_guardar(m.Factura, cliente)))


@pantalla_que_guarda('facturas')
def empresa(request, cliente, acceso):
    """Los datos con los que factura el cliente."""
    if not acceso.puede_guardar(m.Emisor, cliente):
        raise Http404
    f, error = Facturador(acceso, cliente), ''
    e = f.emisor()
    puesto = dict({k: getattr(e, k) for k in ('cuit', 'nombre', 'condicion', 'domicilio', 'ingresos_brutos', 'punto', 'cbu')}, inicio=e.inicio.isoformat()) if e else dict(nombre=cliente.nombre)
    if request.method == 'POST':
        puesto = request.POST.dict()
        try:
            f.guardar_emisor(puesto)
            avisar(request, 'Datos guardados.')
            return redirect('facturas', codigo=cliente.codigo)
        except ValidationError as x:
            error = x.messages[0]
    return render(request, 'datos/factura_empresa.html', dict(menu(request, cliente, 'facturas'), puesto=puesto, error=error, fijo=e is not None and not es_del_equipo(request.user), condiciones=m.Emisor.Condicion.choices), status=400 if error else 200)


def puesto_de(f):
    """Una factura ya hecha, como la escribiría una persona en el formulario."""
    fecha = lambda d: d.isoformat() if d else ''
    n = lambda v: mostrar(Decimal(v), 'n').removesuffix(',00')
    return dict({k: getattr(f, k) for k in ('receptor', 'receptor_domicilio', 'documento')}, receptor_condicion=str(f.receptor_condicion), concepto=str(f.concepto), fecha=fecha(f.fecha), desde=fecha(f.desde), hasta=fecha(f.hasta), vence=fecha(f.vence),
                moneda=f.moneda, cobra='USD' if f.misma_moneda else 'ARS', mipyme='si' if es_mipyme(f) else '', circuito=f.circuito, anula='si' if f.anula else '',
                con_iva='si' if f.con_iva else 'no', clase=DE_TIPO[f.tipo][1]), [dict(detalle=r['detalle'], cantidad=cantidad(r['cantidad']), precio=n(r['precio']), iva=r['iva']) for r in f.renglones]


@pantalla_que_guarda('facturas')
def factura_cargar(request, cliente, acceso, pk=None):
    f = Facturador(acceso, cliente)
    emisor = f.emisor()
    if not acceso.puede_guardar(m.Factura, cliente):
        raise Http404
    if emisor is None:
        return redirect('factura_empresa', codigo=cliente.codigo)
    esta = f.suya(pk) if pk else None
    if pk and (esta is None or esta.estado != 'borrador'):
        raise Http404
    hoy, error, otra = timezone.localdate(), '', None
    asociada = esta.asociada if esta else f.suya(request.GET.get('nota'))
    if request.GET.get('nota') and not esta and (asociada is None or asociada.estado != 'autorizada' or DE_TIPO[asociada.tipo][1] != FACTURA):
        raise Http404
    if esta:
        puesto, renglones = puesto_de(esta)
    elif asociada or (otra := f.suya(request.GET.get('como'))):
        puesto, renglones = puesto_de(asociada or otra)
        puesto.update(fecha=hoy.isoformat(), clase=CREDITO if asociada else FACTURA)
        if asociada and asociada.concepto != PRODUCTOS or otra and otra.concepto != PRODUCTOS:
            puesto['vence'] = max(puesto['vence'], hoy.isoformat())
    else:
        puesto, renglones = dict(fecha=hoy.isoformat(), concepto=str(PRODUCTOS), receptor_condicion=str(FINAL), con_iva='si'), []
    puesto['envio'] = uuid4()
    if request.method == 'POST':
        puesto = dict(request.POST.dict(), envio=leer_envio(request.POST.get('envio')) or uuid4())
        columnas = [request.POST.getlist(k)[:RENGLONES + 1] for k in ('detalle', 'cantidad', 'precio', 'iva')]
        if len({len(x) for x in columnas}) > 1:
            raise SuspiciousOperation('Un renglón llegó cortado.')  # Antes que mezclar el precio de uno con el detalle de otro.
        renglones = [dict(zip(('detalle', 'cantidad', 'precio', 'iva'), x)) for x in zip(*columnas)]
        if 'mas' in request.POST:
            renglones.append({})
        else:
            try:
                nueva = f.guardar_factura(f.leer_factura(dict(puesto, pk=pk), renglones, asociada), puesto['envio'], pk)
                return redirect('factura', codigo=cliente.codigo, pk=nueva.pk)
            except ValidationError as e:
                error = e.messages[0]
    renglones += [{}] * (BASICOS - len(renglones) if len(renglones) < BASICOS else 0)
    return render(request, 'datos/factura_cargar.html', dict(menu(request, cliente, 'facturas'), puesto=puesto, renglones=renglones, error=error, asociada=asociada and titulo(asociada), esta=esta, volver=esta or asociada, condiciones=CONDICIONES.items(), conceptos=CONCEPTOS.items(),
        circuitos=CIRCUITOS.items(), nota_mipyme=bool(asociada and es_mipyme(asociada)), clases=[(k, v) for k, v in CLASES.items() if k != FACTURA], tasas=TASAS, inscripto=emisor.condicion == m.Emisor.Condicion.INSCRIPTO), status=400 if error else 200)


def por_unidad(total, cuantos, moneda):
    """Con cuatro decimales si con dos no da justo: 3 por 33,33 no son 100."""
    vale = total / cuantos
    if (vale.quantize(Decimal('0.01')) * cuantos) == total:
        return mostrar(vale.quantize(Decimal('0.01')), 'n', moneda)
    vale = vale.quantize(Decimal('0.0001'))
    return mostrar(vale.quantize(Decimal('0.01'), ROUND_DOWN), 'n', moneda) + str(vale)[-2:]


def papel(f, emisor):
    """Todo lo que lleva impreso el comprobante."""
    letra, clase = DE_TIPO[f.tipo]
    plata = lambda n: mostrar(Decimal(n), 'n', f.moneda)
    e = f.emisor or dict({k: getattr(emisor, k) for k in ('cuit', 'nombre', 'condicion', 'domicilio', 'ingresos_brutos')}, inicio=emisor.inicio.isoformat())
    filas = [dict(detalle=r['detalle'], cantidad=cantidad(r['cantidad']), iva=dict(TASAS).get(r['iva'], ''), subtotal=plata(r['neto' if letra == 'A' else 'final']),
                  unidad=por_unidad(Decimal(r['neto' if letra == 'A' else 'final']), Decimal(r['cantidad']), f.moneda)) for r in f.renglones]
    qr = ''
    if f.cae and not falta_cambio(f):
        # Lo dibuja esta máquina con los datos de ARCA: no hay nada escrito por una persona adentro.
        svg = zxingcpp.create_barcode(arca.direccion_qr(f, e), zxingcpp.BarcodeFormat.QRCode).to_svg(add_quiet_zones=False)
        svg = svg[svg.index('<svg'):]
        ancho, alto = (re.search(rf'{k}="(\d+)', svg)[1] for k in ('width', 'height'))
        qr = mark_safe(svg if 'viewBox' in svg.split('>')[0] else svg.replace('<svg', f'<svg viewBox="0 0 {ancho} {alto}"', 1))
    return dict(letra=letra, codigo=f'{f.tipo:02d}', clase=('Factura de crédito electrónica MiPyMEs (FCE)' if clase == FACTURA else f'{CLASES[clase]} electrónica MiPyMEs (FCE)') if es_mipyme(f) else CLASES[clase],
                cambio=f.cambio and mostrar(f.cambio, 'n', 'ARS'), en_pesos=f.cambio and mostrar((f.total * f.cambio).quantize(Decimal('0.01')), 'n', 'ARS'), cbu=e.get('cbu') if es_mipyme(f) and clase == FACTURA else '', circuito=CIRCUITOS.get(f.circuito, ''), numero=f'{f.punto:05d}-{f.numero:08d}' if f.numero else '', e=dict(e, cuit=con_guiones(e['cuit']), condicion=m.Emisor.Condicion(e['condicion']).label, inicio=date.fromisoformat(e['inicio'])),
                documento=con_guiones(f.documento) if f.documento_tipo == CUIT else f.documento, que_documento={CUIT: 'CUIT', DNI: 'DNI'}.get(f.documento_tipo, ''), condicion=CONDICIONES[f.receptor_condicion], filas=filas,
                neto=plata(f.neto), exento=f.exento and plata(f.exento), total=plata(f.total), alicuotas=[(a['tasa'].replace('.', ','), plata(a['importe'])) for a in f.alicuotas] if letra == 'A' else [],
                contenido=plata(f.iva) if letra == 'B' and f.receptor_condicion == FINAL else None, leyenda=A_MONOTRIBUTO if letra == 'A' and f.receptor_condicion == MONOTRIBUTO else '', asociada=f.asociada and titulo(f.asociada), qr=qr)


@pantalla_que_guarda('facturas')
def factura(request, cliente, acceso, pk):
    facturador = Facturador(acceso, cliente)
    f, puede, error = facturador.suya(pk), acceso.puede_guardar(m.Factura, cliente), ''
    if f is None:
        raise Http404
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        try:
            accion = request.POST.get('accion')
            if accion == 'descartar':
                facturador.descartar(pk)
                avisar(request, 'Borrador descartado.')
                return redirect('facturas', codigo=cliente.codigo)
            if accion == 'cobrar':
                c = facturador.a_cobrar(pk, request.POST.get('vence'))
                avisar(request, f'Está en «Por cobrar»: {c.quien}.')
                return redirect('factura', codigo=cliente.codigo, pk=pk)
            if accion not in ('emitir', 'comprobar'):
                raise ValidationError('No se entiende qué querés hacer.')
            f = getattr(facturador, accion)(pk)
            if f.estado == 'autorizada':
                avisar(request, f'{titulo(f)} autorizada.')
            return redirect('factura', codigo=cliente.codigo, pk=f.pk)
        except ValidationError as e:
            error, f = e.messages[0], facturador.suya(pk)
    anotar(acceso, cliente, m.Factura, 1)
    notas = [en_lista(n) for n in f.notas.filter(borrado_en=None).order_by('pk')]
    es_de_cobrar = puede and f.estado == 'autorizada' and f.ambiente != arca.PRUEBA and DE_TIPO[f.tipo][1] == FACTURA and not m.Comprobante.objects.filter(cliente=cliente, envio=facturador.envio_cobro(f)).exists()
    return render(request, 'datos/factura.html', dict(menu(request, cliente, 'facturas'), hecho=ultimo_aviso(request), error=error, puede=puede, cobrar=es_de_cobrar, vence=f.vence or f.fecha, es_prueba=f.ambiente == arca.PRUEBA, f=f, titulo=titulo(f), papel=papel(f, facturador.emisor()), notas=notas, conectado=arca.conectado(),
                                                      es_factura=DE_TIPO[f.tipo][1] == FACTURA, falta_cambio=falta_cambio(f)), status=400 if error else 200)
