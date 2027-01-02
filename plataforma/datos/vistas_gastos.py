"""«Gastos»: cargar un gasto en un renglón, llevar la caja en efectivo y ver en qué se fue la plata cada mes."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Max, Min
from django.shortcuts import redirect, render
from django.utils import timezone

from . import models as m
from .gastos import CATEGORIAS, CONTEO, EFECTIVO, GASTO, INGRESO, OTROS, PASE, Caja, arqueos, leer_renglon, lleva_caja, saldos, vigentes
from .gestion import OTRA, SIN_CAJA, cuentas_de_pago, ya_figura
from .tablas import importe, mostrar
from .vistas import anotar, menu, ultimo_aviso
from .vistas_pagos import leer_envio, nombrar, pantalla_que_guarda, presentar

MESES_A_LA_VISTA = 6


def fecha_mes(texto, hoy):
    try:
        mes = date.fromisoformat(f'{texto}-01')
    except (TypeError, ValueError):
        return hoy.replace(day=1)
    return min(mes, hoy.replace(day=1))


def cajas_a_la_vista(cliente, hoy):
    """La de pesos siempre se puede abrir; la de dólares, solo si ya se contó alguna vez o si se pide."""
    lista = []
    for moneda in m.Moneda.values:
        if lleva_caja(cliente, moneda):
            conteos, movio = arqueos(cliente, moneda)
            por_dia = saldos(conteos, movio)
            ultimo = conteos[-1] if conteos else None
            hay = por_dia[max(por_dia)] if por_dia else None
            lista.append(dict(moneda=moneda, envio=uuid4(), nombre='Efectivo' if moneda == 'ARS' else 'Efectivo en dólares', hay=None if hay is None else importe(hay, moneda), negativo=hay is not None and hay < 0,
                              conto=ultimo and ultimo['conteo'], dias=ultimo and (hoy - ultimo['conteo'].dia).days,
                              diferencia=ultimo and ultimo['diferencia'] and dict(falta=ultimo['diferencia'] < 0, texto=mostrar(abs(ultimo['diferencia']), 'n', moneda))))
    return lista


def renglones(cliente, hoy, mes, cuentas):
    siguiente = (mes + timedelta(days=32)).replace(day=1)
    con_ticket = dict(m.Adjunto.objects.filter(cliente=cliente, origen='Gasto', borrado_en=None).values_list('clave', 'pk'))
    lista, sumas = [], defaultdict(lambda: defaultdict(Decimal))
    for g in vigentes(cliente).filter(dia__gte=mes, dia__lt=siguiente).select_related('creado_por').order_by('-dia', '-pk'):
        espera = [c for c in (g.cuenta, g.hacia) if c and c not in SIN_CAJA and not ya_figura(c, g.dia, cuentas, hoy)] if g.tipo != CONTEO else []
        lista.append(dict(pk=g.pk, dia=g.dia, concepto=g.concepto, categoria=g.categoria, tipo=g.tipo, cuenta=nombrar(g.cuenta, cuentas), hacia=g.hacia and nombrar(g.hacia, cuentas), por=g.creado_por,
                          texto=mostrar(g.importe, 'n', g.moneda), espera=bool(espera), ticket=con_ticket.get(str(g.pk))))
        if g.tipo == GASTO:
            sumas[g.moneda][g.categoria or OTROS] += g.importe
    por_categoria = []
    for moneda, suyas in sorted(sumas.items()):
        mayor = max(suyas.values())
        por_categoria.append(dict(moneda=moneda, total=mostrar(sum(suyas.values()), 'n', moneda),
                                  filas=[dict(nombre=n, texto=mostrar(v, 'n', moneda), ancho=max(int(v / mayor * 100), 1)) for n, v in sorted(suyas.items(), key=lambda x: -x[1])]))
    return lista, por_categoria


@pantalla_que_guarda('gastos')
def gastos(request, cliente, acceso):
    hoy, error, puesto, iguales, mismo, contando = timezone.localdate(), '', None, [], None, ''
    puede, caja = acceso.puede_guardar(m.Gasto, cliente), Caja(acceso, cliente)
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        accion, datos = request.POST.get('accion'), request.POST.dict()
        envio = leer_envio(datos.get('envio')) or uuid4()
        try:
            if accion == 'leer':
                leido = leer_renglon(cliente, datos.get('renglon'), cuentas_de_pago(cliente, hoy), hoy)
                puesto = dict(leido, dia=leido['dia'].isoformat(), importe='' if leido['importe'] is None else mostrar(leido['importe'], 'n').removesuffix(',00'), envio=uuid4())
            elif accion == 'guardar':
                puesto = dict(datos, envio=envio)
                g = caja.leer_gasto(datos)
                iguales, mismo = ([], None) if datos.get('igual') or m.Gasto.objects.filter(cliente=cliente, envio=envio).exists() else caja.ya_estan(g)
                if not iguales and not mismo:
                    nuevo = caja.cargar_gasto(g, envio, request.FILES.get('ticket'), caja.borrador(datos.get('borrador')))
                    return volver(request, cliente, f"{nuevo.concepto}: {mostrar(nuevo.importe, 'n', nuevo.moneda)}.", nuevo)
                if 'ticket' in request.FILES:  # El navegador no lo vuelve a mandar: se guarda mientras se contesta si es otro.
                    puesto['borrador'] = caja.adjuntar(request.FILES['ticket']).pk
            elif accion == 'contar':
                contando = datos.get('moneda', '')
                nuevo = caja.contar(datos, envio)
                ultimo = arqueos(cliente, nuevo.moneda)[0][-1]
                dice = f"Hay {mostrar(nuevo.importe, 'n', nuevo.moneda)} en la caja."
                if ultimo['diferencia']:
                    dice += f" {'Faltan' if ultimo['diferencia'] < 0 else 'Sobran'} {mostrar(abs(ultimo['diferencia']), 'n', nuevo.moneda)}."
                return volver(request, cliente, dice, nuevo)
            elif accion == 'quitar':
                g = caja.quitar_gasto(datos.get('gasto'))
                return volver(request, cliente, f'Quitado: {g.concepto}.')
            else:
                raise ValidationError('No se entiende qué querés hacer.')
        except ValidationError as e:
            error = e.messages[0]
    mes, cuentas = fecha_mes(request.GET.get('mes'), hoy), cuentas_de_pago(cliente, hoy)
    lista, por_categoria = renglones(cliente, hoy, mes, cuentas)
    limites = vigentes(cliente).aggregate(a=Min('dia'), b=Max('dia'))
    meses, este = [], hoy.replace(day=1)
    while limites['a'] and este >= limites['a'].replace(day=1) and len(meses) < MESES_A_LA_VISTA:
        meses.append(este)
        este = (este - timedelta(days=1)).replace(day=1)
    anotar(acceso, cliente, m.Gasto, len(lista))
    return render(request, 'datos/gastos.html', dict(menu(request, cliente, 'gastos'), hecho=ultimo_aviso(request), puede=puede, error=error, puesto=puesto, mismo=mismo, contando=contando,
        iguales=[presentar(f, hoy) for f in iguales], cajas=cajas_a_la_vista(cliente, hoy), lista=lista, por_categoria=por_categoria, mes=mes, meses=meses, categorias=list(CATEGORIAS), OTRA=OTRA,
        cuentas=[(k, c['nombre'] + (' en dólares' if c['moneda'] == 'USD' else '')) for k, c in sorted(cuentas.items(), key=lambda x: not x[0].endswith(EFECTIVO))],
        tipos=[(GASTO, 'Gasto'), (INGRESO, 'Ingreso'), (PASE, 'Pase entre cuentas')], ejemplo='nafta 45 mil, caja' if any(k.endswith(EFECTIVO) for k in cuentas) else 'nafta 45 mil'), status=400 if error else 200)


def volver(request, cliente, texto, gasto=None):
    request.session['hecho'] = dict(codigo=cliente.codigo, texto=texto, gasto=gasto and gasto.pk)
    return redirect('gastos', codigo=cliente.codigo)
