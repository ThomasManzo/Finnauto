"""«Descubiertos»: lo acordado con cada banco y cuándo vence. La fecha se carga acá si la planilla no la trae."""
from collections import Counter
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone

from . import models as m
from .bancos import acuerdos, segun_banco
from .gestion import Gestion, leer_dia
from .inicio import dia_corto
from .tablas import mostrar
from .vistas import anotar, menu, ultimo_aviso
from .vistas_pagos import avisar, falta, pantalla_que_guarda

CERCA = 30


@transaction.atomic
def guardar_vencimiento(acceso, cliente, hoy, pk, dia):
    gestion = Gestion(acceso, cliente)
    gestion._trabar()
    acuerdo = next((a for a in acuerdos(cliente) if str(a['pk']) == pk), None)
    if acuerdo is None:
        raise ValidationError('Ese descubierto ya no está.')
    if acuerdo['repetido']:
        raise ValidationError('Hay dos descubiertos iguales: la fecha se carga en la planilla.')
    dia = leer_dia(dia, 'cuándo vence', hoy - timedelta(days=730), hoy + timedelta(days=3650), 'Revisá cuándo vence.')
    if dia != acuerdo['vence']:
        cuenta, linea = acuerdo['clave']
        gestion._guardar(m.Vencimiento, cuenta=cuenta, linea=linea, dia=dia, figuraba=acuerdo['figura'])
    return acuerdo['banco'], dia


@pantalla_que_guarda('inicio')
def descubiertos(request, cliente, acceso):
    hoy, error, puede = timezone.localdate(), '', acceso.puede_guardar(m.Vencimiento, cliente)
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        try:
            banco, dia = guardar_vencimiento(acceso, cliente, hoy, request.POST.get('acuerdo', ''), request.POST.get('dia'))
            avisar(request, f'El descubierto de {banco} vence el {dia_corto(dia)} de {dia.year}.')
            return redirect('descubiertos', codigo=cliente.codigo)
        except ValidationError as e:
            error = e.messages[0]
    filas, todos = [], acuerdos(cliente)
    por_banco, distintos = Counter(a['banco'] for a in todos), segun_banco(cliente, hoy)
    for a in todos:
        dias = (a['vence'] - hoy).days if a['vence'] else None
        chip = ('Sin vencimiento', '') if dias is None else (f"{'Venció' if dias < 0 else 'Vence'} {falta(dias)}", 'rojo' if dias < 0 else 'ambar' if dias <= CERCA else '')
        d = distintos.get(a['pk'])
        otro = d and dict(texto=mostrar(d['da'], 'n', 'ARS'), nada=not d['da'], menos=d['da'] < d['anotado'], desde=d['desde'])
        filas.append(dict(a, otro=otro, varios=por_banco[a['banco']] > 1, texto=mostrar(a['importe'], 'n', 'ARS'), chip=chip))
    anotar(acceso, cliente, m.Vencimiento, len(filas))
    return render(request, 'datos/descubiertos.html', dict(menu(request, cliente, 'inicio'), hecho=ultimo_aviso(request), filas=filas, error=error, puede=puede), status=400 if error else 200)
