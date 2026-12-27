"""Los extractos que se suben a mano. Quedan guardados aparte y se suman al leer: la próxima bajada automática no los borra ni los repite."""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import models as m
from .bancos import nombre_banco, normalizar

SALDOS, MOVIMIENTOS = 'Banco_saldos', 'Banco_movimientos'
MEGAS, SEGUNDOS = 10, 60
TIPOS = ((b'%PDF-', '.pdf', 'application/pdf'), (b'PK\x03\x04', '.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'), (b'\xd0\xcf\x11\xe0', '.xls', 'application/vnd.ms-excel'))
CERCA = timedelta(days=3)  # Un pase entre cuentas propias puede entrar unos días después.
CENTAVOS = Decimal('0.02')


# --- Sumarlos a las listas --------------------------------------------------------------------

def vigentes(cliente):
    return m.Extracto.objects.filter(cliente=cliente, borrado_en=None).exclude(cargado_en=None).order_by('cargado_en', 'pk')


def version(cliente):
    """Cambia cuando se carga o se quita uno. Vacía si no hay ninguno."""
    return '-'.join(str(pk) for pk in vigentes(cliente).values_list('pk', flat=True))


def clave_cuenta(texto):
    """«GALICIA 0001234-5 070-1»: el banco y las cifras. La misma cuenta puede venir escrita con otros guiones."""
    limpio = normalizar(texto)
    return re.sub(r'[\W\d_]+', '', limpio), re.sub(r'\D', '', limpio).lstrip('0')


def de_lista(cliente, solapa, **filtros):
    return m.Carga.objects.filter(cliente=cliente, solapa=solapa, **filtros).order_by('fecha', 'pk').values_list('datos', flat=True)


def clave_mov(cuenta, d):
    return cuenta, d['fecha'], Decimal(d['importe'])


def sumar(cliente, solapa, filas):
    """Las filas de la lista con lo que agregan los extractos. Sin extractos son las mismas de siempre."""
    cargados = list(vigentes(cliente).defer('contenido'))
    return combinar(cliente, solapa, filas, cargados) if cargados else filas


def combinar(cliente, solapa, filas, cargados):
    filas = list(filas)
    juntas = sumar_saldos(cliente, filas, cargados) if solapa == SALDOS else sumar_movimientos(filas, cargados)
    return sorted(juntas, key=lambda d: d['fecha'])


def sumar_movimientos(filas, cargados):
    """Dos iguales el mismo día son dos: se agregan solo los que faltan para llegar a los que trae el extracto."""
    escrita, estan, nuevas = {}, Counter(), []
    for d in filas:
        cuenta = clave_cuenta(d['cuenta'])
        escrita[cuenta] = d['cuenta'], d.get('empresa')
        estan[clave_mov(cuenta, d)] += 1
    for x in cargados:
        cuenta, propios = clave_cuenta(f'{x.banco} {x.cuenta}'), Counter()
        nombre, empresa = escrita.setdefault(cuenta, (f'{x.banco} {x.cuenta}', None))
        for d in x.movimientos:
            clave = clave_mov(cuenta, d)
            propios[clave] += 1
            if propios[clave] > estan[clave]:
                nuevas.append(dict(d, cuenta=nombre, empresa=empresa))
        estan |= propios
    if nuevas:
        marcar_pases(filas, nuevas)
    return filas + nuevas


