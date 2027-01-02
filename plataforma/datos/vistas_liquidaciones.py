"""«Liquidaciones», una solapa de «Ventas»: lo que Mercado Libre tenía que pagar contra lo que Mercado Pago liberó."""

from django.shortcuts import render
from django.utils import timezone

from . import models as m
from .liquidaciones import del_mes, meses, retenido_hoy
from .vistas import anotar, menu, pantalla
from .vistas_contador import pasar
from .vistas_impuestos import grande
from .vistas_iva import pesos

MOSTRAR = 100
MOTIVOS = {'menos': 'Entró de menos', 'demora': 'Sin liberar'}
POR_QUE = {'reclamo': 'Reclamo', 'devolucion': 'Devolución'}


@pantalla('ventas')
def liquidaciones(request, cliente, acceso):
    hoy, lista = timezone.localdate(), meses(cliente)
    contexto = dict(menu(request, cliente, 'ventas', solapa='liquidaciones'), con_liquidaciones=bool(lista))
    if lista:
        pedido = request.GET.get('mes')
        elegido = pedido if pedido in lista else lista[0]
        r = del_mes(cliente, elegido, hoy)
        s, n = r['suma'], r['cuantas']
        cuenta = [('Vendido', s['vendido'], ''), ('Cargos de venta', s['cargos'], ''), ('Envíos, descuentos y otros', s['otros'], ''), ('Tenía que entrar', s['esperado'], 'total'),
                  ('Entró', s['entro'], ''), ('Todavía sin liberar', s['pendiente'], ''), ('Retenido por Mercado Pago', s['retenido'], ''), ('Diferencia en Flex', s['flex'], ''), ('Diferencia en el resto', s['otras'], '')]
        cantidades = {'Todavía sin liberar': n['pendiente'], 'Retenido por Mercado Pago': n['retenido'], 'Diferencia en Flex': n['flex'], 'Diferencia en el resto': n['otras']}
        contexto.update(pasar(lista, elegido, hoy), ventas=r['ventas'],
                        numeros=[('Tenía que entrar', grande(s['esperado']), ''), ('Entró', grande(s['entro']), ''), ('Sin liberar', grande(s['pendiente']), ''), *([('Retenido', grande(s['retenido']), 'rojo')] if s['retenido'] else []), ('Para consultar', grande(sum((-f['diferencia'] for f in r['mirar']), 0)), 'rojo' if r['mirar'] else '')],
                        cuenta=[dict(nombre=t, importe=pesos(x), cuantas=cantidades.get(t), clase=c) for t, x, c in cuenta if x or c],
                        filas=[dict(f, motivo=MOTIVOS[f['motivo']], esperado=pesos(f['esperado']), entro=pesos(f['entro']), falta=pesos(-f['diferencia'])) for f in r['mirar'][:MOSTRAR]], son=len(r['mirar']), mas=max(0, len(r['mirar']) - MOSTRAR))
        apartado = retenido_hoy(cliente)
        contexto.update(retenido=[dict(f, motivo=POR_QUE[f['motivo']], importe=pesos(f['importe'])) for f in apartado], retenido_total=pesos(sum((f['importe'] for f in apartado), 0)))
        anotar(acceso, cliente, m.Venta, r['ventas'])
    return render(request, 'datos/liquidaciones.html', contexto)
