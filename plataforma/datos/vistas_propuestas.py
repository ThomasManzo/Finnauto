"""«Para aprobar», dentro de «Por pagar»."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.utils import timezone

from . import models as m
from .gestion import PAGOS
from .propuestas import APROBADO, PROPUESTO, RECHAZADO, Propuestas, armar, la_caja
from .vistas import anotar
from .vistas_impuestos import grande
from .vistas_pagos import avisar, base, pantalla_que_guarda, presentar, redondos


@pantalla_que_guarda('pagos')
def aprobar(request, cliente, acceso):
    hoy, error, decide = timezone.localdate(), '', acceso.puede_aprobar(cliente)
    if request.method == 'POST':
        trabajo, accion, pk = Propuestas(acceso, cliente), request.POST.get('accion', ''), request.POST.get('propuesta')
        try:
            if accion == 'proponer':
                n = len(trabajo.proponer(request.POST.getlist('pago'), request.POST.get('dia')))
                avisar(request, f"{n} pago{'s' * (n > 1)} para aprobar.")
            elif accion == 'todo':
                n = len(trabajo.aprobar_todo(request.POST.getlist('visto')))
                avisar(request, f"{n} pago{'s' * (n > 1)} aprobado{'s' * (n > 1)}.")
            elif accion in ('aprobar', 'rechazar'):
                fila = trabajo.decidir(pk, APROBADO if accion == 'aprobar' else RECHAZADO, request.POST.get('queda'))
                avisar(request, f"{'Aprobado' if accion == 'aprobar' else 'No se paga'}: {fila['quien']}.")
            elif accion == 'postergar':
                avisar(request, f"Otra fecha: {trabajo.postergar(pk, request.POST.get('dia'))['quien']}.")
            elif accion == 'sacar':
                avisar(request, f"Sacado: {trabajo.sacar(pk)['quien']}.")
            else:
                raise ValidationError('No se entendió qué hacer.')
            return redirect('aprobar', codigo=cliente.codigo)
        except ValidationError as e:
            error = e.messages[0]
    puestas, libres = armar(cliente, hoy)
    mostrar_fila = lambda f: dict(presentar(f, hoy), propuesta=f.get('propuesta'), cambio=f.get('cambio'), queda=str(f['importe']), valor=f"{f['origen']} {f['clave']}")
    secciones = [dict(estado=estado, nombre=nombre, sumas=redondos(suyas), filas=[mostrar_fila(f) for f in suyas]) for estado, nombre in ((PROPUESTO, 'Falta decidir'), (APROBADO, 'Aprobados, para pagar'), (RECHAZADO, 'No se pagan'))
                 if (suyas := [f for f in puestas if f['estado'] == estado])]
    caja = la_caja(cliente, hoy, puestas) if puestas else None
    anotar(acceso, cliente, m.Propuesta, len(puestas))
    return render(request, 'datos/aprobar.html', dict(base(request, cliente, acceso, PAGOS), aprobar_a_la_vista=True, decide=decide, error=error, secciones=secciones, caja=caja and {k: grande(v) for k, v in caja.items()}, falta_plata=bool(caja and caja['queda'] < 0),
        libres=[mostrar_fila(f) for f in libres], elegidos=request.POST.getlist('pago'), dia=request.POST.get('dia') if error else '', manana=hoy + timedelta(days=1)), status=400 if error else 200)
