"""Títulos de economía para la cinta de Inicio. Son públicos e iguales para todos los clientes: al medio no le llega nada de ninguno.

Se guarda solo el título, el día y el link. Ámbito ofrece estos canales para publicarlos en otros sitios
(ambito.com/contenidos/rss.html). Antes de sumar otro medio hay que leer sus condiciones: Infobae, por ejemplo, no lo permite.
"""
import logging
import re
import threading
import urllib.request
from datetime import datetime, timedelta, timezone as zona
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlsplit
from xml.etree import ElementTree

from django.conf import settings
from django.utils import timezone

from . import models as m
from .avisos import SinRedireccion

registro = logging.getLogger(__name__)
MEDIO, SITIO = 'Ámbito', 'www.ambito.com'
# Cada canal, con los días que una noticia sigue sirviendo. Lo fiscal cambia más despacio.
CANALES = {'economia': 2, 'finanzas': 2, 'novedades-fiscales': 7}
CADA = timedelta(hours=1)
LIMITE_BYTES, LIMITE_TITULO, LIMITE_LINK, EN_LA_CINTA, FISCALES = 2_000_000, 200, 500, 6, 2
PLAZO = 20  # Segundos, por canal.
# Lo que le puede importar a una pyme. El resto del canal no se muestra.
SIRVE = re.compile(r'''\b(arca|afip|impuest|impositiv|ganancias|bienes\ personales|iva\b|ingresos\ brutos|retencion|percepcion|monotribut|rimi|moratoria|facilidades\ de\ pago|c[oó]digo\ fiscal|
    factura|pyme|bcra|banco|d[oó]lar|cepo|tasas?\b|plazo\ fijo|inflaci|cr[eé]dito|cheque|sueldo|salario|paritaria|aguinaldo|indemnizaci|importaci|exportaci|aduana|arancel|combustible|tarifa|
    consumo|ventas|comercio|riesgo\ pa[ií]s|mercado\ (?:libre|pago)|industria|feriado|asueto)''', re.I | re.X)
# La cotización del día ya está en la cinta, y lo de afuera o lo de color ocupa lugar.
SOBRA = re.compile(r'hoy: a cu[aá]nto|\bfrases\b|\bEE\.?\s?UU\b|Wall Street|bitcoin|cripto|canasta navideña|hor[oó]scopo', re.I)


def pedir(canal):
    pedido = urllib.request.Request(f'https://{SITIO}/rss/pages/{canal}.xml', headers={'User-Agent': 'Mozilla/5.0 (compatible; lector-rss)'})
    with urllib.request.build_opener(SinRedireccion()).open(pedido, timeout=15) as respuesta:
        contenido = respuesta.read(LIMITE_BYTES + 1)
    if len(contenido) > LIMITE_BYTES:
        raise ValueError('El canal es demasiado grande.')
    return contenido


def bajar(canal):
    """Con un tope de tiempo de punta a punta: el de la conexión se renueva con cada byte, y uno que contesta de a poco frenaría el respaldo y los avisos."""
    resultado = []
    def trabajo():
        try:
            resultado.append(pedir(canal))
        except Exception as error:
            resultado.append(error)
    hilo = threading.Thread(target=trabajo, daemon=True)
    hilo.start()
    hilo.join(PLAZO)
    if not resultado:
        raise TimeoutError
    if isinstance(resultado[0], Exception):
        raise resultado[0]
    return resultado[0]


def leer(contenido):
    """Los títulos del canal, el más nuevo primero. Lo que no se entiende se saltea."""
    texto = contenido.decode('utf-8')
    if '<!DOCTYPE' in texto.upper() or '<!ENTITY' in texto.upper():
        raise ValueError('El canal trae definiciones que no hacen falta.')  # Con ellas un archivo chico puede llenar la memoria.
    titulares = {}
    for nota in ElementTree.fromstring(texto).iter('item'):
        # El medio escribe dos veces algunos símbolos: después de leer el XML todavía puede quedar un «&quot;».
        titulo = ' '.join(unescape(nota.findtext('title') or '').split())
        link = (nota.findtext('link') or '').strip()
        try:
            partes, fecha = urlsplit(link), parsedate_to_datetime(nota.findtext('pubDate') or '')
            dia = fecha.astimezone(zona.utc).isoformat()
        except (ValueError, OverflowError):
            continue
        if not titulo or not titulo.isprintable() or len(titulo) > LIMITE_TITULO or len(link) > LIMITE_LINK or partes.scheme != 'https' or partes.netloc != SITIO or fecha.tzinfo is None:
            continue
        titulares.setdefault(link, dict(titulo=titulo, link=link, fecha=dia))
    return sorted(titulares.values(), key=lambda t: t['fecha'], reverse=True)[:40]


def actualizar(ahora):
    """Una vez por hora. Si el medio no contesta quedan los títulos de antes hasta que envejecen: no es una falla para avisar."""
    if not settings.FINAUTO_NOTICIAS:
        return
    for canal in CANALES:
        guardado = m.Titulares.objects.filter(canal=canal).first() or m.Titulares(canal=canal)
        if guardado.intentado and timedelta(0) <= ahora - guardado.intentado < CADA:
            continue
        guardado.intentado = ahora
        try:
            # Una página de error también puede llegar «bien»: sin ningún título, quedan los de antes.
            guardado.titulares = leer(bajar(canal)) or guardado.titulares
        except Exception as error:  # Lo que manda otro sitio puede fallar de cualquier forma: los demás canales siguen.
            registro.info('No se pudieron leer las noticias (%s).', type(error).__name__)
        guardado.save()


def para_la_cinta(ahora):
    elegidos, vistos = [], set()
    for t in m.Titulares.objects.filter(canal__in=CANALES):
        for nota in t.titulares:
            fecha, clave = datetime.fromisoformat(nota['fecha']), nota['titulo'].casefold()
            fiscal = t.canal == 'novedades-fiscales'
            if not timedelta(0) <= ahora - fecha <= timedelta(days=CANALES[t.canal]) or clave in vistos or SOBRA.search(nota['titulo']) or not (fiscal or SIRVE.search(nota['titulo'])):
                continue
            vistos.add(clave)
            elegidos.append(dict(nota, fecha=fecha, fiscal=fiscal))
    elegidos.sort(key=lambda n: n['fecha'], reverse=True)
    # Un lugar para lo fiscal, que sale menos seguido y si no quedaría siempre tapado.
    fiscales = [n for n in elegidos if n['fiscal']][:FISCALES]
    resto = [n for n in elegidos if not n['fiscal']][:EN_LA_CINTA - len(fiscales)]
    hoy = timezone.localdate(ahora)
    cinta = []
    for n in sorted(fiscales + resto, key=lambda n: n['fecha'], reverse=True):
        dia = timezone.localdate(n['fecha'])  # Sin la hora: el medio pone medianoche en muchas notas.
        cinta.append(dict(titulo=n['titulo'], link=n['link'], medio=MEDIO, cuando='hoy' if dia == hoy else f'{dia:%d/%m}'))
    return cinta
