"""«Movimientos» de una cuenta: se llega tocando su saldo en Inicio."""
from django.http import HttpResponseNotFound
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from . import models as m
from .inicio import reconocer
from .saldo import DIAS, explicar, la_cuenta
from .tablas import mostrar
from .vistas import anotar, menu, pantalla

MOSTRAR = 300


@pantalla('inicio')
def movimientos(request, cliente, acceso, moneda, clave):
    cuenta = la_cuenta(cliente, timezone.localdate(), moneda, clave)
    if cuenta is None:
        return HttpResponseNotFound('No se encontró la página.')
    pedido = request.GET.get('dias')
    dias = int(pedido) if pedido in map(str, DIAS) else 30
    r = explicar(cliente, cuenta, moneda, dias)
    que = reconocer(cuenta['nombre'])
    fechas = lambda dias: ' y '.join(f'{d:%d/%m/%Y}' for d in dias)  # Dos cajas que se muestran juntas pueden tener el último saldo de días distintos.
    plata = lambda v: mostrar(v, 'n', moneda)
    pasos = [('Saldo al ' + fechas(r['desde']), r['empezo'], ''), ('Entró', r['entro'], ''), ('Salió', r['salio'], '')]
    if r['sin_explicar']:
        pasos.append(('Sin explicar', r['sin_explicar'], 'rojo'))
    pasos.append(('Saldo al ' + fechas(r['hasta']), r['termino'], 'total'))
    anotar(acceso, cliente, m.Movimiento, len(r['filas']))
    return render(request, 'datos/movimientos.html', dict(menu(request, cliente, 'inicio'), entidad=que['entidad'], numero=que['numero'], dias=dias, periodos=DIAS, volver=reverse('inicio', args=[cliente.codigo]),
        pasos=[(t, plata(v), c) for t, v, c in pasos], son=len(r['filas']), mas=max(0, len(r['filas']) - MOSTRAR), juntas=len(cuenta['detras']) > 1,
        filas=[dict(f, texto=plata(f['importe']), sale=f['importe'] < 0) for f in r['filas'][:MOSTRAR]]))
