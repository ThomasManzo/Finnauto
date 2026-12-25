# -*- coding: utf-8 -*-
"""
dashboard/limpieza — lo que NO tiene que viajar en el HTML del tablero (tarea 161).

PARA QUÉ
    El tablero es un archivo que se puede abrir y leer por dentro. Los comentarios del código cuentan por qué
    se hizo cada cosa: sirven acá, pero no tienen que llegarle al cliente. Tampoco los nombres internos que
    vienen del primer cliente ("droguerias"): el programa los sigue usando, el archivo sale con otros.
    Se saca al generar; el código del repo queda con sus comentarios.
"""

import re

# Nombre interno → cómo sale en el archivo. Son claves y códigos, nunca texto que se lea en pantalla.
NOMBRES = {"droguerias": "comerciales", "drogueria": "comercial", "deuda_droguerias": "deuda_comercial"}


def sin_comentarios_css(css):
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"/\*.*?\*/", "", css, flags=re.S))


def sin_comentarios_js(js):
    """Saca // y /* */ sin tocar los textos entre comillas (una dirección web tiene // adentro)."""
    salida, i, n, comilla = [], 0, len(js), None
    while i < n:
        c = js[i]
        if comilla:
            salida.append(c)
            if c == "\\" and i + 1 < n:
                salida.append(js[i + 1])
                i += 1
            elif c == comilla:
                comilla = None
        elif c in "'\"`":
            comilla = c
            salida.append(c)
        elif js.startswith("//", i):
            fin = js.find("\n", i)
            i = n if fin < 0 else fin
            continue
        elif js.startswith("/*", i):
            fin = js.find("*/", i)
            i = n if fin < 0 else fin + 2
            continue
        elif c == "/" and _empieza_regex(salida):
            # Una expresión regular: se copia entera, porque puede tener comillas o barras adentro.
            m = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/").match(js, i)
            if m:
                salida.append(m.group())
                i = m.end()
                continue
            salida.append(c)
        else:
            salida.append(c)
        i += 1
    return re.sub(r"[ \t]+\n", "\n", re.sub(r"\n\s*\n+", "\n", "".join(salida)))


def _empieza_regex(salida):
    antes = "".join(salida[-20:]).rstrip()
    return not antes or antes[-1] in "(,=:[!&|?{};+" or antes.endswith("return")


def codigo(js, sin=()):
    """El JavaScript del tablero, listo para salir. `sin`: las partes marcadas /*si:nombre*/ … /*fin:nombre*/ que se sacan."""
    for nombre in sin:
        js, veces = re.subn(r"/\*si:%s\*/.*?/\*fin:%s\*/" % (nombre, nombre), "", js, flags=re.S)
        if veces != 1:
            raise ValueError("no encuentro la parte «%s» del tablero" % nombre)
    return re.sub(r"\bdroguerias?\b", lambda m: NOMBRES[m.group()], sin_comentarios_js(js))


def _nombre(t):
    if t in NOMBRES:
        return NOMBRES[t]
    # Los identificadores de la proyección empiezan con el grupo: "droguerias|2026-01-31|..."
    return NOMBRES["droguerias"] + t[len("droguerias"):] if t.startswith("droguerias|") else t


def datos(x):
    """El paquete de datos con los nombres de afuera. Los textos no se tocan: puede haber un cliente que se llame así."""
    if isinstance(x, dict):
        return {(_nombre(k) if isinstance(k, str) else k): datos(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [datos(v) for v in x]
    return _nombre(x) if isinstance(x, str) else x
