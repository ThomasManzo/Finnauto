"""«Caja mes a mes»: con cuánto empezó, qué entró, qué salió y con cuánto terminó cada mes.

Los saldos de Galicia salen del extracto, no del saldo informado de cada día: a fin de mes el banco puede informar plata que
en el extracto figura con fecha del día hábil siguiente, y así el mes no cerraría con sus propios movimientos.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import F
from django.utils import timezone

from . import models as m
from .resumen_caja import resumen_caja
from .tablas import mostrar

MESES_A_LA_VISTA = 4
DIAS_SALDO = 3
ARCHIVOS = {'Galicia': 'galicia_movimientos.csv', 'Mercado Pago': 'mp_liberaciones.csv'}
# Va el neto y no cada lado: Mercado Pago aparta plata y la devuelve el mismo día, y eso infla los dos por igual. Qué entró y qué salió está abajo, por categoría.
FILAS = (('empezo', 'Saldo al empezar'), ('neto', 'Ingresos menos egresos'), ('pases', 'Pases propios que cruzan de mes'), ('diferencia', 'Diferencia sin explicar'),
         ('termino', 'Saldo al terminar'))


def saldo_antes(cuenta, dia, hoy):
    """Lo que había en la cuenta al empezar ese día. None si no hay de dónde saberlo."""
    if cuenta.entidad == 'Galicia':
        q = m.Movimiento.objects.filter(cliente=cuenta.cliente_id, cuenta=cuenta, moneda=cuenta.moneda, fuente='galicia_movimientos.csv')
        ultimo = q.filter(fecha__lt=dia).order_by('-fecha', F('orden_origen').desc(nulls_last=True), '-pk').first()
        if ultimo:
            return ultimo.saldo
        # Es el primer mes con extracto: el saldo de antes es el del primer movimiento sin ese movimiento.
        primero = q.order_by('fecha', F('orden_origen').asc(nulls_first=True), 'pk').first()
        return primero.saldo - primero.monto if primero and primero.saldo is not None else None
    # Mercado Pago informa todos los días: uno más viejo que esto no es el saldo de ese momento.
    return m.SaldoDiario.objects.filter(cliente=cuenta.cliente_id, cuenta=cuenta, moneda=cuenta.moneda, fuente='mp_saldo.csv',
        fecha__lt=dia, fecha__gte=min(dia, hoy + timedelta(days=1)) - timedelta(days=DIAS_SALDO)).exclude(disponible=None).order_by('-fecha').values_list('disponible', flat=True).first()


def empezo_a_tener_datos(cuenta):
    if cuenta.entidad == 'Galicia':
        q = m.Movimiento.objects.filter(cuenta=cuenta, fuente='galicia_movimientos.csv')
    else:
        q = m.Liberacion.objects.filter(cuenta=cuenta, fuente='mp_liberaciones.csv')
    return q.order_by('fecha').values_list('fecha', flat=True).first()


def caja_mes_a_mes(cliente, mes, meses):
    """Una tabla por moneda, con el mes elegido y los anteriores. Solo meses en los que ya había datos de todas las cuentas.

    Se controla cada cuenta por separado: dos errores opuestos dan cero en el total.
    """
    from .resumen import cubierto, limites_mes, nombre_mes
    hoy = timezone.localdate()
    por_moneda = defaultdict(list)
    for cuenta in m.Cuenta.objects.filter(cliente=cliente, entidad__in=('Galicia', 'Mercado Pago')).order_by('entidad', 'pk'):
        por_moneda[cuenta.moneda].append((cuenta, empezo_a_tener_datos(cuenta)))
    for cuentas in por_moneda.values():
        entidades = [c.entidad for c, _ in cuentas]
        for c, _ in cuentas:
            c.nombre = f'{c.entidad} {c.identificador}' if entidades.count(c.entidad) > 1 else c.entidad
    columnas = defaultdict(list)
    for clave in sorted(x for x in meses if x <= mes)[-MESES_A_LA_VISTA:]:
        primero, siguiente = limites_mes(clave)
        flujo, por_cuenta = {}, {}

        def anotar(nombre, valor, _, **d):
            flujo.setdefault((nombre, d.get('moneda')), valor)
            por_cuenta[nombre, d.get('moneda'), d.get('cuenta')] = valor
        resumen_caja(anotar, cliente, primero, siguiente)
        enteros = {entidad: cubierto(cliente, archivo, siguiente) for entidad, archivo in ARCHIVOS.items()}
        for moneda, cuentas in por_moneda.items():
            if any(desde is None or desde >= siguiente for _, desde in cuentas):
                continue
            puntas, no_cierran, avisos = [[], []], [], []
            for c, desde in cuentas:
                movio = por_cuenta.get((f"{'galicia' if c.entidad == 'Galicia' else 'mp'}_neto", moneda, c.identificador))
                antes, despues = (saldo_antes(c, dia, hoy) for dia in (primero, siguiente))
                if not enteros[c.entidad]:
                    # Sin una bajada posterior al mes, lo que falta no se ve: el saldo de antes repetido diría que no se movió nada.
                    avisos.append(f'{c.nombre} puede estar incompleto: no hay una bajada entera posterior.')
                    if c.entidad == 'Galicia' and not m.Movimiento.objects.filter(cuenta=c, fuente=ARCHIVOS['Galicia'], fecha__gte=primero, fecha__lt=siguiente).exists():
                        despues = None
                if desde > primero:
                    avisos.append(f'{c.nombre} tiene datos desde el {desde:%d/%m}.')
                puntas[0].append(antes)
                puntas[1].append(despues)
                if None not in (antes, despues, movio) and despues - antes - movio:
                    no_cierran.append((c.nombre, mostrar(despues - antes - movio, 'n', moneda)))
            empezo, termino = (None if None in p else sum(p, Decimal(0)) for p in puntas)
            entro, salio, pases = (flujo.get((x, moneda)) for x in ('caja_consolidada_entradas', 'caja_consolidada_salidas', 'pases_neto_mes'))
            diferencia = None if None in (empezo, termino, entro, salio) else termino - empezo - entro - salio - (pases or 0)
            columnas[moneda].append(dict(clave=clave, nombre=nombre_mes(clave).split()[0], elegido=clave == mes, empezo=empezo, entro=entro, salio=salio, neto=None if None in (entro, salio) else entro + salio,
                                         pases=pases, termino=termino, diferencia=diferencia, no_cierran=no_cierran, avisos=avisos))
    tablas = []
    for moneda, lista in sorted(columnas.items()):
        filas = [dict(nombre=nombre, codigo=codigo, valores=[dict(texto=mostrar(c[codigo], 'n', moneda), elegido=c['elegido']) for c in lista])
                 for codigo, nombre in FILAS if codigo not in ('pases', 'diferencia') or any(c[codigo] for c in lista)]
        tablas.append(dict(moneda=moneda, meses=lista, filas=filas, no_cierran=[c for c in lista if c['no_cierran']], avisos=[c for c in lista if c['avisos']]))
    return tablas
