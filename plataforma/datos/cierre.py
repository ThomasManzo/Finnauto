"""«Cierre»: la lista de lo que falta para dar un mes por terminado, y la carpeta con todo para el contador."""
from collections import defaultdict
import csv
from datetime import timedelta
from io import BytesIO, StringIO
import zipfile

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from . import iibb, iva
from . import models as m
from .asientos import SIN_CLASIFICAR, codigos, excel, renglones, reunir
from .bancos import hasta_donde
from .gastos import CONTEO, lleva_caja, vigentes as gastos_vigentes
from .gestion import Gestion, adjuntos, por_cobrar, por_pagar
from .mes_categorias import ultimo_habil

QUE, MES_CERRADO = 'cierre', 'mes'
ABIERTO = 'abierto'
GRANDE = 200 * 1024 * 1024
SIN_USO = 60


def hechos(cliente, mes):
    """{paso: quién y cuándo lo dio por hecho}."""
    inicio = f'{mes:%Y-%m} '
    return {r.clave.removeprefix(inicio): r for r in m.Revisado.objects.filter(cliente=cliente, que=QUE, clave__startswith=inicio).exclude(nota=ABIERTO).select_related('creado_por')}


def hasta_que_dia(cliente):
    """Lo último que hay de cada cuenta, venga por la planilla o por una conexión."""
    ultimos = dict(hasta_donde(cliente))
    cuentas = defaultdict(list)
    for entidad, numero, moneda, dia in m.SaldoDiario.objects.filter(cliente=cliente).values_list('cuenta__entidad', 'cuenta__identificador', 'moneda').annotate(dia=Max('fecha')).order_by('dia'):
        cuentas[entidad].append((dia, f'{moneda} {numero[-4:]}'))
    for entidad, suyas in cuentas.items():
        ultimo = ultimos[entidad] = max(suyas[-1][0], ultimos.get(entidad, suyas[-1][0]))
        # Una que quedó atrás no se ve si otra del mismo banco está al día. La que no se mueve hace mucho ya no se usa.
        ultimos.update({f'{entidad} {cual}': dia for dia, cual in suyas if ultimo - timedelta(days=SIN_USO) < dia < ultimo})
    return ultimos


def pasos(cliente, mes, hoy):
    """Cada paso: qué es, si está, qué falta y a dónde ir. `bien` en None es que lo dice una persona."""
    fin, lista, libros = iva.siguiente(mes) - timedelta(days=1), [], iva.Libros(cliente)
    s = lambda n, uno, varios: f'{n} {uno if n == 1 else varios}'

    def sumar(clave, nombre, bien, falta='', enlace='', con_mes=True):
        lista.append(dict(clave=clave, nombre=nombre, bien=bien, falta='' if bien else falta, enlace=enlace, con_mes=con_mes))
    cortos = [f'{nombre} llega al {dia:%d/%m}' for nombre, dia in sorted(hasta_que_dia(cliente).items()) if dia < ultimo_habil(fin)]
    hay_bancos = bool(hasta_que_dia(cliente))
    sumar('bancos', 'Los bancos llegan hasta fin de mes', hay_bancos and not cortos, ', '.join(cortos) or 'No hay ningún banco', 'extractos', False)
    filas = reunir(cliente, mes, iva.siguiente(mes))
    sin_saber = sum(f['contra'] == SIN_CLASIFICAR for f in filas)
    sumar('clasificar', 'Se sabe de qué es cada movimiento', bool(filas) and not sin_saber, s(sin_saber, 'movimiento sin clasificar', 'movimientos sin clasificar') if filas else 'No hay movimientos de este mes', 'clasificar')
    if lleva_caja(cliente, 'ARS') and gastos_vigentes(cliente).filter(tipo=CONTEO, moneda='ARS').exists():
        contada = gastos_vigentes(cliente).filter(tipo=CONTEO, moneda='ARS', dia__gte=fin - timedelta(days=3), dia__lte=fin + timedelta(days=5)).exists()
        sumar('caja', 'La caja en efectivo se contó', contada, 'Falta contarla cerca de fin de mes', 'gastos', False)
    for lado, nombre in ((por_pagar, 'pago'), (por_cobrar, 'cobro')):
        viejos = sum(1 for f in lado(cliente, hoy) if f['cuando'] and mes <= f['cuando'] <= min(fin, hoy - timedelta(days=1)))
        sumar(nombre + 's', f'Los {nombre}s del mes están marcados', not viejos, s(viejos, f'{nombre} vencido sin marcar', f'{nombre}s vencidos sin marcar'), nombre + 's', False)
    for lado, nombre in ((iva.VENTAS, 'Las facturas hechas'), (iva.COMPRAS, 'Las facturas recibidas')):
        sumar(f'arca-{lado}', f'{nombre}, bajadas de ARCA', libros.entero(lado, mes), 'Falta el archivo de ARCA con el mes terminado', 'iva')
    sumar('iva', 'La declaración de IVA', mes in libros.declarado, 'Falta subirla', 'iva')
    sumar('iibb', 'Ingresos Brutos', bool((c := iibb.cuentas(cliente, libros, mes))['filas'] and c['completo']), 'Falta completar el mes', 'ingresos_brutos')
    sumar('sueldos', 'Sueldos y cargas sociales', None)
    sumar('contador', 'El contador ya tiene la carpeta', None)
    dados = hechos(cliente, mes)
    for p in lista:
        p['a_mano'] = dados.get(p['clave'])
        p['listo'] = bool(p['bien'] or p['a_mano'])
    return lista, dados.get(MES_CERRADO)