def sumar_saldos(cliente, filas, cargados):
    escrita, por_dia = {}, {}
    for d in filas:
        cuenta = clave_cuenta(f"{d['banco']} {d['cuenta']}")
        escrita[cuenta] = d
        por_dia[cuenta, d['fecha']] = d
    cuantos = None
    for x in cargados:
        cuenta, propios = clave_cuenta(f'{x.banco} {x.cuenta}'), Counter(d['fecha'] for d in x.movimientos)
        como = escrita.setdefault(cuenta, dict(banco=x.banco, cuenta=x.cuenta, empresa=None))
        for dia, saldo in x.saldos.items():
            esta = por_dia.get((cuenta, dia))
            if esta is not None and Decimal(esta['saldo']) != Decimal(saldo):
                if cuantos is None:
                    lista = de_lista(cliente, MOVIMIENTOS, fecha__gte=min(e.desde for e in cargados), fecha__lte=max(e.hasta for e in cargados))
                    cuantos = Counter((clave_cuenta(d['cuenta']), d['fecha']) for d in lista)
                # Uno de los dos es de antes de que terminara el día: vale el que vio más movimientos.
                if propios[dia] <= cuantos[cuenta, dia]:
                    continue
            if esta is None or Decimal(esta['saldo']) != Decimal(saldo):
                por_dia[cuenta, dia] = dict(fecha=dia, banco=como['banco'], cuenta=como['cuenta'], empresa=como.get('empresa'), saldo=saldo, notas='Extracto cargado')
            if cuantos is not None:
                cuantos[cuenta, dia] = max(cuantos[cuenta, dia], propios[dia])
    return list(por_dia.values())


@lru_cache
def pases():
    """Las reglas de siempre para reconocer un pase entre cuentas propias. Se abren por su ruta, como las del cruce."""
    from .conectores import RAIZ
    ficha = importlib.util.spec_from_file_location('finauto_pases', RAIZ / 'lector' / 'pases_internos.py')
    modulo = importlib.util.module_from_spec(ficha)
    ficha.loader.exec_module(modulo)
    return modulo


def marcar_pases(filas, nuevas):
    """La otra punta de un pase puede estar en la lista o en otro extracto. Se mira solo alrededor de lo nuevo."""
    dias = [date.fromisoformat(d['fecha']) for d in nuevas]
    desde, hasta = (min(dias) - CERCA).isoformat(), (max(dias) + CERCA).isoformat()
    cerca = [d for d in (*filas, *nuevas) if desde <= d['fecha'] <= hasta]
    fichas = [{'Fecha': date.fromisoformat(d['fecha']), 'Importe': float(d['importe']), 'Banco / Cuenta': d['cuenta'], 'Categoria': d.get('categoria') or '', 'Observaciones': d.get('notas') or ''} for d in cerca]
    # Entre dos cuentas del mismo banco, a veces lo único que lo dice es el número de la otra cuenta escrito en el concepto.
    numeros = {d['cuenta']: clave_cuenta(d['cuenta'])[1] for d in (*filas, *nuevas)}
    for d, f in zip(nuevas, fichas[-len(nuevas):]):  # Lo nuevo quedó al final; lo que ya vino clasificado no se toca.
        cifras = re.sub(r'\D', '', d.get('concepto') or '')
        if f['Categoria'] in pases().CORREGIBLES and any(len(n) >= 7 and n in cifras for cuenta, n in numeros.items() if cuenta != d['cuenta']):
            f.update({'Categoria': pases().INTERNA, 'Medio de Pago': 'Transferencia', 'Observaciones': ' · '.join(p for p in ('INTERNO (no es ingreso ni gasto)', f['Observaciones']) if p)})
    pases().marcar(fichas)
    for d, f in zip(cerca, fichas):
        if f['Categoria'] != (d.get('categoria') or ''):
            d.update(categoria=f['Categoria'], medio=f['Medio de Pago'], notas=f['Observaciones'])


# --- Leer uno -----------------------------------------------------------------------------------

def leer(contenido, nombre, cuit=None):
    """Lo que dice el archivo. Se lee en otro proceso, sin la base ni las claves a mano, y con un tiempo máximo."""
    from .bajadas import ENTORNO
    from .recepcion import Rechazado, controlar_excel
    extension = next((e for firma, e, _ in TIPOS if contenido.startswith(firma)), None)
    if extension is None:
        raise ValidationError('El extracto tiene que ser el PDF o el Excel que da el banco.')
    if extension == '.xlsx':
        try:
            controlar_excel(contenido)
        except Rechazado:
            raise ValidationError('El Excel es demasiado grande. Bajá un período más corto.') from None
    numero = re.search(r'(?<!\d)\d{13,14}(?!\d)', nombre)
    with TemporaryDirectory(prefix='finauto-extracto-') as carpeta:
        trabajo = Path(carpeta)
        (trabajo / f'archivo{extension}').write_bytes(contenido)
        (trabajo / 'pedido.json').write_text(json.dumps(dict(numero=numero and numero[0], cuit=cuit)))
        try:
            subprocess.run([sys.executable, '-W', 'ignore', str(Path(__file__).parent / 'conectores' / 'extracto.py'), str(trabajo)], env={k: v for k, v in os.environ.items() if k in ENTORNO},
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=SEGUNDOS, check=True)
            leido = json.loads((trabajo / 'resultado.json').read_text())
        except (subprocess.SubprocessError, OSError, ValueError):
            raise ValidationError('No se pudo leer el archivo. Bajalo de nuevo del banco y probá otra vez.') from None
    if leido.get('error'):
        raise ValidationError(leido['error'])
    return leido


