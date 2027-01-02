"""«Impuestos»: qué vence, qué está atrasado y cuánto toca de IVA y de Ingresos Brutos."""
import re
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import iibb, iva
from . import models as m
from .asientos import reunir
from .bancos import normalizar
from .compromisos import DIAS_LISTA, FISCAL, IMPUESTOS, anterior, fechas_listas
from .gestion import PAGOS, por_pagar
from .resumen import limites_mes, nombre_mes
from .tablas import importe, mostrar
from .vistas import anotar, menu, pantalla, ultimo_aviso
from .vistas_contador import pasar
from .vistas_iva import para_escribir, pesos
from .vistas_pagos import avisar, pantalla_que_guarda, redondos, secciones

MESES_A_LA_VISTA = 12
RENGLONES_LIBRES = 2


def es_impuesto(f):
    """Los de la lista y los que alguien cargó a mano nombrando uno."""
    return f['clase'] == 'Impuestos' or f['clase'] == 'Cargado a mano' and bool(re.search(FISCAL, normalizar(f"{f['quien']} {f['concepto']}")))


def grande(v):
    """Para los números de arriba: sin centavos. El exacto sale al pasar el mouse."""
    return dict(importe(v, 'ARS'), corto=importe(Decimal(v).quantize(Decimal(1), ROUND_HALF_UP), 'ARS')['corto'].removesuffix(',00'))


def porcentaje(v):
    texto = f'{Decimal(v):f}'
    return (texto.rstrip('0').rstrip('.') if '.' in texto else texto).replace('.', ',')


def cerrado(hoy):
    """El último mes que ya terminó: es el que se está por pagar."""
    return anterior(hoy.replace(day=1))


def del_iva(libros, mes):
    c = iva.cuentas(libros, mes)
    manda = c['dj'] or (c if c['hay_ventas'] and c['hay_compras'] else None)
    return manda and dict(importe=grande(manda['pagar'] or manda['tecnico'] + manda['libre']), pagar=bool(manda['pagar']), provisorio=not c['dj'] and (c['tecnico_anterior'] is None or not all(libros.entero(x, mes) for x in (iva.VENTAS, iva.COMPRAS))), presentado=bool(c['dj']))


def de_ingresos_brutos(cliente, libros, mes):
    c = iibb.cuentas(cliente, libros, mes)
    return dict(importe=grande(c['pagar'] or c['a_favor']), pagar=bool(c['pagar']), aparte=grande(c['a_favor']) if c['pagar'] and c['a_favor'] else None, provisorio=not c['completo']) if c['filas'] and c['ventas'] is not None else None


@pantalla('iva')
def impuestos(request, cliente, acceso):
    hoy = timezone.localdate()
    filas, libros, mes = [f for f in por_pagar(cliente, hoy) if es_impuesto(f)], iva.Libros(cliente), cerrado(hoy)
    dias = lambda f: (f['cuando'] - hoy).days if f['cuando'] else None
    numeros = [(nombre, redondos(suyas), len(suyas), malo) for nombre, suyas, malo in (
        ('Vencido', [f for f in filas if f['cuando'] and dias(f) < 0], True), ('Próximos 30 días', [f for f in filas if f['cuando'] and 0 <= dias(f) <= 30], False))]
    lista = fechas_listas(cliente).get(IMPUESTOS)
    anotar(acceso, cliente, m.Comprobante, len(filas))
    return render(request, 'datos/impuestos.html', dict(menu(request, cliente, 'impuestos', solapa='vence'), t=PAGOS, clase='impuestos', puede=acceso.puede_guardar(m.Marca, cliente), numeros=numeros, secciones=secciones(filas, hoy),
        mes=f'{mes:%Y-%m}', nombre_mes=nombre_mes(f'{mes:%Y-%m}').split()[0].lower(), tarjetas=[('IVA', 'iva', del_iva(libros, mes)), ('Ingresos Brutos', 'ingresos_brutos', de_ingresos_brutos(cliente, libros, mes))],
        lista=lista if lista and (hoy - lista).days > DIAS_LISTA else None))


