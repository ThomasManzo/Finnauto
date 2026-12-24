# -*- coding: utf-8 -*-
"""
dashboard/paneles — solapas nuevas para el tablero, armadas con bloques simples (tarea 161).

PARA QUÉ
    Lo que no entra en ninguna solapa de las que ya hay (hoy, el cierre de caja) se calcula en `lector/`, cada
    cosa en su archivo, que devuelve un PANEL: un título y una lista de bloques ya escritos. Acá solo se dibujan,
    con el mismo estilo del tablero. No se hace ninguna cuenta.

UN PANEL
    {"id": "caja", "nombre": "Cierre de caja", "bajada": "una línea", "bloques": [...]}

LOS BLOQUES
    {"tipo": "kpis", "items": [{"et": "...", "n": "$ 1,2 M", "pie": "...", "malo": False}]}
    {"tipo": "titulo", "texto": "..."}          {"tipo": "nota", "texto": "..."}
    {"tipo": "tabla", "columnas": ["Texto", "#Importe"], "filas": [[...]], "total": False}   (# = número; una celda
     de más en la fila es su explicación y va abajo)
    Una celda puede ser texto o {"t": "texto", "chip": "ok|medio|mal"}.
"""

from html import escape

ICONO = '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M3 10h18M9 10v10"/>'

CSS = """
th:last-child{font-size:11px}
.panel td{vertical-align:top}.panel td.texto,.panel th.texto{text-align:left;font-family:var(--sans)}
.panel td.num{font-family:var(--mono);font-size:13.5px;white-space:nowrap}
.panel .kpis{grid-template-columns:repeat(4,minmax(0,1fr))}.panel .kpi .n{font-size:27px;white-space:nowrap}
.panel tr.con-nota td{border-bottom:0;padding-bottom:2px}.panel tr.nota-fila td{text-align:left;font:13px/1.5 var(--sans);color:var(--suave);padding:0 0 12px;white-space:normal}
@media(max-width:1000px){.panel .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
.prueba{background:var(--ambar-piso);color:var(--amarillo);padding:10px 14px;font-size:13px;margin-top:18px}
@media(max-width:600px){.panel td{padding-left:10px;font-size:13px}.panel td.num{font-size:12px}}
"""


def _celda(c, numero):
    if not isinstance(c, dict):
        c = {"t": c}
    t = escape("" if c.get("t") is None else str(c["t"]))
    if c.get("chip"):
        t = '<span class="chip %s">%s</span>' % (escape(c["chip"]), t)
    return '<td class="%s">%s</td>' % ("num" if numero else "texto", t)


def _tabla(b):
    numeros = [c.startswith("#") for c in b["columnas"]]
    H = ['<div class="envuelve"><table><thead><tr>']
    H += ['<th class="%s">%s</th>' % ("num" if n else "texto", escape(c.lstrip("#"))) for c, n in zip(b["columnas"], numeros)]
    H.append("</tr></thead><tbody>")
    for i, fila in enumerate(b["filas"]):
        # Una celda de más es la explicación del renglón: va abajo, a todo lo ancho, para que se lea sin correr la tabla.
        nota = fila[len(numeros)] if len(fila) > len(numeros) else ""
        clase = "tot" if b.get("total") and i == len(b["filas"]) - 1 else "con-nota" if nota else ""
        H.append('<tr%s>' % (' class="%s"' % clase if clase else ""))
        H += [_celda(c, n) for c, n in zip(fila, numeros)]
        H.append("</tr>")
        if nota:
            H.append('<tr class="nota-fila"><td colspan="%d">%s</td></tr>' % (len(numeros), escape(nota)))
    if not b["filas"]:
        H.append('<tr><td class="texto" colspan="%d">Nada para mostrar.</td></tr>' % len(numeros))
    H.append("</tbody></table></div>")
    return "".join(H)


def bloque(b):
    tipo = b["tipo"]
    if tipo == "titulo":
        return "<h2>%s</h2>" % escape(b["texto"])
    if tipo == "nota":
        return '<p class="nota">%s</p>' % escape(b["texto"])
    if tipo == "kpis":
        return '<div class="kpis">%s</div>' % "".join(
            '<div class="kpi%s"><div class="et">%s</div><div class="n">%s</div><div class="pie">%s</div></div>'
            % (" malo" if x.get("malo") else "", escape(x["et"]), escape(x["n"]), escape(x.get("pie", ""))) for x in b["items"])
    if tipo == "tabla":
        return _tabla(b)
    raise ValueError("bloque desconocido: %s" % tipo)


def dibujar(panel):
    """El HTML de una solapa."""
    return '<div class="panel"><p class="sub">%s</p>%s</div>' % (
        escape(panel.get("bajada", "")), "".join(bloque(b) for b in panel["bloques"]))


# ---------------------------------------------------------------- textos que usan todos los paneles

def pesos(v, centavos=False):
    if v is None:
        return "—"
    t = format(abs(v), ",.2f" if centavos else ",.0f").replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if round(v, 2 if centavos else 0) < 0 else "") + "$" + t


def millones(v):
    if v is None:
        return "—"
    return ("-" if round(v / 1e6, 1) < 0 else "") + "$" + ("%.1f" % abs(v / 1e6)).replace(".", ",") + " M"


def con_signo(v, centavos=False):
    t = pesos(abs(v), centavos)
    v = round(v, 2 if centavos else 0)
    return ("+" if v > 0 else "-" if v < 0 else "") + t


def ddmm(fecha):
    return fecha.strftime("%d/%m") if fecha else "—"
