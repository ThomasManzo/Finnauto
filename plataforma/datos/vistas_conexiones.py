"""«Conexiones»: qué sistemas entran, cómo están y lo que se puede hacer con cada uno."""
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from . import asistentes, computadoras as equipos, models as m, permisos, traer
from .bajadas import Fallo, trabajando
from .conexiones import SISTEMAS, Conector, activas, aplicaciones, con_permiso, panel_de, propia, situacion, usa
from .conexiones import conexiones as todas
from .inicio import reconocer
from .vistas import anotar, menu, ultimo_aviso
from .vistas_pagos import avisar, pantalla_que_guarda

VENCIO = 'link de nuevo'  # Así terminan los motivos cuando el permiso no sirve más.
CORTADO = (VENCIO, 'Falta autorizar')
HECHO = {'prender': 'Se están trayendo los datos de {}.', 'actualizar': 'Se está actualizando {}.', 'pausar': '{} quedó en pausa.', 'desconectar': 'Se desconectó {}.'}


def base(request, cliente, acceso):
    return dict(menu(request, cliente), hecho=ultimo_aviso(request), puede=acceso.puede_guardar(m.Bajada, cliente))


@pantalla_que_guarda('conexiones')
def conexiones(request, cliente, acceso):
    carpetas = traer.se_puede(cliente)
    if request.method == 'POST':
        if not carpetas or not acceso.puede_guardar(m.Bajada, cliente):
            raise PermissionDenied
        traer.traer_ya(cliente)
        acceso._registrar('carpetas_actualizadas', m.Bajada, cliente_id=cliente.pk)
        avisar(request, 'Se están trayendo los datos.')
        return redirect('conexiones', codigo=cliente.codigo)
    filas, sumar = todas(cliente)
    for f in filas + sumar:
        f['c'] = dict(reconocer(f['nombre']), caja=f['nombre'] == 'Cajas')
    anotar(acceso, cliente, m.Bajada, len(filas))
    contexto = base(request, cliente, acceso)
    en_curso = carpetas and traer.trayendo()
    return render(request, 'datos/conexiones.html', dict(contexto, preguntar=asistentes.puede(acceso, cliente), carpetas=carpetas, en_curso=en_curso, problemas=traer.problemas(cliente) if carpetas and acceso.es_interno() else [], filas=filas, sumar=sumar if contexto['puede'] else [], al_dia=sum(f['color'] == 'verde' for f in filas),
                  peor=next((c for c in ('rojo', 'amarillo') if any(f['color'] == c for f in filas)), 'verde'), actualizando=en_curso or any(f['estado'] in ('Actualizando', 'En cola') for f in filas)))


@pantalla_que_guarda('conexiones')
def computadoras(request, cliente, acceso):
    """Qué computadoras mandan archivos. Es del equipo de finauto: hay que instalarles el programa."""
    if not acceso.es_interno() or not acceso.puede_guardar(m.Bajada, cliente):
        raise Http404
    puesto, error = {}, ''
    if request.method == 'POST':
        quien, nombre = dict(usuario=request.user, request=request), request.POST.get('nombre', '')
        try:
            if request.POST.get('accion') == 'apagar':
                equipos.apagar(cliente, nombre, **quien)
                avisar(request, f'Se apagó {nombre}: ya no puede mandar nada.')
            else:
                puesto = dict(nombre=nombre, huella=request.POST.get('huella', '').strip().lower(), tipos=request.POST.getlist('tipos'))
                equipos.habilitar(cliente, **puesto, **quien)
                avisar(request, f"Quedó habilitada {' '.join(nombre.split())}.")
            return redirect('computadoras', codigo=cliente.codigo)
        except Fallo as fallo:
            error = str(fallo)
    filas = [dict(nombre=l.nombre, pk=l.pk, partes=[(equipos.TIPOS.get(t, t), l.contactos.get(t) and parse_datetime(l.contactos[t]), t in l.con_problemas) for t in l.tipos])
             for l in m.LlaveEnvio.objects.filter(cliente=cliente, activa=True).order_by('nombre')]
    anotar(acceso, cliente, m.LlaveEnvio, len(filas))
    return render(request, 'datos/computadoras.html', dict(base(request, cliente, acceso), filas=filas, tipos=equipos.TIPOS.items(), puesto=puesto, error=error), status=400 if error else 200)


