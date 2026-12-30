"""«Para el contador»: los asientos del mes, con los códigos de su plan de cuentas, y el Excel para importar."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import models as m
from .asientos import DEUDORES, PASES, PROVEEDORES, SIN_CLASIFICAR, Contador, codigos, excel, meses_con_datos, pantalla, renglones, reunir
from .bancos import normalizar
from .clasificar import Clasificador, juntar
from .gastos import CATEGORIAS, OTROS
from .resumen import limites_mes, nombre_mes
from .vistas import anotar, menu
from .vistas_pagos import avisar, pantalla_que_guarda


SUGERIDAS = (PROVEEDORES, DEUDORES, PASES, 'Impuestos', 'Tarjeta de crédito', 'Préstamos', 'Aportes de socios', *(c for c in CATEGORIAS if c != OTROS))


def cual_mes(cliente, hoy, pedido):
    """Los meses que hay y el elegido. El que se le manda al contador es el último terminado."""
    meses = [f'{x:%Y-%m}' for x in meses_con_datos(cliente, hoy)]
    return meses, pedido if pedido in meses else (meses[1:2] or meses[:1] or [''])[0]


def pasar(meses, elegido, hoy):
    n = meses.index(elegido) if elegido else 0
    return dict(mes=elegido, nombre_mes=nombre_mes(elegido) if elegido else '', meses=[(x, nombre_mes(x)) for x in meses], anterior=meses[n + 1] if n + 1 < len(meses) else '', siguiente=meses[n - 1] if n else '',
                en_curso=elegido == f'{hoy:%Y-%m}')


@pantalla_que_guarda('mes')
def clasificar(request, cliente, acceso):
    """Lo que el banco no explica, para decir de qué es. Queda recordado para todos los meses."""
    hoy, error, puede = timezone.localdate(), '', acceso.puede_guardar(m.Clasificacion, cliente)
    meses, elegido = cual_mes(cliente, hoy, request.GET.get('mes'))
    filas = reunir(cliente, *limites_mes(elegido)) if elegido else []
    faltan, guardadas = juntar(f for f in filas if f['contra'] == SIN_CLASIFICAR), list(m.Clasificacion.objects.filter(cliente=cliente).exclude(cuenta='').order_by('cuenta', 'texto'))
    nombres = {normalizar(n): n for n in (*SUGERIDAS, *(g.cuenta for g in guardadas), *(f['contra'] for f in filas if f['contra'] != SIN_CLASIFICAR))}
    puestos = {}
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        # Solo se acepta lo que esta pantalla mostró: el texto que queda guardado sale de acá, no del formulario.
        conocidos = {(x['clave'], x['entra']): x['texto'] for x in faltan} | {(g.clave, g.entra): g.texto for g in guardadas}
        puestos = {(clave, entra == '1'): cuenta for clave, entra, cuenta in zip(request.POST.getlist('clave'), request.POST.getlist('entra'), request.POST.getlist('cuenta'))}
        try:
            n = Clasificador(acceso, cliente).clasificar([(*k, conocidos[k], cuenta) for k, cuenta in puestos.items() if k in conocidos], nombres.values())
            if n:
                avisar(request, 'Clasificado.' if n == 1 else f'{n} clasificados.')
            quedan = any(f['contra'] == SIN_CLASIFICAR for f in reunir(cliente, *limites_mes(elegido))) if elegido else False
            return redirect(reverse('clasificar' if quedan else 'contador', args=[cliente.codigo]) + (f'?mes={elegido}' if elegido else ''))
        except ValidationError as e:
            error = e.messages[0]
    for x in faltan:
        x['puesto'] = puestos.get((x['clave'], x['entra']), '')
    anotar(acceso, cliente, m.Clasificacion, len(faltan) + len(guardadas))
    return render(request, 'datos/clasificar.html', dict(menu(request, cliente, 'mes'), **pasar(meses, elegido, hoy), hecho=request.session.pop('hecho', None), error=error, puede=puede, faltan=faltan, guardadas=guardadas,
                                                         nombres=sorted(nombres.values(), key=normalizar)), status=400 if error else 200)


@pantalla_que_guarda('mes')
def contador(request, cliente, acceso):
    hoy, error, puede = timezone.localdate(), '', acceso.puede_guardar(m.CuentaContable, cliente)
    meses, elegido = cual_mes(cliente, hoy, request.GET.get('mes'))
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        try:
            if Contador(acceso, cliente).guardar_codigos(dict(zip(request.POST.getlist('cuenta'), request.POST.getlist('codigo')))):
                avisar(request, 'Códigos guardados.')
            return redirect(reverse('contador', args=[cliente.codigo]) + (f'?mes={elegido}' if elegido else ''))
        except ValidationError as e:
            error = e.messages[0]
    libro, codigo = renglones(reunir(cliente, *limites_mes(elegido))) if elegido else [], codigos(cliente)
    if request.method == 'GET' and 'excel' in request.GET and libro:
        anotar(acceso, cliente, m.CuentaContable, len(libro), 'descarga', 'asientos')
        respuesta = HttpResponse(excel(libro, codigo), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        respuesta['Content-Disposition'] = f'attachment; filename="{cliente.codigo}-asientos-{elegido}.xlsx"'
        return respuesta
    anotar(acceso, cliente, m.CuentaContable, len(libro))
    return render(request, 'datos/contador.html', dict(menu(request, cliente, 'mes'), **pasar(meses, elegido, hoy), hecho=request.session.pop('hecho', None), error=error, puede=puede, tablas=pantalla(libro, codigo),
                                                       faltan=sum(r['cuenta'] == SIN_CLASIFICAR for r in libro)), status=400 if error else 200)
