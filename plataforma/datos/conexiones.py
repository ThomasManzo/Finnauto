"""Conectar, pausar y actualizar cada sistema. Lo usa la pantalla «Conexiones»; las bajadas y los permisos son los de siempre."""
import subprocess
import sys
from collections import Counter
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from . import models as m, permisos
from .bajadas import OCUPADA, Fallo, cambiar, candado_de, trabajando
from .bancos import hasta_donde
from .conectores import ARCHIVOS, PERMISOS
from .estado_bajadas import DIAS_HABILES_AMARILLO, FUENTES, ORDEN, dias_habiles, panel_bajadas

# Lo que la persona reconoce como un sistema junta varias bajadas.
SISTEMAS = {
    'mercadolibre': ('Mercado Libre', {'mercadolibre': 'Ventas', 'mercadolibre_publicidad': 'Publicidad'}),
    'mercadopago': ('Mercado Pago', {'mercadopago': 'Movimientos', 'mercadopago_saldo': 'Saldo'}),
    'tiendanube': ('Tiendanube', {'tiendanube': 'Ventas'}),
    'dolar': ('Dólar', {'dolar': 'Oficial', 'dolar_tipos': 'MEP y blue'}),
}
TEXTOS = {'verde': 'Al día', 'amarillo': 'Puede faltar algo', 'rojo': 'Sin datos nuevos'}


def usa(fuente):
    """Qué sistemas tienen que estar conectados para bajarla. Las ventas de Mercado Libre necesitan dos."""
    return set(PERMISOS.get(fuente) or [s for s, (_, partes) in SISTEMAS.items() if fuente in partes])


def propia(sistema):
    """La bajada que depende solo de este sistema: si está prendida, el sistema está prendido."""
    return next(f for f in ARCHIVOS if usa(f) == {sistema})


def con_permiso(cliente):
    guardados = set(m.Secreto.objects.filter(cliente=cliente).values_list('nombre', flat=True))
    return {s for s in permisos.FUENTES if permisos.nombre_secreto(s) in guardados}


def aplicaciones():
    """A cuáles se puede entrar desde acá. Tiendanube no: pedir otro permiso anularía el que ya usa el cliente."""
    guardadas = set(m.Secreto.objects.filter(cliente=None).values_list('nombre', flat=True))
    return {s for s in permisos.RENOVABLES if s + '-aplicacion' in guardadas}


def activas(cliente):
    return set(m.Bajada.objects.filter(cliente=cliente, activa=True).values_list('fuente', flat=True))


def de_a_uno(hacer):
    """Dos personas tocando las conexiones del mismo cliente se esperan: qué se prende depende de lo que ya está prendido."""
    @wraps(hacer)
    @sensitive_variables()
    def con_turno(self, *datos):
        with candado_de(f'conexiones:{self.cliente.pk}', 10) as tomado:
            if not tomado:
                raise Fallo(OCUPADA)
            return hacer(self, *datos)
    return con_turno


class Conector:
    """Cada cambio comprueba de nuevo que la persona pueda hacerlo y deja anotado quién fue."""

    def __init__(self, acceso, cliente):
        if not acceso.puede_guardar(m.Bajada, cliente):
            raise PermissionDenied
        self.acceso, self.cliente = acceso, cliente

    def _anotar(self, accion, sistema):
        self.acceso._registrar(accion, m.Bajada, cliente_id=self.cliente.pk, detalle={'sistema': sistema})

    def _cambiar(self, fuentes, accion):
        cambiar(self.cliente, fuentes, accion, usuario=self.acceso.usuario, request=self.acceso.request)

    @de_a_uno
    @sensitive_variables()
    def autorizar(self, sistema, codigo):
        if sistema not in aplicaciones():
            raise Fallo('Este sistema no se conecta desde acá.')
        r = permisos.autorizar(self.cliente, sistema, codigo)
        self._anotar('sistema_autorizado', sistema)
        if propia(sistema) in activas(self.cliente):
            # Era una reconexión, y ya se comprobó que es la misma cuenta: sigue donde estaba.
            try:
                self._prender(sistema)
            except Fallo:
                pass  # Justo está bajando: el permiso nuevo ya quedó y lo usa la próxima.
        return r

    @de_a_uno
    def prender(self, sistema):
        self._prender(sistema)

    def _prender(self, sistema):
        if sistema in permisos.FUENTES and sistema not in con_permiso(self.cliente):
            raise Fallo(f'Primero hay que conectar {SISTEMAS[sistema][0]}.')
        ya = activas(self.cliente)
        prendidos = {s for s in SISTEMAS if propia(s) in ya} | {sistema}
        self._cambiar([f for f in ARCHIVOS if sistema in usa(f) <= prendidos], 'activar')
        bajar_ya(self.cliente)

    @de_a_uno
    def actualizar(self, sistema):
        suyas = [f for f in activas(self.cliente) if sistema in usa(f)]
        if not suyas:
            raise Fallo('Está en pausa.')
        self._cambiar(suyas, 'reintentar')
        bajar_ya(self.cliente)

    @de_a_uno
    def pausar(self, sistema):
        self._pausar(sistema)

    def _pausar(self, sistema):
        self._cambiar([f for f in activas(self.cliente) if sistema in usa(f)], 'pausar')

    @de_a_uno
    def desconectar(self, sistema):
        if sistema not in permisos.RENOVABLES:
            raise Fallo('Este sistema solo se puede pausar.')
        self._pausar(sistema)
        permisos.borrar(self.cliente, sistema)
        self._anotar('sistema_desconectado', sistema)


