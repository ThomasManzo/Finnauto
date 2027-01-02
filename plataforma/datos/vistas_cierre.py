"""Las solapas de «El mes»: «Presupuesto», «Para revisar» y «Cierre»."""
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import models as m
from .asientos import meses_con_datos
from .cierre import MES_CERRADO, Cierre, carpeta, pasos
from .compromisos import anterior
from .fugas import QUE, TITULOS, buscar
from .gestion import Gestion
from .presupuesto import Presupuestos, tabla
from .tablas import mostrar
from .vistas import anotar, menu, ultimo_aviso
from .vistas_contador import pasar
from .vistas_impuestos import grande
from .vistas_iva import para_escribir, pesos
from .vistas_pagos import avisar, pantalla_que_guarda

CERO = Decimal(0)


def elegir_mes(cliente, hoy, pedido, si_no):
    meses = sorted({f'{x:%Y-%m}' for x in meses_con_datos(cliente, hoy)} | {f'{hoy:%Y-%m}', f'{anterior(hoy.replace(day=1)):%Y-%m}'}, reverse=True)
    return meses, pedido if pedido in meses else si_no


def base(request, cliente, solapa, **otros):
    return dict(menu(request, cliente, 'mes', solapa=solapa), hecho=ultimo_aviso(request), **otros)


@pantalla_que_guarda('mes')
def presupuesto(request, cliente, acceso):
    hoy, error, puede, puestos = timezone.localdate(), '', acceso.puede_guardar(m.Presupuesto, cliente), {}
    meses, elegido = elegir_mes(cliente, hoy, request.GET.get('mes'), f'{hoy:%Y-%m}')
    mes = date.fromisoformat(elegido + '-01')
    filas, va = tabla(cliente, mes, hoy)
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        if request.GET.get('mes') != elegido:
            return redirect('presupuesto', codigo=cliente.codigo)  # Sin saber de qué mes es, no se guarda.
        puestos = dict(zip(request.POST.getlist('categoria'), request.POST.getlist('importe')))
        try:
            if n := Presupuestos(acceso, cliente).guardar(mes, puestos, {f['clave']: f['nombre'] for f in filas}):
                avisar(request, f"Presupuesto guardado: {n} cambio{'s' * (n > 1)}.")
            return redirect(reverse('presupuesto', args=[cliente.codigo]) + f'?mes={elegido}')
        except ValidationError as e:
            error = e.messages[0]
    con = [f for f in filas if f['puesto'] is not None]
    total, real = sum((f['puesto'] for f in con), CERO), sum((f['real'] for f in con), CERO)
    sin = sum((f['real'] for f in filas if f['puesto'] is None), CERO)
    numeros = [('Presupuesto', grande(total), ''), ('Gastado', grande(real), ''), ('Queda' if real <= total else 'Pasado', grande(abs(total - real)), 'verde' if real <= total else 'rojo'), ('Sin presupuesto', grande(sin), '')] if con else []
    anotar(acceso, cliente, m.Presupuesto, len(filas))
    return render(request, 'datos/presupuesto.html', dict(base(request, cliente, 'presupuesto', error=error, puede=puede, numeros=numeros, va=round(va * 100) if va < 1 else None,
        filas=[dict(f, texto_real=pesos(f['real']), texto_promedio=pesos(f['promedio']), sugerido=para_escribir(f['promedio'].quantize(Decimal(1))), escrito=puestos.get(f['clave'], para_escribir(f['puesto']) if f['puesto'] is not None else ''),
                    por_ciento=round(f['usado'] * 100) if f['usado'] is not None else None, barra=min(round(f['usado'] * 100), 100) if f['usado'] is not None else 0) for f in filas]), **pasar(meses, elegido, hoy)), status=400 if error and request.method == 'POST' else 200)


@pantalla_que_guarda('mes')
def fugas(request, cliente, acceso):
    hoy, puede = timezone.localdate(), acceso.puede_guardar(m.Revisado, cliente)
    lista = buscar(cliente, hoy)
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        x = next((x for x in lista if x['clave'] == request.POST.get('cual')), None)
        if x:
            with transaction.atomic():
                gestion = Gestion(acceso, cliente)
                gestion._trabar()
                if not m.Revisado.objects.filter(cliente=cliente, que=QUE, clave=x['clave']).exists():
                    gestion._guardar(m.Revisado, que=QUE, clave=x['clave'], nota=x['quien'][:200])
            avisar(request, f"Está bien: {x['quien']}.")
        return redirect('fugas', codigo=cliente.codigo)
    grupos = [dict(titulo=titulo, filas=[dict(x, texto=mostrar(x['importe'], 'n', x.get('moneda', 'ARS'))) for x in suyos]) for tipo, titulo in TITULOS if (suyos := [x for x in lista if x['tipo'] == tipo])]
    anotar(acceso, cliente, m.Revisado, len(lista))
    return render(request, 'datos/fugas.html', base(request, cliente, 'fugas', grupos=grupos, puede=puede))


@pantalla_que_guarda('mes')
def cierre(request, cliente, acceso):
    hoy, error, puede = timezone.localdate(), '', acceso.puede_guardar(m.Revisado, cliente)
    meses, elegido = elegir_mes(cliente, hoy, request.GET.get('mes'), f'{anterior(hoy.replace(day=1)):%Y-%m}')
    mes, aca = date.fromisoformat(elegido + '-01'), reverse('cierre', args=[cliente.codigo]) + f'?mes={elegido}'
    if request.method == 'GET' and 'carpeta' in request.GET:
        try:
            contenido, lleva = carpeta(cliente, mes)
            if lleva:
                anotar(acceso, cliente, m.Revisado, len(lleva), 'descarga', 'carpeta del mes')
                return HttpResponse(contenido, content_type='application/zip', headers={'Content-Disposition': f'attachment; filename="{cliente.codigo}-{elegido}.zip"'})
            error = 'Ese mes todavía no tiene nada para la carpeta.'
        except ValidationError as e:
            error = e.messages[0]
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        if request.GET.get('mes') != elegido:
            return redirect('cierre', codigo=cliente.codigo)
        trabajo, paso, hecho = Cierre(acceso, cliente), request.POST.get('paso', ''), request.POST.get('accion') == 'hecho'
        try:
            if paso == MES_CERRADO:
                trabajo.cerrar(mes, hecho)
                avisar(request, 'Mes cerrado.' if hecho else 'Mes abierto de nuevo.')
            elif paso in {p['clave'] for p in pasos(cliente, mes, hoy)[0]}:
                trabajo.marcar(mes, paso, hecho)
            return redirect(aca)
        except ValidationError as e:
            error = e.messages[0]
    lista, cerrado = pasos(cliente, mes, hoy)
    for p in lista:
        p['ir'] = p['enlace'] and reverse(p['enlace'], args=[cliente.codigo]) + (f'?mes={elegido}' if p['con_mes'] else '')
    listos = sum(p['listo'] for p in lista)
    anotar(acceso, cliente, m.Revisado, len(lista))
    return render(request, 'datos/cierre.html', dict(base(request, cliente, 'cierre', error=error, puede=puede, pasos=lista, listos=listos, faltan=len(lista) - listos, cerrado=cerrado, aca=aca), **pasar(meses, elegido, hoy)), status=400 if error and request.method == 'POST' else 200)