class Cierre(Gestion):
    @transaction.atomic
    def marcar(self, mes, paso, hecho):
        self._trabar()
        clave = f'{mes:%Y-%m} {paso}'
        fila = m.Revisado.objects.filter(cliente=self.cliente, que=QUE, clave=clave).first()
        if fila is None:
            if hecho:
                self._guardar(m.Revisado, que=QUE, clave=clave)
        else:
            fila.nota = '' if hecho else ABIERTO
            if hecho:
                fila.creado, fila.creado_por = timezone.now(), self.acceso.usuario
            self.acceso.guardar(fila)

    @transaction.atomic
    def cerrar(self, mes, hecho):
        self._trabar()  # Antes de mirar: que nadie desmarque un paso mientras se cierra.
        lista, _ = pasos(self.cliente, mes, self.hoy)
        if hecho and mes >= self.hoy.replace(day=1):
            raise ValidationError('El mes todavía no terminó.')
        if hecho and (faltan := sum(not p['listo'] for p in lista)):
            raise ValidationError(f"Todavía falta{'n' * (faltan > 1)} {faltan} paso{'s' * (faltan > 1)}.")
        self.marcar(mes, MES_CERRADO, hecho)


def carpeta(cliente, mes):
    """Un ZIP con los asientos, los comprobantes, los extractos y lo de ARCA de ese mes. Devuelve el contenido y qué lleva."""
    hasta, salida, lleva, puestos, pesa = iva.siguiente(mes), BytesIO(), [], set(), 0

    def nombre_libre(ruta):
        n, (raiz, punto, final) = 1, ruta.rpartition('.')
        while ruta.casefold() in puestos:
            n += 1
            ruta = f'{raiz} ({n}){punto}{final}'
        puestos.add(ruta.casefold())
        return ruta
    limpio = lambda texto: ''.join(c if c.isalnum() or c in ' .,-_()' else '-' for c in texto).strip(' .')[:110] or 'archivo'
    with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
        def sumar(carpeta_, nombre, contenido):
            nonlocal pesa
            pesa += len(contenido)
            if pesa > GRANDE:
                raise ValidationError('La carpeta es demasiado grande para bajarla junta.')
            z.writestr(nombre_libre(f'{carpeta_}{limpio(nombre)}'), contenido)
        libro = renglones(reunir(cliente, mes, hasta))
        if libro:
            sumar('', f'Asientos {mes:%Y-%m}.xlsx', excel(libro, codigos(cliente)))
            lleva.append('asientos')
        # Los archivos de cada pago o cobro: los de comprobantes de ese mes y los de lo que se marcó ese mes.
        del_mes = {(x.origen, x.clave): f'{x.dia:%d-%m} {x.quien}' for x in m.Marca.objects.filter(cliente=cliente, tipo=m.Marca.Tipo.PAGO, deshecha_en=None, dia__gte=mes, dia__lt=hasta)}
        from .gestion import origen_de
        for c in m.Comprobante.objects.filter(cliente=cliente, borrado_en=None, fecha__gte=mes, fecha__lt=hasta):
            del_mes.setdefault((origen_de(c), str(c.pk)), f'{c.fecha:%d-%m} {c.quien}')
        cuantos = 0
        for a in adjuntos(cliente).order_by('pk').iterator():  # De a uno: todos juntos no entran en la memoria.
            if (a.origen, a.clave) in del_mes:
                sumar('Comprobantes/', f'{del_mes[a.origen, a.clave]} {a.nombre}', bytes(a.contenido))
                cuantos += 1
        extractos = m.Extracto.objects.filter(cliente=cliente, desde__lt=hasta, hasta__gte=mes).exclude(cargado_en=None).order_by('banco', 'pk').defer('contenido')
        for x in extractos.iterator():
            sumar('Extractos/', f'{x.banco} {x.nombre}', bytes(x.contenido))
        libros = m.LibroArca.objects.filter(cliente=cliente, borrado_en=None, desde__lt=hasta, hasta__gte=mes).order_by('lado', 'pk').defer('contenido')
        for x in libros.iterator():
            sumar('ARCA/', x.nombre, bytes(x.contenido))
        facturas = m.Factura.objects.filter(cliente=cliente, estado='autorizada', fecha__gte=mes, fecha__lt=hasta).exclude(ambiente='prueba').order_by('tipo', 'punto', 'numero')
        if facturas:
            texto = StringIO()
            escribir = csv.writer(texto, delimiter=';')
            escribir.writerow(('Fecha', 'Tipo', 'Punto de venta', 'Número', 'Cliente', 'Documento', 'Neto', 'Exento', 'IVA', 'Total', 'CAE', 'Moneda', 'Tipo de cambio'))
            # Un nombre que empiece con «=» se abriría como una fórmula.
            seguro = lambda t: "'" + t if t[:1] in '=+-@\t' else t
            for f in facturas:
                escribir.writerow((f'{f.fecha:%d/%m/%Y}', f.tipo, f.punto, f.numero, seguro(f.receptor), f.documento, *(str(x).replace('.', ',') for x in (f.neto, f.exento, f.iva, f.total)), f.cae, f.moneda, str(f.cambio or '').replace('.', ',')))
            sumar('', f'Facturas hechas {mes:%Y-%m}.csv', texto.getvalue().encode('utf-8-sig'))
        lleva += [f'{n} {uno if n == 1 else varios}' for n, uno, varios in ((cuantos, 'comprobante', 'comprobantes'), (extractos.count(), 'extracto', 'extractos'),
                  (libros.count(), 'archivo de ARCA', 'archivos de ARCA'), (len(facturas), 'factura hecha', 'facturas hechas')) if n]
    return salida.getvalue(), lleva
