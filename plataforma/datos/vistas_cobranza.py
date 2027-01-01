"""«A quién reclamar»: la lista y la ficha de cada cliente."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone

from . import bcra
from . import models as m
from .cobranza import Cobranza, deudores, direccion_de_whatsapp, mensaje
from .gestion import COBROS
from .inicio import dia_corto
from .tablas import importe, mostrar
from .vistas import anotar, pantalla
from .vistas_impuestos import grande
from .vistas_pagos import avisar, base, pantalla_que_guarda

SECCIONES = (('fallo', 'No cumplieron', True), ('reclamar', 'Para reclamar', False), ('prometio', 'Prometieron pagar', False), ('esperar', 'Reclamados esta semana', False))


def presentar(d, hoy):
    chips = []
    if d['estado'] == 'fallo':
        chips.append((f"Iba a pagar el {dia_corto(d['promesa'])}", 'rojo'))
    elif d['promesa']:
        chips.append((f"Paga el {dia_corto(d['promesa'])}", 'verde'))
    elif d['ultimo']:
        dias = (hoy - d['ultimo'].dia).days
        chips.append(('Reclamado hoy' if not dias else f"Reclamado hace {dias} día{'s' * (dias > 1)}", ''))
    if d['contacto'] and d['contacto'].paga == 'dudoso':
        chips.append(('Dudoso', 'ambar'))
    return dict(d, chips=chips, texto=mostrar(d['debe'], 'n', 'ARS') if d['debe'] or not d['dolares'] else '', texto_dolares=mostrar(d['dolares'], 'n', 'USD') if d['dolares'] else '', cuantas=len(d['vencidas']))


def sumas(suyos):
    """Pesos y dólares no se suman: uno por moneda, y los pesos solos si no hay nada."""
    en_pesos, dolares = (sum((d[k] for d in suyos), Decimal(0)) for k in ('debe', 'dolares'))
    usd = dict(importe(dolares, 'USD'), corto=importe(dolares, 'USD')['corto'].removesuffix(',00'))
    return [grande(en_pesos)] * bool(en_pesos or not dolares) + [usd] * bool(dolares)


@pantalla('cobros')
def reclamar(request, cliente, acceso):
    hoy = timezone.localdate()
    todos = deudores(cliente, hoy)
    numeros = [(nombre, sumas(suyos), len(suyos), color) for nombre, estados, color in (('Vencido', None, 'rojo'), ('Para reclamar', ('fallo', 'reclamar'), ''), ('Prometido', ('prometio',), 'verde')) for suyos in [[d for d in todos if estados is None or d['estado'] in estados]]]
    secciones = [dict(nombre=nombre, rojo=rojo, sumas=sumas(suyos), filas=[presentar(d, hoy) for d in suyos])
                 for estado, nombre, rojo in SECCIONES if (suyos := [d for d in todos if d['estado'] == estado])]
    anotar(acceso, cliente, m.Reclamo, len(todos))
    return render(request, 'datos/cobranza.html', dict(base(request, cliente, acceso, COBROS), reclamar_a_la_vista=True, numeros=numeros, secciones=secciones))


@pantalla_que_guarda('cobros')
def deudor(request, cliente, acceso, codigo_deudor):
    hoy, error = timezone.localdate(), ''
    d = next((d for d in deudores(cliente, hoy) if d['codigo'] == codigo_deudor), None)
    if d is None:
        raise Http404
    if request.method == 'POST':
        cobranza, accion = Cobranza(acceso, cliente), request.POST.get('accion')
        try:
            if accion == 'anotar':
                cobranza.anotar(d, request.POST)
                avisar(request, f"Anotado: {d['quien']}.")
                return redirect('reclamar', codigo=cliente.codigo)
            if accion == 'situacion':
                cobranza.consultar_situacion(d['clave'], d['quien'])
                avisar(request, 'Consultado.')
            elif accion == 'borrar':
                cobranza.borrar(d, request.POST.get('reclamo'))
                avisar(request, 'Se sacó ese reclamo.')
            elif accion == 'contacto':
                cobranza.guardar_contacto(d['clave'], d['quien'], request.POST)
                avisar(request, 'Datos guardados.')
            else:
                raise ValidationError('No se entendió qué hacer.')
            return redirect('deudor', codigo=cliente.codigo, codigo_deudor=codigo_deudor)
        except ValidationError as e:
            error = e.messages[0]
    texto, contacto = mensaje(d, cliente.nombre), d['contacto']
    anotar(acceso, cliente, m.Reclamo, len(d['reclamos']))
    return render(request, 'datos/deudor.html', dict(base(request, cliente, acceso, COBROS), d=presentar(d, hoy), contacto=contacto, mensaje=texto, whatsapp=direccion_de_whatsapp(contacto.telefono if contacto else '', texto),
        vencidas=[dict(f, texto=mostrar(f['importe'], 'n', f['moneda']), dias=(hoy - f['fecha']).days) for f in d['vencidas']], por_vencer=' y '.join(mostrar(v, 'n', moneda) for v, moneda in ((d['por_vencer'], 'ARS'), (d['dolares_por_vencer'], 'USD')) if v),
        ve_situacion=acceso.es_interno() and bcra.prendida(), situacion=bcra.presentar(contacto) if acceso.es_interno() else None, formas=m.Contacto.Paga.choices, puesto=request.POST, error=error), status=400 if error else 200)
