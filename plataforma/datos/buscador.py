"""Buscar un nombre, un concepto o un importe en todas las tablas a la vez, y el mismo criterio para el filtro de cada una."""
from decimal import Decimal, InvalidOperation
import re

from django.db.models import DecimalField, F, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Abs, Cast

from . import models as m

MINIMO, MAXIMO = 2, 100
A_LA_VISTA = 5
DEMASIADO = f'Es demasiado largo: hasta {MAXIMO} letras.'
ACENTOS = {'A': 'aáàäâã', 'E': 'eéèëê', 'I': 'iíìïî', 'O': 'oóòöôõ', 'U': 'uúùüû', 'N': 'nñ', 'C': 'cç'}
CENTAVOS = Decimal('0.01')
# En una tabla con varios números, cuál es la plata.
PLATA = ('importe', 'pendiente', 'monto', 'total', 'saldo', 'credito', 'debito', 'capital', 'importe_mensual', 'precio_unitario', 'costo', 'venta')


def patron(palabra):
    """La palabra, sin distinguir mayúsculas ni acentos, para compararla en la base."""
    partes = []
    for letra in palabra:
        grupo = next((g for g in ACENTOS.values() if letra.lower() in g), None)
        partes.append(f'[{grupo}{grupo.upper()}]' if grupo else re.escape(letra))
    return ''.join(partes)


def leer_importe(texto):
    """«$ 1.234,56», «1234,56» o «1.234» son importes. Devuelve el número y si vino sin centavos, o None."""
    limpio = re.sub(r'^-?\s*(US\$|USD|\$)?\s*-?\s*', '', texto.strip(), flags=re.I)
    if not re.fullmatch(r'(\d{1,3}(\.\d{3})+|\d+)(,\d{1,2})?|\d+\.\d{1,2}', limpio) or len(re.sub(r'\D', '', limpio)) > 20:
        return None
    normal = limpio.replace('.', '').replace(',', '.') if ',' in limpio or re.fullmatch(r'\d{1,3}(\.\d{3})+', limpio) else limpio
    try:
        return Decimal(normal), '.' not in normal
    except InvalidOperation:
        return None


def filtrar_texto(q, tabla, texto):
    """Todas las palabras tienen que estar, en cualquier columna de texto. Si es un importe, vale también encontrarlo en una de números."""
    if len(texto) > MAXIMO:
        raise ValueError(DEMASIADO)
    por_texto = Q()
    for palabra in texto.split():
        por_texto &= Q(*[(campo + '__iregex', patron(palabra)) for campo in tabla.buscar], _connector=Q.OR) if tabla.buscar else Q(pk__in=[])
    leido = leer_importe(texto)
    if leido is None:
        return q.filter(por_texto)
    valor, sin_centavos = leido
    por_numero = Q()
    for n, (campo, _, tipo) in enumerate(c for c in tabla.columnas if c[2] == 'n'):
        # Lo cargado guarda los números como texto adentro de un JSON.
        dato = Cast(KeyTextTransform(campo.removeprefix('datos__'), 'datos'), DecimalField(max_digits=60, decimal_places=10)) if tabla.modelo is m.Carga else F(campo)
        q = q.annotate(**{f'numero_{n}': Abs(dato)})
        por_numero |= Q(**{f'numero_{n}__gte': valor, f'numero_{n}__lt': valor + 1}) if sin_centavos else Q(**{f'numero_{n}__gte': valor, f'numero_{n}__lt': valor + CENTAVOS})
    return q.filter(por_texto | por_numero)


def mirar(texto):
    """Qué tiene de malo lo que se escribió, o nada."""
    if '\x00' in texto:
        return 'La búsqueda tiene un carácter que no se puede buscar.'
    if len(texto) < MINIMO:
        return f'Escribí al menos {MINIMO} letras o números.'
    return DEMASIADO if len(texto) > MAXIMO else ''


def se_puede_buscar(tabla):
    """Hay tablas sin ningún texto, como los saldos: ahí igual se puede buscar un importe."""
    return bool(tabla.buscar) or any(tipo == 'n' for _, _, tipo in tabla.columnas)


def buscar(acceso, codigo, tablas, texto):
    from .tablas import filtrar, mostrar, valor
    grupos, leido = [], leer_importe(texto)
    hasta = leido and leido[0] + (1 if leido[1] else CENTAVOS)
    for t in tablas:
        q = filtrar(t.consulta(acceso, codigo), t, {'texto': texto})
        cantidad = q.count()
        if not cantidad:
            continue
        numeros = [c for c in t.columnas if c[2] == 'n']
        plata = next((c for clave in PLATA for c in numeros if c[0].removeprefix('datos__') == clave), numeros[0] if numeros else None)
        fecha = next((c for c in t.columnas if t.fecha and c[0].removeprefix('datos__') == t.fecha), (t.fecha, '', 'f') if t.fecha else None)
        filas = []
        for r in q[:A_LA_VISTA]:
            textos = list(dict.fromkeys(str(v) for c, _, tipo in t.columnas if tipo in ('t', 'sku') and c != 'moneda' and (v := valor(r, c, tipo)) not in (None, '')))
            dia, numero, cual = valor(r, *fecha[::2]) if fecha else None, valor(r, *plata[::2]) if plata else None, ''
            if leido:  # Si se buscó un número, se muestra el que se encontró y de qué columna es: pueden ser unidades o clics, y no plata.
                numero, cual = next(((v, c[1]) for c in numeros if (v := valor(r, *c[::2])) not in (None, '') and leido[0] <= abs(Decimal(str(v))) < hasta), (numero, plata[1] if plata else ''))
            filas.append(dict(dia=mostrar(dia, fecha[2]) if dia else '', textos=' · '.join(textos[:5]), numero=mostrar(numero, 'n') if numero is not None else '', cual=cual))
        grupos.append(dict(tabla=t, cantidad=cantidad, cuantos=mostrar(cantidad, 'n'), filas=filas, que=('Número' if leido else plata[1]) if plata else '', mas=cantidad > A_LA_VISTA))
    return grupos