def debitado(cliente, mes):
    """Lo que el banco sacó por Ingresos Brutos ese mes: retenciones y pagos, sin decir de qué provincia."""
    return -sum((f['importe'] for f in reunir(cliente, mes, iva.siguiente(mes)) if f['contra'] == 'Ingresos brutos' and f['moneda'] == 'ARS'), iibb.CERO)


def para_mostrar(filas, puesto, hay_ventas):
    """Los renglones del formulario. Después de un error vuelve lo que la persona había escrito."""
    if puesto:
        return [dict(provincia=p, escrito_reparto=r, escrito_alicuota=a, escrito_retenido=t, escrito_antes=x) for p, r, a, t, x in puesto]
    lista = [dict(provincia=f['provincia'], escrito_reparto=porcentaje(f['reparto']), escrito_alicuota=porcentaje(f['alicuota']), escrito_retenido=para_escribir(f['retenido']),
                  escrito_antes=(para_escribir(f['antes']) or '0') if f['antes_escrito'] else '', sugerido=mostrar(f['antes'], 'n', 'ARS').replace('$ ', '') if f['antes'] is not None else 'Falta',
                  **(dict(impuesto=pesos(f['impuesto']), resultado=pesos(f['pagar'] or f['a_favor']), a_favor=bool(f['a_favor'])) if hay_ventas else {})) for f in filas]
    return lista + [dict(provincia='', escrito_reparto='' if lista else '100')] * (1 if lista else RENGLONES_LIBRES)


@pantalla_que_guarda('iva')
def ingresos_brutos(request, cliente, acceso):
    hoy, error, puesto, puede = timezone.localdate(), '', None, acceso.puede_guardar(m.IngresosBrutosMes, cliente)
    meses, mes = [], hoy.replace(day=1)
    while len(meses) < MESES_A_LA_VISTA:
        meses.append(f'{mes:%Y-%m}')
        mes = anterior(mes)
    pedido = request.GET.get('mes')
    elegido = pedido if pedido in meses else f'{cerrado(hoy):%Y-%m}'
    mes = limites_mes(elegido)[0]
    libros = iva.Libros(cliente)
    c = iibb.cuentas(cliente, libros, mes)
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        columnas = [request.POST.getlist(k)[:len(iibb.PROVINCIAS) + RENGLONES_LIBRES] for k in ('provincia', 'reparto', 'alicuota', 'retenido', 'antes')]
        try:
            if pedido != elegido or len({len(x) for x in columnas}) != 1:
                raise ValidationError('No se entendió de qué mes es. Volvé a abrir la pantalla.')
            if iibb.CargadorIngresosBrutos(acceso, cliente).guardar(mes, list(zip(*columnas)), request.POST.get('ventas'), [dict(x) for x in c['filas']]):
                avisar(request, 'Guardado.')
            return redirect(reverse('ingresos_brutos', args=[cliente.codigo]) + f'?mes={elegido}')
        except ValidationError as e:
            error, puesto = e.messages[0], list(zip(*columnas))
    anotar(acceso, cliente, m.IngresosBrutosMes, len(c['filas']))
    banco = debitado(cliente, mes) if c['filas'] else iibb.CERO
    sale, _ = iibb.vendido(cliente, libros, mes)
    return render(request, 'datos/ingresos_brutos.html', dict(menu(request, cliente, 'impuestos', solapa='iibb'), **pasar(meses, elegido, hoy), hecho=ultimo_aviso(request), error=error, puede=puede, c=c,
        pagar=grande(c['pagar']), a_favor=grande(c['a_favor']), impuesto=grande(c['impuesto']), retenido=grande(c['retenido']), ventas=grande(c['ventas']) if c['ventas'] is not None else None,
        banco=pesos(banco) if banco > 0 else '', proximo=nombre_mes(f'{iva.siguiente(mes):%Y-%m}').split()[0].lower(), provincias=iibb.PROVINCIAS, renglones=para_mostrar(c['filas'], puesto, c['ventas'] is not None),
        ventas_escritas=request.POST.get('ventas', '') if puesto else ('' if c['ventas_a_mano'] is None else para_escribir(c['ventas_a_mano']) or '0'), ventas_sugeridas='Falta' if sale is None else pesos(sale).replace('$ ', '')), status=400 if error else 200)
