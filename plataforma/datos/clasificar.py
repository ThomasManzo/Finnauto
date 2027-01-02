"""«A clasificar»: decir una vez de qué es un movimiento que el banco no explica, y que quede recordado para todos los meses.

Se recuerda por CUIT si el texto lo trae: la misma persona aparece escrita de varias formas. Si no, por el texto sin los números de operación.
Un texto que no dice quién es («Transferencia de terceros», sin nombre) puede ser de cualquiera: ahí se recuerda solo ese movimiento. Lo mismo un pago a AFIP.
"""
import re
from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from . import models as m
from .arca import cuit_valido
from .bancos import normalizar
from .gestion import Gestion
from .tablas import mostrar

LARGO = 80
VACIAS = {'', 'OTROS', 'SIN CATEGORIA'}
# Lo que escribe el banco antes del nombre. Si no hay nada más, no se sabe de quién es.
SIN_NOMBRE = re.compile(r'(?:COMPRA|CREDITO|DEBITO|TRANSF\w*+|TRF|INMED\w*+|PROVEED\w*+|COELSA|DE|A|POR|TERCEROS|SERVICIOS?|PAGOS?|RECIBIDA|ENVIADA|FONDOS|ENTRE|BANCOS|DEBIN|SPOT|DB|CR|CPRA|TARJETA|DEPOSITO|VARIOS|CUIT|CUIL|ECHEQ|CHEQUES?|[\W\d_]++)+')  # «++» no vuelve atrás: con muchos asteriscos seguidos no terminaba nunca.

# El mismo texto paga el IVA, un anticipo o un despacho de importación: lo que se dice de uno no vale para el siguiente.
DE_ARCA = '33693450239'  # Su CUIT tampoco dice qué se pagó.
DE_CUALQUIER_COSA = re.compile(r'\b(?:AFIP|ARCA|VEP)\b')


def clave(detalle, dia, cuenta, importe, moneda='ARS'):
    texto = normalizar(detalle)
    cuit = next((n for n in re.findall(r'(?<!\d)\d{11}(?!\d)', texto) if cuit_valido(n)), None)
    otra = f' {moneda}' * (moneda != 'ARS')  # Lo que se dice de los pesos no se aplica solo a los dólares.
    if cuit and cuit != DE_ARCA:
        return cuit + otra
    con_numeros, texto = texto, ' '.join(re.sub(r'\d[\d.,/-]{2,}', ' ', texto).split())
    if cuit or DE_CUALQUIER_COSA.search(texto):
        texto = con_numeros  # Dos VEP iguales del mismo día se distinguen por el número.
    if not texto or SIN_NOMBRE.fullmatch(texto) or cuit or DE_CUALQUIER_COSA.search(texto):
        return f'{texto[:120]}|{dia}|{normalizar(cuenta)[:40]}|{abs(Decimal(importe)):.2f}' + otra
    return texto[:190] + otra


def reglas(cliente):
    """{(clave, si entra plata): de qué es}."""
    return {(r.clave, r.entra): r.cuenta for r in m.Clasificacion.objects.filter(cliente=cliente).exclude(cuenta='')}


def de_que_es(recordado, detalle, dia, cuenta, importe, moneda='ARS'):
    return recordado.get((clave(detalle, dia, cuenta, importe, moneda), importe > 0)) if recordado else None


def juntar(filas):
    """Lo que falta de un mes, un renglón por cada cosa que se recuerda, de mayor a menor."""
    grupos = defaultdict(list)
    for f in filas:
        grupos[clave(f['detalle'], f['dia'], f['cuenta'], f['importe'], f['moneda']), f['importe'] > 0, f['moneda']].append(f)
    lista = []
    for (codigo, entra, moneda), suyas in grupos.items():
        suma = sum((f['importe'] for f in suyas), Decimal(0))
        lista.append(dict(clave=codigo, entra=entra, texto=max(suyas, key=lambda f: len(f['detalle']))['detalle'] or 'Sin detalle', cuenta=suyas[0]['cuenta'], cantidad=len(suyas), dia=max(f['dia'] for f in suyas),
                          importe=mostrar(suma, 'n', moneda), suma=abs(suma)))
    return sorted(lista, key=lambda x: (-x['suma'], x['texto']))


class Clasificador(Gestion):
    @transaction.atomic
    def clasificar(self, renglones, conocidas=()):
        """`renglones`: [(clave, si entra, texto, lo que decía, de qué es)]. Guarda solo lo que cambió; vacío es olvidarlo. Dice cuántos."""
        self._trabar()
        actuales = {(r.clave, r.entra): r for r in m.Clasificacion.objects.filter(cliente=self.cliente)}
        nombres, cambio = {normalizar(n): n for n in conocidas}, 0
        for codigo, entra, texto, decia, cuenta in renglones:
            cuenta = ' '.join(''.join(c if c.isprintable() else ' ' for c in cuenta).split())
            if len(cuenta) > LARGO:
                raise ValidationError(f'«{cuenta[:40]}…» es demasiado largo.')
            if not codigo or len(codigo) > 200:
                raise ValidationError('No se entiende qué movimiento es.')
            if normalizar(cuenta) in VACIAS | {'A CLASIFICAR'}:
                cuenta = ''
            cuenta, fila = nombres.setdefault(normalizar(cuenta), cuenta), actuales.get((codigo, entra))
            ahora = normalizar(fila.cuenta) if fila else ''
            if normalizar(cuenta) in (normalizar(decia), ahora):
                continue  # Quien mandó esto no lo tocó, o ya está así.
            if ahora != normalizar(decia):
                raise ValidationError(f'Otra persona ya cambió «{texto[:60]}». Fijate y volvé a guardar.')
            if fila is None:
                actuales[codigo, entra] = self._guardar(m.Clasificacion, clave=codigo, entra=entra, texto=texto[:200], cuenta=cuenta)
            else:
                fila.cuenta = cuenta
                self.acceso.guardar(fila)
            cambio += 1
        return cambio
