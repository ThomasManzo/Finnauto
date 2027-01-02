"""«Compras»: qué viene en camino, cargar una proforma y marcar cuándo llegó."""
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import PermissionDenied, SuspiciousOperation, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone

from . import models as m
from .compras import ORIGEN, Compras, llegadas_en_la_planilla, lo_que_falta, normalizar, proponer, vigentes
from .gestion import adjuntos
from .inicio import dia_corto
from .stock import catalogo, codigo
from .tablas import mostrar
from .vistas import anotar, menu, pantalla, ultimo_aviso
from .vistas_pagos import avisar, falta, leer_envio, pantalla_que_guarda, presentar

CAMPOS = ('sku', 'unidades', 'fob')


def base(request, cliente, acceso):
    return dict(menu(request, cliente, 'stock'), hecho=ultimo_aviso(request), puede=acceso.puede_guardar(m.Compra, cliente))


def resumir(c, hoy, planilla, pagos):
    """Lo que se ve de una compra en la lista y en su ficha."""
    dias, alla = (c.llega - hoy).days, planilla.get(normalizar(c.nombre))  # Si está en la planilla, vale lo que dice allá.
    chip = ('Llegó, según la planilla' if alla else 'En camino, según la planilla', 'verde' if alla else '') if alla is not None else (f'Llegó el {dia_corto(c.llego)}', 'verde') if c.llego else (f'Tenía que llegar {falta(dias)}', 'ambar') if dias < 0 else (f'Llega {falta(dias)}', '')
    return dict(c=c, chip=chip, alla=alla is not None, llego=bool(c.llego) if alla is None else alla, total=mostrar(c.total, 'n', 'USD'), unidades=mostrar(sum(int(p['unidades']) for p in c.productos), 'n'), pagos=[presentar(f, hoy) for f in pagos.get(c.pk, ())])


@pantalla('stock')
def compras(request, cliente, acceso):
    hoy, contexto = timezone.localdate(), base(request, cliente, acceso)
    planilla, pagos = llegadas_en_la_planilla(cliente), lo_que_falta(cliente, hoy) if contexto['puede'] else {}
    todas = [resumir(c, hoy, planilla, pagos) for c in vigentes(cliente).order_by('llega', 'pk')]
    anotar(acceso, cliente, m.Compra, len(todas))
    return render(request, 'datos/compras.html', dict(contexto, vienen=[x for x in todas if not x['llego']], llegaron=[x for x in todas if x['llego']][::-1]))


