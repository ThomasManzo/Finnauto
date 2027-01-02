"""«Impuestos · Todos los meses»: qué día vence cada uno, y los planes de pago."""
from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.utils import timezone

from . import models as m
from .compromisos import IMPUESTOS
from .bancos import datos
from .impuestos_fechas import PLAN, SUGERIDOS, Impuestos, familia, fechas, leer_envio, proximos
from .bancos import normalizar
from .tablas import mostrar
from .vistas import anotar, menu, ultimo_aviso
from .vistas_iva import para_escribir
from .vistas_pagos import avisar, pantalla_que_guarda

DIAS = 45


@pantalla_que_guarda('iva')
def fechas_impuestos(request, cliente, acceso):
    hoy, error, puesto = timezone.localdate(), '', request.POST
    puede = acceso.puede_guardar(m.FechaImpuesto, cliente)
    if puesto:
        if not puede:
            raise PermissionDenied
        trabajo, accion = Impuestos(acceso, cliente), puesto.get('accion')
        try:
            if accion == 'fecha':
                f = trabajo.guardar_fecha(puesto)
                avisar(request, f'Guardado: {f.impuesto}, el {f.dia} de cada mes.')
            elif accion == 'sacar':
                avisar(request, f"Ya no se cuenta: {trabajo.sacar_fecha(puesto.get('cual')).impuesto}.")
            elif accion == 'pagar':
                avisar(request, f"Está en «Por pagar»: {trabajo.a_pagar(puesto.get('cual'), puesto.get('importe')).quien}.")
            elif accion == 'esta':
                trabajo.ya_esta(puesto.get('cual'))
                avisar(request, 'Ya no se cuenta ese vencimiento.')
            elif accion == 'plan':
                n, estaban = trabajo.cargar_plan(puesto, leer_envio(puesto.get('envio')))
                avisar(request, f"{n} cuota{'s' * (n != 1)} cargada{'s' * (n != 1)}" + (f", {estaban} ya estaba{'n' * (estaban > 1)}" if estaban else '') + '.')
            else:
                raise ValidationError('No se entendió qué hacer.')
            return redirect('fechas_impuestos', codigo=cliente.codigo)
        except ValidationError as e:
            error = e.messages[0]
    suyas, lista = fechas(cliente), proximos(cliente, hoy, hoy + timedelta(days=DIAS))
    tiene = {familia(f.impuesto) for f in suyas}
    planes = sorted({d['impuesto'] for d in datos(cliente, IMPUESTOS) if PLAN.search(normalizar(f"{d['impuesto']} {d.get('periodo') or ''}"))})
    anotar(acceso, cliente, m.FechaImpuesto, len(suyas))
    return render(request, 'datos/fechas_impuestos.html', dict(menu(request, cliente, 'impuestos', solapa='fechas'), hecho=ultimo_aviso(request), error=error, puede=puede, puesto=puesto, envio=puesto.get('envio') or uuid4(),
        proximos=[dict(x, texto=mostrar(x['importe'], 'n', 'ARS') if x['importe'] else '', escrito=para_escribir(x['importe']) if x['importe'] else '', vencido=x['vence'] < hoy) for x in lista],
        fechas=[dict(pk=f.pk, impuesto=f.impuesto, dia=f.dia, texto=mostrar(f.importe, 'n', 'ARS') if f.importe is not None else '', sola=familia(f.impuesto) in ('iva', 'iibb')) for f in suyas],
        sugeridos=[s for s in SUGERIDOS if familia(s) not in tiene], planes=planes), status=400 if error else 200)
