"""Color de un importe ya escrito: bordó si resta, verde si suma. El signo y el texto dicen lo mismo, el color solo ayuda."""
from django import template

register = template.Library()


@register.filter
def tono(texto):
    texto = str(texto)
    if texto.startswith('-') and any(c in '123456789' for c in texto):
        return 'rojo'
    return 'verde' if any(c in '123456789' for c in texto) else ''


@register.filter
def a_una_tabla(enlace):
    """Las tablas enteras son del equipo de finauto: a la gente del cliente no se le ofrece ir."""
    return '/tablas/' in str(enlace)