def bajar_ya(cliente):
    """En el servidor la toma la próxima tanda. En la Mac arranca ahora, en otro proceso: la página no espera."""
    if settings.BAJAR_AL_MOMENTO:
        subprocess.Popen([sys.executable, 'manage.py', 'correr_bajadas', '--cliente', cliente.codigo, '--hasta-terminar'], cwd=Path(__file__).parents[1],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def panel_de(cliente):
    return panel_bajadas([dict(id=cliente.pk, codigo=cliente.codigo, nombre=cliente.nombre)])[0]['fuentes']


def partes_de(sistema, panel):
    """Cada bajada del sistema que ya tiene algo para mostrar, con su nombre corto."""
    por_nombre = {f.nombre: f for f in panel}
    return [(texto, por_nombre[FUENTES[fuente][0]]) for fuente, texto in SISTEMAS[sistema][1].items() if FUENTES[fuente][0] in por_nombre]


def situacion(sistema, panel, permitidos, bajadas, ahora_mismo):
    """En qué anda un sistema, o None si todavía no está. «Bajadas» son todas las del cliente, por fuente."""
    partes = partes_de(sistema, panel)
    suyas = [f for f in bajadas if sistema in usa(f)]
    prendido = any(bajadas[f].activa for f in suyas)
    if not partes and not suyas and sistema not in permitidos:
        return None
    peor = min((f.color for _, f in partes), key=ORDEN.get, default='amarillo')
    if ahora_mismo & set(suyas):
        estado = 'gris', 'Actualizando'
    elif any(bajadas[f].activa and bajadas[f].proximo_intento is None for f in suyas):
        estado = 'gris', 'En cola'
    elif prendido:
        estado = peor, TEXTOS[peor]
    elif suyas:
        estado = 'gris', 'En pausa'
    elif sistema in permitidos and not partes:
        estado = 'amarillo', 'Falta traer los datos'
    else:
        estado = peor, TEXTOS[peor]
    return dict(sistema=sistema, nombre=SISTEMAS[sistema][0], partes=partes, prendido=prendido, color=estado[0], estado=estado[1],
                hasta=min((f.dato_hasta for _, f in partes if f.dato_hasta), default=None))


def de_tango(fuente):
    """El día al que llegan casi todas las listas, y aparte las que quedaron atrás: una sola vieja no puede hacer pasar por viejo a todo Tango."""
    dias = {}
    for a in fuente.archivos:
        if a.ultimo_dato and ', empresa ' in a.nombre:
            dias.setdefault(a.nombre.split(', empresa ')[0], []).append(a.ultimo_dato)
    veces = Counter(d for lista in dias.values() for d in lista)
    comun = max(veces, key=lambda d: (veces[d], d), default=fuente.dato_hasta)
    return comun, [(nombre, min(lista)) for nombre, lista in sorted(dias.items()) if min(lista) < comun]


def conexiones(cliente, hoy=None):
    """Todo lo que entra, lo que está mal primero, y los sistemas que se pueden sumar."""
    hoy, panel = hoy or timezone.localdate(), panel_de(cliente)
    permitidos, ahora_mismo = con_permiso(cliente), trabajando(cliente)
    bajadas = {b.fuente: b for b in m.Bajada.objects.filter(cliente=cliente)}
    situaciones = {s: situacion(s, panel, permitidos, bajadas, ahora_mismo) for s in SISTEMAS}
    filas = [s for s in situaciones.values() if s]
    de_sistemas = {FUENTES[f][0] for _, partes in SISTEMAS.values() for f in partes}
    for f in panel:
        if f.nombre in de_sistemas:
            continue
        # Cada banco en su renglón, con el día al que llega él. Que uno esté atrasado no mancha a los demás.
        cuales = hasta_donde(cliente) if f.nombre == 'Bancos' else []
        atrasados = {nombre for nombre, dia in cuales if dias_habiles(dia, hoy) > DIAS_HABILES_AMARILLO}
        for nombre, dia in cuales or [(f.nombre, f.dato_hasta)]:
            color = 'verde' if f.color == 'amarillo' and atrasados - {nombre} and nombre not in atrasados else f.color
            dia, atras = de_tango(f) if f.nombre == 'Tango' else (dia, [])
            filas.append(dict(sistema='', nombre=nombre, banco=bool(cuales), color=color, estado=TEXTOS[color], hasta=dia, atras=atras))
    filas.sort(key=lambda f: (ORDEN.get(f['color'], 1), f['nombre'].casefold()))
    sumar = [dict(sistema=s, nombre=SISTEMAS[s][0]) for s in SISTEMAS if not situaciones[s] and (s in aplicaciones() or s not in permisos.FUENTES)]
    return filas, sumar