@sensitive_post_parameters('codigo')
@sensitive_variables()
@pantalla_que_guarda('conexiones')
def conexion(request, cliente, acceso, sistema):
    if sistema not in SISTEMAS:
        raise Http404
    nombre, error = SISTEMAS[sistema][0], ''
    if request.method == 'POST':
        conector, accion = Conector(acceso, cliente), request.POST.get('accion')
        try:
            if accion == 'autorizar':
                conector.autorizar(sistema, request.POST.get('codigo', ''))
                return redirect('conexion', codigo=cliente.codigo, sistema=sistema)
            if accion not in HECHO:
                raise Fallo('No se entendió qué hacer.')
            getattr(conector, accion)(sistema)
            avisar(request, HECHO[accion].format(nombre))
            return redirect('conexiones', codigo=cliente.codigo)
        except Fallo as fallo:
            error = str(fallo)
            if accion == 'autorizar' and VENCIO in error:
                error = 'Ese código venció o ya se usó. Entrá de nuevo y copiá el que te da.'
            elif 'HTTP' in error and not acceso.es_interno():
                error = f'{nombre} no aceptó la conexión. Avisale a finauto.'
    permitidos, apps, prendidas = con_permiso(cliente), aplicaciones(), activas(cliente)
    bajadas = {b.fuente: b for b in m.Bajada.objects.filter(cliente=cliente)}
    s = situacion(sistema, panel_de(cliente), permitidos, bajadas, trabajando(cliente))
    if s is None and sistema in permisos.FUENTES and sistema not in apps:
        raise Http404  # Todavía no se puede conectar desde acá.
    quien = {}
    if sistema in permitidos:
        try:
            quien = permisos.resumen(permisos.leer(cliente, sistema))
        except Fallo as fallo:
            error = error or str(fallo)
    # Lo que no baja porque le falta otro sistema se dice con el enlace para conectarlo.
    faltan = [(texto, otro, f'{SISTEMAS[otro][0]} está en pausa' if otro in permitidos else f'Falta conectar {SISTEMAS[otro][0]}')
              for f, texto in SISTEMAS[sistema][1].items() if f not in prendidas for otro in sorted(usa(f) - {sistema}) if propia(otro) not in prendidas
              if s and (s['prendido'] or sistema in permitidos) and otro in apps]
    entrar = ''
    if acceso.puede_guardar(m.Bajada, cliente) and sistema in apps:
        try:
            entrar = permisos.link(sistema)
        except Fallo:  # Sin la clave de cifrado no se puede armar el link, pero la ficha se ve igual.
            error = error or f'Ahora no se puede conectar {nombre}. Avisale a finauto.'
    cortado = any(b.activa and b.fallos_seguidos and nombre in b.motivo and any(c in b.motivo for c in CORTADO) for b in bajadas.values())
    listo = s is not None and not s['prendido'] and (sistema in permitidos or sistema not in permisos.FUENTES)
    anotar(acceso, cliente, m.Bajada, 1)
    contexto = base(request, cliente, acceso)
    return render(request, 'datos/conexion.html', dict(contexto, s=s, sistema=sistema, nombre=nombre, c=reconocer(nombre), error=error, quien=quien.get('nombre') or quien.get('cuenta') or '',
        faltan=faltan, cortado=cortado, listo=listo or s is None and sistema not in permisos.FUENTES, pausada=bool(s and s['estado'] == 'En pausa'), entrar=entrar,
        abrir=cortado or sistema not in permitidos and not (s and s['partes']), conectado=sistema in permitidos), status=400 if request.method == 'POST' else 200)
