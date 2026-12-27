"""Cómo se escriben los errores en el registro del servidor."""
import logging
import re
import traceback
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


class SinConsulta(logging.Filter):
    """runserver anota la dirección completa. Después del «?» puede venir el código para elegir la contraseña: esa parte no se escribe."""
    def filter(self, record):
        limpio = lambda v: re.sub(r'\?\S*', '', v) if isinstance(v, str) else v
        record.msg = limpio(record.msg)
        record.args = tuple(map(limpio, record.args)) if isinstance(record.args, tuple) else record.args
        return True


class SinDatos(logging.Formatter):
    """De un error se anota qué tipo fue y en qué línea pasó. El texto no: Postgres pone ahí los valores de la fila."""
    def formatException(self, informacion):
        error, partes, vistos = informacion[1], [], set()
        while error is not None and id(error) not in vistos:
            vistos.add(id(error))
            clase = type(error)
            estado = getattr(error, 'sqlstate', None)
            partes.append(f'{clase.__module__}.{clase.__qualname__}' + (f' ({estado})' if estado else ''))
            for paso in traceback.extract_tb(error.__traceback__):
                archivo = Path(paso.filename)
                partes.append(f'  {archivo.relative_to(RAIZ) if archivo.is_relative_to(RAIZ) else archivo.name}:{paso.lineno} {paso.name}')
            error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
        return '\n'.join(partes)

    def format(self, record):
        # Otro formateador pudo dejar guardado el texto completo: se arma de nuevo.
        record.exc_text = None
        try:
            return super().format(record)
        finally:
            record.exc_text = None
