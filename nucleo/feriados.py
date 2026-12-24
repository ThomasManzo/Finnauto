# -*- coding: utf-8 -*-
"""
nucleo/feriados — días hábiles en la Argentina, con la misma regla que los mails (tarea 160).

Ley 27.399: fijos, los que dependen de la Pascua y los cuatro que se corren al lunes. Los puentes turísticos
salen por decreto cada año: se pasan en `extra`, no se adivinan.
"""

import datetime

FIJOS = ((1, 1), (3, 24), (4, 2), (5, 1), (5, 25), (6, 20), (7, 9), (12, 8), (12, 25))
CORRIDOS = ((6, 17), (8, 17), (10, 12), (11, 20))
_DIA = datetime.timedelta(days=1)


def _pascua(anio):
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    n = h + l - 7 * m + 114
    return datetime.date(anio, n // 31, n % 31 + 1)


def feriados(anio):
    dias = {datetime.date(anio, m, d) for m, d in FIJOS}
    dias |= {_pascua(anio) + n * _DIA for n in (-48, -47, -2)}        # carnaval y Viernes Santo
    for m, d in CORRIDOS:
        f = datetime.date(anio, m, d)
        # martes y miércoles pasan al lunes anterior; jueves y viernes, al siguiente
        dias.add(f + {1: -1, 2: -2, 3: 4, 4: 3}.get(f.weekday(), 0) * _DIA)
    return dias


def es_habil(dia, extra=()):
    return dia.weekday() < 5 and dia not in feriados(dia.year) and dia not in extra
