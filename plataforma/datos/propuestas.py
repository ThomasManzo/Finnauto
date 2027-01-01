"""«Para aprobar»: administración propone qué pagar, el dueño decide viendo la caja. La plataforma no paga nada.

Una propuesta vale mientras eso siga pendiente y no haya aumentado: si cambió, hay que volver a decidir.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from . import models as m
from .compromisos import nombre_simple
from .gestion import Gestion, leer_dia, por_pagar

MAXIMO = 60
PROPUESTO, APROBADO, RECHAZADO = m.Propuesta.Estado.values


def huella(f):
    """Lo que vio quien decide: cuánto, en qué moneda y a quién."""
    return f"{f['importe']} {f['moneda']} {nombre_simple(f['quien'])}"


def armar(cliente, hoy):
    """Lo propuesto que sigue pendiente, y lo demás que se podría proponer: lo vencido y lo de los próximos 30 días."""
    filas, vigentes = por_pagar(cliente, hoy), {(p.origen, p.clave): p for p in m.Propuesta.objects.filter(cliente=cliente, borrado_en=None).select_related('creado_por', 'resuelto_por')}
    puestas, libres = [], []
    for f in filas:
        if f.get('aparte') or not f['clave']:
            continue
        p = next((vigentes[x['origen'], x['clave']] for x in (f, *f['gemelos']) if (x['origen'], x['clave']) in vigentes), None)
        if p:
            # Se aprobó un importe: si ahora hay que pagar más, no está aprobado. Si se pagó una parte, queda aprobado el resto.
            cambio = f['importe'] > p.importe or f['moneda'] != p.moneda or nombre_simple(f['quien']) != nombre_simple(p.quien)
            puestas.append(dict(f, propuesta=p, cambio=cambio, estado=PROPUESTO if cambio else p.estado))
        elif f['cuando'] is None or (f['cuando'] - hoy).days <= 30:
            libres.append(f)
    return puestas, libres


def por_decidir(cliente, hoy):
    """Lo que hoy espera una decisión: sin lo que ya se pagó y con lo aprobado que después aumentó."""
    if not m.Propuesta.objects.filter(cliente=cliente, borrado_en=None).exists():
        return []
    return [f for f in armar(cliente, hoy)[0] if f['estado'] == PROPUESTO]


class Propuestas(Gestion):
    def _decide(self):
        if not self.acceso.puede_aprobar(self.cliente):
            raise PermissionDenied('Aprobar pagos es del dueño.')

    def _una(self, pk):
        p = m.Propuesta.objects.filter(cliente=self.cliente, borrado_en=None, pk=pk).first() if str(pk or '').isdigit() else None
        fila = p and next((f for f in armar(self.cliente, self.hoy)[0] if f['propuesta'].pk == p.pk), None)
        if not fila:
            raise ValidationError('Ese pago ya no está pendiente.')
        return p, fila

    @transaction.atomic
    def proponer(self, elegidos, dia):
        self._trabar()
        dia = leer_dia(dia, 'qué día se paga', self.hoy, self.hoy + timedelta(days=60), 'El día de pago tiene que ser de hoy en adelante.')
        libres = {f"{f['origen']} {f['clave']}": f for f in armar(self.cliente, self.hoy)[1]}
        suyos = [libres[x] for x in dict.fromkeys(elegidos) if x in libres]
        if not suyos:
            raise ValidationError('Elegí al menos un pago.')
        if len(suyos) > MAXIMO:
            raise ValidationError(f'Se pueden proponer hasta {MAXIMO} juntos.')
        for f in suyos:
            self._guardar(m.Propuesta, origen=f['origen'], clave=f['clave'], importe=f['importe'], moneda=f['moneda'], quien=f['quien'], dia=dia)
        return suyos

    @transaction.atomic
    def decidir(self, pk, estado, queda):
        self._decide()
        self._trabar()
        p, fila = self._una(pk)
        if estado not in (APROBADO, RECHAZADO):
            raise ValidationError('No se entendió qué hacer.')
        if queda != huella(fila):
            raise ValidationError('Ese pago cambió mientras lo mirabas. Fijate y volvé a decidir.')
        p.estado, p.importe, p.moneda, p.quien, p.resuelto_en, p.resuelto_por = estado, fila['importe'], fila['moneda'], fila['quien'], timezone.now(), self.acceso.usuario
        self.acceso.guardar(p)
        return fila

    @transaction.atomic
    def aprobar_todo(self, vistas):
        """Solo lo que estaba a la vista, como se vio."""
        filas = [self.decidir(pk, APROBADO, queda) for pk, _, queda in (v.partition(' ') for v in dict.fromkeys(vistas))]
        if not filas:
            raise ValidationError('No hay nada para aprobar.')
        return filas

    @transaction.atomic
    def postergar(self, pk, dia):
        self._decide()
        p, fila = self._una(pk)
        self.pasar(fila['origen'], fila['clave'], dict(queda=str(fila['importe']), dia=dia))
        self.sacar(pk)
        return fila

    @transaction.atomic
    def sacar(self, pk):
        self._trabar()
        p, fila = self._una(pk)
        if p.estado != PROPUESTO or p.creado_por_id != self.acceso.usuario.pk:
            self._decide()  # Lo que ya se decidió, o lo que propuso otro, lo saca quien decide.
        p.borrado_en = timezone.now()
        self.acceso.guardar(p)
        return fila


def la_caja(cliente, hoy, puestas):
    """Cómo queda la caja pagando lo propuesto, y por separado solo lo aprobado. None si no hay saldo o falta la cotización."""
    from .caja_futura import reunir
    r = reunir(cliente, hoy)
    if r is None:
        return None
    def suma(estados):
        total = Decimal(0)
        for f in puestas:
            if f['estado'] in estados:
                if f['moneda'] != 'ARS' and not r['tasa']:
                    return None
                total += f['importe'] if f['moneda'] == 'ARS' else (f['importe'] * r['tasa']).quantize(Decimal('0.01'))
        return total
    aprobado, todo = suma((APROBADO,)), suma((APROBADO, PROPUESTO))
    return None if todo is None else dict(hoy=r['grupo']['total'], aprobado=aprobado, todo=todo, queda=r['grupo']['total'] - todo)
