"""«IVA»: subir lo que da ARCA, ver cuánto queda a pagar o a favor cada mes y qué facturas no cierran."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header

from . import models as m
from .conectores.libro_arca import SIN_CREDITO
from .iva import ARCHIVOS, CERO, COMPRAS, DECLARACION, VENTAS, CargadorArca, Libros, clase, controlar_compras, controlar_ventas, cuentas, siguiente, signo, vigentes
from .resumen import limites_mes, nombre_mes
from .tablas import importe, mostrar
from .vistas import anotar, menu, pantalla, ultimo_aviso
from .vistas_contador import pasar
from .vistas_pagos import avisar, pantalla_que_guarda

NOMBRES = {VENTAS: 'Ventas', COMPRAS: 'Compras', DECLARACION: 'Declaración'}


def pesos(v):
    return mostrar(v, 'n', 'ARS')


def para_escribir(v):
    return pesos(v).replace('$ ', '') if v else ''


def volver(cliente, mes=''):
    return redirect(reverse('iva', args=[cliente.codigo]) + (f'?mes={mes}' if mes else ''))


def subir(cargador, archivos):
    """Se leen todos aunque uno falle. Devuelve (lo que se cargó, lo que no)."""
    if not archivos:
        raise ValidationError('Elegí un archivo.')
    if len(archivos) > ARCHIVOS:
        raise ValidationError(f'Subí hasta {ARCHIVOS} archivos por vez.')
    cargados, errores = [], []
    for a in archivos:
        try:
            cargados.append(cargador.subir(a))
        except ValidationError as e:
            errores.append(f'{a.name}: {e.messages[0]}')
    return cargados, errores


def contar(libro, nuevo):
    que = f"{NOMBRES[libro.lado]} de {nombre_mes(f'{libro.desde:%Y-%m}').lower()}"
    if not nuevo:
        return f'{que}: ya estaba'
    return que if libro.lado == DECLARACION else f"{NOMBRES[libro.lado]} del {libro.desde:%d/%m} al {libro.hasta:%d/%m}: {len(libro.datos)} comprobante{'s' * (len(libro.datos) != 1)}"


def renglones(c):
    """La cuenta, y al lado lo presentado si está."""
    dj = c['dj'] or {}
    lista = [('Facturas de venta', c['facturado'], None, ''), ('Notas de crédito recibidas', c['notas_recibidas'], None, ''), ('IVA de ventas', c['debito'], dj.get('debito'), 'termino'),
             ('Facturas de compra', c['comprado'], None, ''), ('Notas de crédito hechas', c['notas_hechas'], None, ''), ('Aduana', c['importacion'], None, 'importacion'), ('IVA de compras', c['credito'], dj.get('credito'), 'termino'),
             ('A favor del mes anterior', c['tecnico_anterior'], None, ''), ('De libre disponibilidad', c['libre_anterior'], None, ''), ('Retenciones y percepciones', c['a_cuenta'], dj.get('a_cuenta'), 'a_cuenta')]
    return [dict(nombre=n, texto='Sin dato' if v is None else pesos(v), presentado=None if p is None else pesos(p), difiere=p is not None and p != v and pesos(v - p), clase=k if k == 'termino' else '', campo=k if k != 'termino' else '', escrito=para_escribir(v) if k and k != 'termino' else '')
            for n, v, p, k in lista]


def comprobante(x):
    return dict(x, clase=clase(x['tipo']), texto=pesos(x['total'] * signo(x['tipo'])), numero=f"{x['punto']:04d}-{x['numero']:08d}")


@pantalla_que_guarda('iva')
def iva(request, cliente, acceso):
    hoy, errores, puede = timezone.localdate(), [], acceso.puede_guardar(m.LibroArca, cliente)
    libros = Libros(cliente)
    meses = [f'{x:%Y-%m}' for x in reversed(libros.meses())]
    pedido = request.GET.get('mes')
    elegido = pedido if pedido in meses else (meses[:1] or [''])[0]
    if request.method == 'POST':
        if not puede:
            raise PermissionDenied
        cargador = CargadorArca(acceso, cliente)
        try:
            if request.POST.get('accion') == 'quitar':
                if libro := cargador.quitar(request.POST.get('libro')):
                    avisar(request, f'Se quitó {libro.nombre}.')
                return volver(cliente, elegido)
            if request.POST.get('accion') == 'anotar':
                if not elegido or pedido != elegido:  # Si alguien quitó los archivos de ese mes, no se guarda en otro.
                    raise ValidationError('Ese mes no tiene comprobantes cargados. Fijate el mes y volvé a guardar.')
                if cargador.anotar(primero(elegido), request.POST):
                    avisar(request, 'Guardado.')
                return volver(cliente, elegido)
            cargados, errores = subir(cargador, request.FILES.getlist('archivo'))
            if cargados:
                avisar(request, ' · '.join(contar(*x) for x in cargados))
            if not errores:
                return volver(cliente, f'{max(x.desde for x, _ in cargados):%Y-%m}')
            libros = Libros(cliente)  # Los que entraron ya se ven, aunque otro haya fallado.
            meses = [f'{x:%Y-%m}' for x in reversed(libros.meses())]
            elegido = elegido or (meses[:1] or [''])[0]
        except ValidationError as e:
            errores = [e.messages[0]]
    contexto = dict(menu(request, cliente, 'impuestos', solapa='iva'), hecho=ultimo_aviso(request), errores=errores, puede=puede, hay=bool(meses),
                    archivos=[dict(x=a, que=NOMBRES[a.lado], cuantos=len(a.datos) if a.lado != DECLARACION else 0) for a in reversed(libros.archivos)])
    if elegido:
        contexto.update(pasar(meses, elegido, hoy), **del_mes(cliente, libros, primero(elegido)))
    anotar(acceso, cliente, m.LibroArca, len(libros.archivos))
    return render(request, 'datos/iva.html', contexto, status=400 if errores else 200)


def primero(mes):
    return limites_mes(mes)[0]


def del_mes(cliente, libros, mes):
    c = cuentas(libros, mes)
    ventas, compras = libros.del_mes(VENTAS, mes), libros.del_mes(COMPRAS, mes)
    control, (recibidas, pagos) = controlar_ventas(cliente, libros, mes), controlar_compras(cliente, libros, mes)
    favor, dj = c['tecnico'] + c['libre'], c['dj']
    manda = dj or c  # Lo presentado es lo que vale; la cuenta de al lado muestra la diferencia.
    # Si lo que falta es justo el IVA de una sola factura, se dice cuál.
    no_tomada = [x for x in compras if c['dj'] and x['iva'] and x['tipo'] not in SIN_CREDITO and signo(x['tipo']) == 1 and x['iva'] == c['credito'] - c['dj']['credito']]
    suma = lambda filas, campo: pesos(sum((f[campo] for f in filas), CERO))
    return dict(c=c, cuenta=renglones(c), resultado=importe(manda['pagar'] or manda['tecnico'] + manda['libre'], 'ARS'), a_pagar=bool(manda['pagar']), calculado=pesos(c['pagar'] or favor), calculado_a_pagar=bool(c['pagar']), presentado=dj and pesos(dj['pagar'] or dj['tecnico'] + dj['libre']), proximo=nombre_mes(f'{siguiente(mes):%Y-%m}').split()[0].lower(),
                debito=importe(c['debito'], 'ARS'), credito=importe(c['credito'], 'ARS'), provisorio=c['tecnico_anterior'] is None or not all(libros.entero(x, mes) for x in (VENTAS, COMPRAS)), de_antes=None if c['tecnico_anterior'] is None else importe(c['tecnico_anterior'] + c['libre_anterior'], 'ARS'),
                ventas_hasta=ventas[-1]['fecha'] if ventas else None, compras_hasta=compras[-1]['fecha'] if compras else None,
                sin_venta=[dict(x, texto=pesos(x['total']), clientes=sorted({f['nombre'] or 'Consumidor final' for f in x['facturas']}), numeros=[f"{f['punto']:04d}-{f['numero']:08d}" for f in x['facturas']]) for x in control['sin_venta']],
                cuantas_sin_venta=sum(x['cantidad'] for x in control['sin_venta']), suma_sin_venta=pesos(sum((x['total'] * x['cantidad'] for x in control['sin_venta']), CERO)),
                sin_factura=[dict(dia=v['dia'], canal=v['venta'].get_canal_display(), codigo='' if v['venta'].canal == m.Venta.Canal.MOSTRADOR else v['venta'].id_externo, texto=pesos(v['bruto'])) for v in sorted(control['sin_factura'], key=lambda v: -v['bruto'])], suma_sin_factura=suma(control['sin_factura'], 'bruto'),
                salteados=control['salteados'], no_tomada=comprobante(no_tomada[0]) if len(no_tomada) == 1 else None, recibidas=[comprobante(x) for x in recibidas],
                pagos=[dict(p, texto=pesos(p['total'])) for p in pagos], suma_pagos=suma(pagos, 'total'))


@pantalla('iva')
def archivo(request, cliente, acceso, pk):
    libro = vigentes(cliente).filter(pk=pk).first()
    if libro is None:
        raise Http404
    contenido = bytes(libro.contenido)
    tipo = 'application/pdf' if contenido.startswith(b'%PDF-') else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if contenido.startswith(b'PK') else 'text/csv; charset=utf-8'
    anotar(acceso, cliente, m.LibroArca, 1, 'descarga')
    return HttpResponse(contenido, content_type=tipo, headers={'Content-Disposition': content_disposition_header(True, libro.nombre)})