def cuentas_de(cliente, banco):
    """Los números que ya se conocen de ese banco, como están escritos."""
    numeros = {}
    for d in de_lista(cliente, SALDOS):
        if normalizar(d['banco']) == normalizar(banco):
            numeros[clave_cuenta(d['cuenta'])] = d['cuenta']
    for x in vigentes(cliente).only('banco', 'cuenta'):
        if normalizar(x.banco) == normalizar(banco):
            numeros.setdefault(clave_cuenta(x.cuenta), x.cuenta)
    return numeros


def saldos_de(cliente, banco, cuenta):
    clave = clave_cuenta(f'{banco} {cuenta}')
    return {date.fromisoformat(d['fecha']): Decimal(d['saldo']) for d in sumar(cliente, SALDOS, de_lista(cliente, SALDOS)) if clave_cuenta(f"{d['banco']} {d['cuenta']}") == clave}


def coincide(extracto, saldos):
    """¿Los saldos de los días que comparten son los mismos? None si no hay con qué comparar. El último día puede estar a medias."""
    comunes = [saldos[d] == Decimal(v) for d, v in ((date.fromisoformat(d), v) for d, v in extracto.saldos.items()) if d in saldos and d < extracto.hasta]
    return any(comunes) if comunes else None


def comparar(cliente, extracto, cuenta):
    """Qué agrega este extracto a lo que ya está."""
    clave, estan = clave_cuenta(f'{extracto.banco} {cuenta}'), Counter()
    lista = de_lista(cliente, MOVIMIENTOS, fecha__gte=extracto.desde, fecha__lte=extracto.hasta)
    otros = [x for x in vigentes(cliente).defer('contenido') if x.pk != extracto.pk]
    for d in sumar_movimientos(list(lista), otros):
        estan[clave_mov(clave_cuenta(d['cuenta']), d)] += 1
    nuevos, propios = [], Counter()
    for d in extracto.movimientos:
        k = clave_mov(clave, d)
        propios[k] += 1
        if propios[k] > estan[k]:
            nuevos.append(d)
    saldos, hueco = saldos_de(cliente, extracto.banco, cuenta), None
    antes = max((d for d in saldos if d < extracto.desde), default=None)
    if antes:
        primero = extracto.desde.isoformat()
        empieza = Decimal(extracto.saldos[primero]) - sum(Decimal(d['importe']) for d in extracto.movimientos if d['fecha'] == primero)
        if abs(empieza - saldos[antes]) > CENTAVOS:
            hueco = dict(desde=antes, hasta=extracto.desde, importe=empieza - saldos[antes])
    return dict(nuevos=nuevos, estaban=len(extracto.movimientos) - len(nuevos), hueco=hueco, ajena=coincide(extracto, saldos) is False,
                dias_nuevos=[d for d in extracto.saldos if date.fromisoformat(d) not in saldos])


# --- Guardar --------------------------------------------------------------------------------------

