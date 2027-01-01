"""Las solapas de Cash flow: «Esperado y real», «Deuda», «Dólares» y «Contado o cheque»."""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.shortcuts import render
from django.utils import timezone

from . import models as m
from .deuda import contado_o_cheque, costo, en_dolares, en_rojo, prestamos
from .gestion import leer_importe
from .inicio import dia_corto, dolares as cotizaciones
from .seguimiento import PLAZOS, comparar, elegir
from .tablas import importe, mostrar
from .vistas import anotar, menu, pantalla
from .vistas_impuestos import grande, porcentaje
from .vistas_pagos import pantalla_que_guarda

CENTAVO = Decimal('0.01')
pesos = lambda v: mostrar(v.quantize(CENTAVO, ROUND_HALF_UP), 'n', 'ARS')


def una_tasa(v):
    return porcentaje(v.quantize(Decimal('0.1'), ROUND_HALF_UP)) + ' %'


@pantalla('caja')
def esperado(request, cliente, acceso):
    hoy, pedido = timezone.localdate(), request.GET.get('dias', '')
    plazo = int(pedido) if pedido in map(str, PLAZOS) else PLAZOS[0]
    foto = elegir(cliente, hoy, plazo)
    c = foto and comparar(cliente, hoy, foto)
    if c and not c.get('esperando'):
        listas = [dict(titulo=t, suma=grande(c[s]), filas=[(q, pesos(v)) for q, v in c[k]]) for t, k, s in (('Tenía que entrar y no entró', 'no_entro', 'suma_no_entro'), ('Había que pagar y no se pagó', 'no_salio', 'suma_no_salio')) if c[k]]
        c = dict(c, listas=listas, numeros=[('Se esperaba', grande(c['esperado']), ''), ('Hay', grande(c['real']), ''), ('Diferencia', grande(c['diferencia']), 'rojo' if c['diferencia'] < 0 else 'verde')], otros=grande(c['otros']) if abs(c['otros']) >= 1 else None)
    anotar(acceso, cliente, m.FotoCaja, 1 if foto else 0)
    return render(request, 'datos/esperado.html', dict(menu(request, cliente, 'caja', solapa='esperado'), c=c, plazo=plazo, plazos=PLAZOS, primera=m.FotoCaja.objects.filter(cliente=cliente).order_by('dia').values_list('dia', flat=True).first()))


@pantalla('caja')
def deuda(request, cliente, acceso):
    hoy = timezone.localdate()
    lista, rojo, (costos, meses) = prestamos(cliente, hoy), en_rojo(cliente, hoy), costo(cliente, hoy)
    suma = lambda campo: sum((p[campo] for p in lista), Decimal(0))
    total_mes = [sum((v[n] for _, v in costos), Decimal(0)) for n in range(len(meses))]
    numeros = [('Préstamos', grande(suma('total')), f"{len(lista)} préstamo{'s' * (len(lista) != 1)}", '')] * bool(lista) + [('Cuotas vencidas', grande(suma('vencido')), f"{sum(p['vencidas'] for p in lista)} cuotas", 'rojo')] * bool(suma('vencido')) + [
        ('Descubierto usado', grande(sum((c['usa'] for c in rojo), Decimal(0))), ', '.join(c['nombre'] for c in rojo), 'rojo')] * bool(rojo) + [
        ('Costo por mes', grande(sum(total_mes, Decimal(0)) / max(len(meses), 1)), f"promedio de {len(meses)} mes{'es' * (len(meses) > 1)}, sin las cuotas", '')] * bool(costos)
    from .resumen import nombre_mes
    anotar(acceso, cliente, m.Carga, len(lista))
    return render(request, 'datos/deuda.html', dict(menu(request, cliente, 'caja', solapa='deuda'), numeros=numeros,
        prestamos=[dict(p, texto=pesos(p['total']), texto_capital=pesos(p['capital']) if p['capital'] else '', texto_interes=pesos(p['interes']) if p['interes'] else '', texto_vencido=pesos(p['vencido']) if p['vencido'] else '',
                        texto_proxima=pesos(p['proxima']['importe']) if p['proxima'] else '', texto_tasa=una_tasa(p['tasa']) if p['tasa'] else '') for p in lista],
        rojo=[dict(c, texto=pesos(c['usa'])) for c in rojo], costos=[(n, [pesos(x) for x in v]) for n, v in costos], total_mes=[pesos(x) for x in total_mes], meses=[nombre_mes(f'{x:%Y-%m}').split()[0] for x in meses]))


@pantalla('caja')
def dolares(request, cliente, acceso):
    hoy = timezone.localdate()
    d = en_dolares(cliente, hoy)
    oficial = next((x['fila'] for x in cotizaciones(cliente, hoy) if x['tipo'] == 'oficial' and x['fila'].venta), None)
    usd = lambda v: dict(importe(v, 'USD'), corto=importe(v, 'USD')['corto'].removesuffix(',00'))
    if d:
        d = dict(d, numeros=[('Hay que pagar', usd(d['total']), '')] + ([] if d['hay'] is None else [('Hay', usd(d['hay']), ''), ('Faltan', usd(d['faltan']), 'rojo' if d['faltan'] else 'verde')]), en_pesos=grande((d['total'] if d['hay'] is None else d['faltan']) * oficial.venta) if oficial and d['faltan'] != 0 else None,
                 filas=[dict(f, texto=mostrar(f['importe'], 'n', 'USD'), texto_queda='' if f['queda'] is None else mostrar(abs(f['queda']), 'n', 'USD'), falta=f['queda'] is not None and f['queda'] < 0) for f in d['filas']])
    anotar(acceso, cliente, m.Carga, len(d['filas']) if d else 0)
    return render(request, 'datos/dolares.html', dict(menu(request, cliente, 'caja', solapa='dolares'), d=d, oficial=oficial and mostrar(oficial.venta, 'n', 'ARS')))


@pantalla_que_guarda('caja')
def contado(request, cliente, acceso):
    """Una calculadora: no guarda nada. Va por POST para que los importes no queden en la dirección."""
    hoy, error, r, puesto = timezone.localdate(), '', None, request.POST
    if puesto:
        try:
            total, descuento, tasa = leer_importe(puesto.get('importe')), leer_importe(puesto.get('descuento'), 'el descuento'), leer_importe(puesto.get('tasa'), 'cuánto te cuesta la plata')
            dias = puesto.get('dias', '')
            if not dias.isascii() or not dias.isdigit() or not 1 <= int(dias) <= 720:
                raise ValidationError('Revisá a cuántos días es el cheque.')
            if descuento >= 100 or tasa > 1000:
                raise ValidationError('Revisá los porcentajes.')
            r = contado_o_cheque(total, descuento, int(dias), tasa, hoy + timedelta(days=int(dias)))
            from .caja_futura import mas_justo, previsto
            dias_caja = previsto(cliente, hoy)
            if dias_caja:
                justo = mas_justo([dict(d, termina=d['termina'] - r['contado']) for d in dias_caja])
                r['justo'] = dict(grande(justo['termina']), cuando='hoy' if justo['fecha'] == hoy else f"el {dia_corto(justo['fecha'])}")
            r.update({k: grande(r[k]) for k in ('contado', 'cheque', 'valor_cheque', 'ahorra')}, equivale=una_tasa(r['equivale']), es_contado=r['conviene'] == 'contado')
        except ValidationError as e:
            error = e.messages[0]
    anotar(acceso, cliente, m.Cliente, 0)
    return render(request, 'datos/contado.html', dict(menu(request, cliente, 'caja', solapa='contado'), r=r, error=error, puesto=puesto), status=400 if error else 200)
