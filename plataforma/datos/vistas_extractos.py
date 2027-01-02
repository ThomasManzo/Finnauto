"""«Extractos»: subir el del banco, mirar qué trae y recién ahí sumarlo."""
import logging
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import content_disposition_header

from . import models as m
from .bancos import nombre_banco
from .cruce import preparar
from .extractos import TIPOS, Cargador, comparar, cuentas_de, vigentes
from .inicio import importe, reconocer
from .tablas import mostrar
from .vistas import anotar, menu, pantalla, ultimo_aviso
from .vistas_pagos import avisar, pantalla_que_guarda

A_LA_VISTA = 12


def pesos(cuanto):
    return mostrar(cuanto, 'n', 'ARS')


def base(request, cliente, acceso):
    return dict(menu(request, cliente, 'inicio'), hecho=ultimo_aviso(request), puede=acceso.puede_guardar(m.Extracto, cliente))


def rotulo(x):
    return dict(reconocer(nombre_banco(x.banco)), numero=x.cuenta)


@pantalla_que_guarda('extractos')
def extractos(request, cliente, acceso):
    error = ''
    if request.method == 'POST':
        if not acceso.puede_guardar(m.Extracto, cliente):
            raise PermissionDenied
        try:
            if 'archivo' not in request.FILES:
                raise ValidationError('Elegí un archivo.')
            return redirect('extracto', codigo=cliente.codigo, pk=Cargador(acceso, cliente).subir(request.FILES['archivo']).pk)
        except ValidationError as e:
            error = e.messages[0]
    cargados = [dict(x=x, c=rotulo(x), saldo=pesos(x.saldo), negativo=x.saldo < 0) for x in vigentes(cliente).defer('contenido', 'movimientos', 'saldos').select_related('creado_por').order_by('-cargado_en')]
    anotar(acceso, cliente, m.Extracto, len(cargados))
    return render(request, 'datos/extractos.html', dict(base(request, cliente, acceso), error=error, cargados=cargados), status=400 if error else 200)


def buscar(request, cliente, pk):
    x = m.Extracto.objects.filter(cliente=cliente, pk=pk, borrado_en=None).first()
    if x is None or not x.cargado_en and x.creado_por_id != request.user.pk:  # Una vista previa la ve solo quien la subió.
        raise Http404
    return x


@pantalla_que_guarda('extractos')
def extracto(request, cliente, acceso, pk):
    x, error, puesta = buscar(request, cliente, pk), '', request.POST.get('otra') or request.POST.get('cuenta')
    cargador = Cargador(acceso, cliente)
    if request.method == 'POST':
        if not acceso.puede_guardar(m.Extracto, cliente):
            raise PermissionDenied
        try:
            if request.POST.get('accion') == 'quitar':
                cargador.quitar(x)
                avisar(request, f'Se quitó el extracto de {nombre_banco(x.banco)}.')
            elif request.POST.get('accion') == 'cargar':
                x = cargador.cargar(x, puesta)
                avisar(request, f"{nombre_banco(x.banco)} quedó al {x.hasta:%d/%m/%Y}: se {'sumó un movimiento' if x.agrego == 1 else f'sumaron {x.agrego} movimientos'}.")
            elif request.POST.get('accion') == 'vencimiento':  # Los movimientos ya habían llegado solos: lo único nuevo es la fecha.
                x.cuenta = cargador.elegir(x, puesta)
                if comparar(cliente, x, x.cuenta)['ajena']:
                    raise ValidationError('Los saldos no coinciden con los que ya hay de esa cuenta. Fijate si es de otra.')
                if cargador.anotar_vencimiento(x):
                    avisar(request, f'Quedó anotado cuándo vence el descubierto de {nombre_banco(x.banco)}.')
                return redirect('descubiertos', codigo=cliente.codigo)
            else:
                raise ValidationError('No se entendió qué hacer.')
            rehacer_cruce(cliente)
            return redirect('extractos', codigo=cliente.codigo)
        except ValidationError as e:
            error = e.messages[0]
            x.refresh_from_db()
    conocidas = [] if x.cargado_en or x.con_numero else list(cuentas_de(cliente, x.banco).values())
    # Con una sola cuenta conocida se compara contra esa: la persona igual la ve y la puede cambiar.
    cuenta = x.cuenta if x.con_numero or x.cargado_en else puesta if puesta in conocidas else x.cuenta or (conocidas[0] if len(conocidas) == 1 else '')
    hay = comparar(cliente, x, cuenta) if not x.cargado_en else None
    nada = bool(hay and cuenta and not hay['nuevos'] and not hay['dias_nuevos'])
    x.cuenta = cuenta  # Lo que se muestra es de la cuenta elegida. No se guarda.
    if hay and hay['ajena'] and not error:
        error = 'Los saldos no coinciden con los que ya hay de esa cuenta. Fijate si es de otra.'
    movs = x.movimientos[::-1]  # Lo último arriba.
    entro, salio = (sum((Decimal(d['importe']) for d in movs if (Decimal(d['importe']) > 0) is signo), Decimal(0)) for signo in (True, False))
    filas = [dict(d, texto=pesos(Decimal(d['importe'])), sale=d['importe'].startswith('-'), dia=f"{d['fecha'][8:]}/{d['fecha'][5:7]}/{d['fecha'][:4]}") for d in movs]
    anotar(acceso, cliente, m.Extracto, 1)
    acuerdo = x.acuerdo and dict(texto=pesos(Decimal(x.acuerdo['importe'])), vence=date.fromisoformat(x.acuerdo['vence']))
    return render(request, 'datos/extracto.html', dict(base(request, cliente, acceso), x=x, acuerdo=acuerdo, anota=bool(nada and cargador.acuerdo_a_anotar(x)), c=rotulo(x), error=error, saldo=importe(x.saldo, 'ARS'), negativo=x.saldo < 0, entro=importe(entro, 'ARS'), salio=importe(-salio, 'ARS'), filas=filas[:A_LA_VISTA], resto=filas[A_LA_VISTA:], hay=hay,
        nada=nada, frena=bool(x.con_numero and (nada or hay and hay['ajena'])), nueva=bool(x.con_numero and hay and cuenta not in cuentas_de(cliente, x.banco).values()), conocidas=conocidas, cuenta=cuenta, puesta=puesta,
        hueco=hay and hay['hueco'] and dict(hay['hueco'], texto=pesos(abs(hay['hueco']['importe'])))), status=400 if request.method == 'POST' else 200)


def rehacer_cruce(cliente):
    """El aviso de «Bancos y Tango» cambia con los movimientos nuevos. Si no se puede ahora, se rehace en la próxima tanda."""
    try:
        preparar(cliente)
    except Exception:
        logging.getLogger(__name__).exception('No se pudo rehacer el cruce')


@pantalla('extractos')
def archivo(request, cliente, acceso, pk):
    x = buscar(request, cliente, pk)
    contenido = bytes(x.contenido)
    anotar(acceso, cliente, m.Extracto, 1, 'descarga')
    return HttpResponse(contenido, content_type=next(tipo for firma, _, tipo in TIPOS if contenido.startswith(firma)), headers={'Content-Disposition': content_disposition_header(True, x.nombre)})