class Cargador:
    """Subir, cargar y quitar. Cada cosa pasa por `acceso`, que mira el permiso y anota quién fue."""

    def __init__(self, acceso, cliente):
        self.acceso, self.cliente = acceso, cliente

    def _trabar(self):
        m.Cliente.objects.select_for_update().get(pk=self.cliente.pk)

    def subir(self, archivo):
        """Lo deja leído, sin sumarlo a nada. Si ya estaba cargado, devuelve ese."""
        from .cruce import configuracion
        from .gestion import limpiar_nombre
        if archivo.size > MEGAS * 1024 * 1024:
            raise ValidationError(f'El archivo pesa más de {MEGAS} MB.')
        contenido = archivo.read()
        huella = hashlib.sha256(contenido).hexdigest()
        repetido = vigentes(self.cliente).filter(sha256=huella).first()
        if repetido:
            return repetido
        cfg = configuracion(self.cliente)
        leido = leer(contenido, archivo.name, cfg and cfg.get('cuit_propio'))
        dias = sorted(leido['saldos'])
        desde, hasta = date.fromisoformat(dias[0]), date.fromisoformat(dias[-1])
        if hasta > timezone.localdate():
            raise ValidationError('El extracto tiene movimientos con fecha futura.')
        if m.Cuenta.objects.filter(cliente=self.cliente, entidad__iexact=nombre_banco(leido['banco'])).exists():
            raise ValidationError(f"{nombre_banco(leido['banco'])} ya está conectado: no hace falta cargarlo.")
        nuevo = m.Extracto(cliente=self.cliente, creado_por=self.acceso.usuario, nombre=limpiar_nombre(archivo.name, 'extracto'), sha256=huella, contenido=contenido, banco=leido['banco'], cuenta='', desde=desde, hasta=hasta,
                           saldo=Decimal(leido['saldos'][dias[-1]]), movimientos=leido['movimientos'], saldos=leido['saldos'], con_numero=bool(leido['cuenta']))
        conocidas = cuentas_de(self.cliente, leido['banco'])
        if leido['cuenta']:
            nuevo.cuenta = conocidas.get(clave_cuenta(leido['cuenta']), leido['cuenta'])
        else:
            # No dice de qué cuenta es. Si los saldos son los de una sola, es esa.
            iguales = [c for c in conocidas.values() if coincide(nuevo, saldos_de(self.cliente, nuevo.banco, c))]
            nuevo.cuenta, nuevo.con_numero = (iguales[0], True) if len(iguales) == 1 else ('', False)
        with transaction.atomic():
            self._trabar()
            # Los que se subieron y nadie cargó no se guardan.
            m.Extracto.objects.filter(cliente=self.cliente, cargado_en=None, creado__lt=timezone.now() - timedelta(days=1)).delete()
            m.Extracto.objects.filter(cliente=self.cliente, cargado_en=None, creado_por=self.acceso.usuario).delete()
            return self.acceso.guardar(nuevo)

    def elegir(self, extracto, puesta):
        """La cuenta: la que dice el archivo o la que escribió la persona."""
        if extracto.con_numero:
            return extracto.cuenta
        numero = ' '.join((puesta or '').split())
        if not re.fullmatch(r'[0-9][0-9 /.-]{2,38}[0-9]', numero):
            raise ValidationError('Falta el número de cuenta.')
        return cuentas_de(self.cliente, extracto.banco).get(clave_cuenta(numero), numero)

    @transaction.atomic
    def cargar(self, extracto, puesta=None):
        self._trabar()
        extracto = m.Extracto.objects.filter(pk=extracto.pk, borrado_en=None).first()
        if extracto is None:
            raise ValidationError('Ese extracto ya no está. Subilo de nuevo.')
        if extracto.cargado_en:
            return extracto  # Dos toques seguidos en el botón.
        extracto.cuenta = self.elegir(extracto, puesta)
        hay = comparar(self.cliente, extracto, extracto.cuenta)
        if hay['ajena']:
            raise ValidationError('Los saldos no coinciden con los que ya hay de esa cuenta. Fijate si es de otra.')
        if not hay['nuevos'] and not hay['dias_nuevos']:
            raise ValidationError('Ya estaba todo cargado.')
        extracto.agrego, extracto.cargado_en = len(hay['nuevos']), timezone.now()
        return self.acceso.guardar(extracto)

    @transaction.atomic
    def quitar(self, extracto):
        self._trabar()
        extracto = m.Extracto.objects.filter(pk=extracto.pk, borrado_en=None).first()
        if extracto:
            extracto.borrado_en = timezone.now()
            self.acceso.guardar(extracto)
