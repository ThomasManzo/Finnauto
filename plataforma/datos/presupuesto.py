"""«Presupuesto»: cuánto se piensa gastar por mes en cada cosa y cuánto se lleva gastado. Las categorías son las de los asientos."""
from calendar import monthrange
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from . import models as m
from .asientos import DEUDORES, DIFERENCIA, PASES, SIN_CLASIFICAR, reunir
from .bancos import normalizar
from .gestion import Gestion, leer_importe
from .iva import siguiente

CERO = Decimal(0)
ANTES = 3


def gastado(cliente, desde, hasta):
    """{categoría: {mes: lo que salió, neto de lo que volvió}}. Un pase entre cuentas propias no es un gasto."""
    sumas, nombres = defaultdict(lambda: defaultdict(Decimal)), {}
    for f in reunir(cliente, desde, hasta):
        if f['moneda'] == 'ARS' and f['contra'] not in (PASES, DEUDORES, DIFERENCIA):
            # De lo que no se sabe qué es, solo lo que salió: lo que entró puede ser cualquier otra cosa.
            if f['contra'] != SIN_CLASIFICAR or f['importe'] < 0:
                sumas[normalizar(f['contra'])][f['dia'].replace(day=1)] -= f['importe']
                nombres[normalizar(f['contra'])] = f['contra']
    return sumas, nombres


def vigentes(cliente, mes):
    """{categoría: cuánto}, con lo último dicho hasta ese mes."""
    valen = {}
    for p in m.Presupuesto.objects.filter(cliente=cliente, desde__lte=mes).order_by('desde', 'pk'):
        valen[p.categoria] = p.importe
    return {c: v for c, v in valen.items() if v is not None}


def tabla(cliente, mes, hoy):
    """Un renglón por categoría. `va`: qué parte del mes pasó, para no alarmar por un gasto que recién empieza."""
    desde = mes
    for _ in range(ANTES):
        desde = (desde - timedelta(days=1)).replace(day=1)
    (sumas, nombres), puestos = gastado(cliente, desde, siguiente(mes)), vigentes(cliente, mes)
    anteriores = [x for x in {f for v in sumas.values() for f in v} if x < mes]
    va = Decimal(hoy.day) / monthrange(hoy.year, hoy.month)[1] if mes == hoy.replace(day=1) else Decimal(1)
    filas = []
    for c in {*sumas, *puestos}:
        real = sumas[c][mes] if c in sumas else CERO
        promedio = (sum((v for x, v in sumas[c].items() if x < mes), CERO) / len(anteriores)).quantize(Decimal('0.01'), ROUND_HALF_UP) if c in sumas and anteriores else CERO
        puesto = puestos.get(c)
        if puesto is None and real <= 0 and promedio <= 0:
            continue  # Es un ingreso.
        real = max(real, CERO)  # Si volvió más de lo que se gastó, se gastó cero: no agranda el presupuesto.
        usado = real / puesto if puesto else None
        filas.append(dict(clave=c, nombre=nombres.get(c, c.capitalize()), real=max(real, CERO), promedio=max(promedio, CERO), puesto=puesto, usado=usado, queda=None if puesto is None else puesto - real,
                          tono='' if usado is None else 'rojo' if real > puesto else 'ambar' if usado > va + Decimal('0.15') else 'verde'))
    return sorted(filas, key=lambda f: (f['puesto'] is None, -(f['puesto'] or 0), -f['real'], -f['promedio'], f['clave'])), va


class Presupuestos(Gestion):
    @transaction.atomic
    def guardar(self, mes, escritos, conocidas):
        """`escritos`: {categoría: texto}. Guarda solo lo que cambió; vacío es sin presupuesto desde ese mes."""
        self._trabar()
        actuales, del_mes, cambio = vigentes(self.cliente, mes), {p.categoria: p for p in m.Presupuesto.objects.filter(cliente=self.cliente, desde=mes)}, 0
        for categoria, texto in escritos.items():
            if categoria not in conocidas:
                raise ValidationError('Esa categoría ya no está. Volvé a abrir la pantalla.')
            valor = leer_importe(texto, f'cuánto para {conocidas[categoria].lower()}').quantize(Decimal('0.01')) if texto.strip() else None
            if valor == actuales.get(categoria):
                continue
            fila = del_mes.get(categoria)
            if fila:
                fila.importe = valor
                self.acceso.guardar(fila)
            else:
                self._guardar(m.Presupuesto, categoria=categoria[:120], desde=mes, importe=valor)
            cambio += 1
        return cambio
