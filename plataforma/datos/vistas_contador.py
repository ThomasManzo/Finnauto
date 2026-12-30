"""«Para el contador»: los asientos del mes, con los códigos de su plan de cuentas, y el Excel para importar."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import models as m
from .asientos import SIN_CLASIFICAR, Contador, codigos, excel, meses_con_datos, pantalla, renglones, reunir
from .resumen import limites_mes, nombre_mes
from .vistas import anotar, menu
from .vistas_pagos import avisar, pantalla_que_guarda


@pantalla_que_guarda('mes')
def contador(request, cliente, acceso):
    hoy, error, puede = timezone.localdate(), '', acceso.puede_guardar(m.CuentaContable, cliente)
    meses = [f'{x:%Y-%m}' for x in meses_con_datos(cliente, hoy)]
    # El que se le manda al contador es el último terminado.
    elegido = request.GET.get('mes') if request.GET.get('mes') in meses else (meses[1:2] or meses[:1] or [''])[0]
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
    n = meses.index(elegido) if elegido else 0
    return render(request, 'datos/contador.html', dict(menu(request, cliente, 'mes'), hecho=request.session.pop('hecho', None), error=error, puede=puede, tablas=pantalla(libro, codigo), mes=elegido, nombre_mes=nombre_mes(elegido) if elegido else '',
        meses=[(x, nombre_mes(x)) for x in meses], anterior=meses[n + 1] if n + 1 < len(meses) else '', siguiente=meses[n - 1] if n else '', en_curso=elegido == f'{hoy:%Y-%m}',
        faltan=sum(r['cuenta'] == SIN_CLASIFICAR for r in libro)), status=400 if error else 200)