@pantalla_que_guarda('stock')
def cargar_compra(request, cliente, acceso):
    if not acceso.puede_guardar(m.Compra, cliente):
        raise PermissionDenied
    gestion, hoy = Compras(acceso, cliente), timezone.localdate()
    error, aviso, igual, borrador = '', '', '', None
    columnas = [request.POST.getlist(c) for c in CAMPOS]
    if len({len(x) for x in columnas}) > 1:
        raise SuspiciousOperation('Un renglón llegó cortado.')
    puesto, filas = request.POST.dict(), [dict(zip(CAMPOS, f)) for f in zip(*columnas)]
    if request.method == 'POST':
        try:
            borrador = gestion.borrador(puesto.get('borrador'))
            borrador = borrador if borrador and borrador.origen == ORIGEN else None
            anterior = borrador
            if 'archivo' in request.FILES:
                borrador = gestion.adjuntar(request.FILES['archivo'])
            if puesto.get('leer') and borrador:
                if borrador.leido or anterior and anterior.leido:  # Lo que quedó de otro archivo no es de este.
                    puesto, filas = dict(envio=puesto.get('envio'), fecha=hoy.isoformat()), []
                if borrador.leido:
                    datos, filas = proponer(cliente, borrador.leido, hoy)
                    puesto.update(datos)
                aviso = '' if borrador.leido else 'No se pudo leer. Completala a mano.'
            elif puesto.get('mas'):
                filas.append(dict.fromkeys(CAMPOS, ''))
            else:
                envio = leer_envio(puesto.get('envio'))
                if envio is None:
                    raise ValidationError('Volvé a abrir la pantalla y probá otra vez.')
                hecha = gestion.ya_cargada(envio)
                if hecha is None:
                    leida, partes = gestion.leer(puesto, filas)
                    igual = '' if puesto.get('igual') else gestion.parecida(leida, borrador)
                    if not igual:
                        hecha = gestion.cargar(leida, partes, envio, borrador)
                        avisar(request, f"Compra cargada: {hecha.nombre}, {mostrar(hecha.total, 'n', 'USD')}.")
                if hecha:
                    return redirect('compra', codigo=cliente.codigo, pk=hecha.pk)
        except ValidationError as e:
            error = e.messages[0]
    elif not puesto:
        puesto = dict(fecha=hoy.isoformat())
    puesto['envio'] = leer_envio(puesto.get('envio')) or uuid4()
    nombres, _, _ = catalogo(cliente)
    productos = [(s, nombres.get(codigo(s), '')) for s in m.Carga.objects.filter(cliente=cliente, solapa='Productos').order_by('datos__sku').values_list('datos__sku', flat=True)]
    pagos = [dict(campo=c, nombre=n, importe=puesto.get(c, ''), dia=puesto.get(f'dia_{c}', ''), pagado=puesto.get(f'{c}_pagado')) for c, n in (('anticipo', 'Anticipo'), ('saldo', 'Saldo'))]
    return render(request, 'datos/compra_cargar.html', dict(base(request, cliente, acceso), puesto=puesto, filas=filas or [dict.fromkeys(CAMPOS, '')] * 2, pagos=pagos, borrador=borrador, error=error, aviso=aviso, igual=igual, productos=productos,
        proveedores=sorted({*vigentes(cliente).values_list('proveedor', flat=True), *filter(None, m.Carga.objects.filter(cliente=cliente, solapa='Contenedores').values_list('datos__proveedor', flat=True))})), status=400 if error else 200)


@pantalla_que_guarda('stock')
def compra(request, cliente, acceso, pk):
    c, hoy, error = vigentes(cliente).filter(pk=pk).first(), timezone.localdate(), ''
    if c is None:
        raise Http404
    if request.method == 'POST':
        if not acceso.puede_guardar(m.Compra, cliente):
            raise PermissionDenied
        gestion, accion = Compras(acceso, cliente), request.POST.get('accion')
        try:
            if accion == 'llego':
                avisar(request, f"{c.nombre} llegó el {dia_corto(gestion.llego(pk, request.POST.get('dia') or '').llego)}.")
            elif accion == 'no_llego':
                gestion.llego(pk, None)
                avisar(request, f'{c.nombre} volvió a estar en camino.')
            elif accion == 'pasar':
                avisar(request, f"{c.nombre} llega el {dia_corto(gestion.pasar(pk, request.POST.get('dia')).llega)}.")
            elif accion == 'quitar':
                gestion.quitar(pk)
                avisar(request, f'Se quitó la compra {c.nombre}.')
                return redirect('compras', codigo=cliente.codigo)
            else:
                raise ValidationError('No se entendió qué hacer.')
            return redirect('compra', codigo=cliente.codigo, pk=pk)
        except ValidationError as e:
            error = e.messages[0]
    contexto = base(request, cliente, acceso)
    nombres, oficial, _ = catalogo(cliente)
    anotar(acceso, cliente, m.Compra, 1)
    return render(request, 'datos/compra.html', dict(contexto, error=error, hoy=hoy, x=resumir(c, hoy, llegadas_en_la_planilla(cliente), lo_que_falta(cliente, hoy) if contexto['puede'] else {}),
        productos=[dict(sku=p['sku'], nombre=nombres.get(oficial(p['sku']), ''), unidades=mostrar(int(p['unidades']), 'n'), fob=mostrar(Decimal(p['fob']), 'n', 'USD')) for p in c.productos],
        archivos=adjuntos(cliente).filter(origen=ORIGEN, clave=str(c.pk)).order_by('pk') if contexto['puede'] else []), status=400 if error else 200)
