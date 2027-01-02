"""El IVA de cada mes y el control de facturas, con lo que se baja de ARCA.

IVA de ventas = facturas y notas de débito hechas + notas de crédito recibidas. IVA de compras = facturas recibidas + notas de crédito hechas + aduana.
Es la misma cuenta que hace la declaración (F.2051). Lo que sobra a favor pasa al mes siguiente.
"""
import hashlib
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from . import models as m
from .arca import cuit_valido
from .asientos import PASES, reunir
from .bancos import normalizar
from .conectores.comprobante import CLASES
from .conectores.libro_arca import NOTAS_DE_CREDITO, SIN_CREDITO
from .gestion import Gestion, leer_importe, limpiar_nombre
from .lectura import NoSeLeyo, con_guiones, cuit_propio, leer_aparte
from .resumen import limites_mes
from .resumen_mes import motivo_estado

VENTAS, COMPRAS, DECLARACION = m.LibroArca.Lado.VENTAS, m.LibroArca.Lado.COMPRAS, m.LibroArca.Lado.DECLARACION
MEGAS, SEGUNDOS, ARCHIVOS = 10, 40, 12
CERO = Decimal(0)
ANULADAS = {'CANCELADA', 'ANULADA', 'DEVUELTA'}
MUCHAS = 20  # Con menos, que ninguna coincida puede ser casualidad.
# Una venta puede facturarse unos días después; antes de eso no se dice que falte.
ESPERA, CERCA, ANTES, DESPUES, AL_LADO = timedelta(days=7), timedelta(days=5), timedelta(days=15), timedelta(days=1), timedelta(days=60)
CENTAVO, REDONDEO = Decimal('0.01'), Decimal(1)
PAGO_ANTES, PAGO_DESPUES = timedelta(days=5), timedelta(days=90)


def signo(tipo):
    return -1 if tipo in NOTAS_DE_CREDITO else 1


def clase(tipo):
    return CLASES.get(tipo, 'Liquidación' if tipo in range(60, 66) else 'Comprobante')


# --- Los archivos ----------------------------------------------------------------------------

def vigentes(cliente):
    return m.LibroArca.objects.filter(cliente=cliente, borrado_en=None).order_by('creado', 'pk')


def clave(lado, x):
    # El que emite numera lo suyo: en las compras, el mismo número de dos proveedores son dos facturas.
    return (x['tipo'], x['punto'], x['numero'], x['doc'] if lado == COMPRAS else '')


def como_dato(x):
    return dict(x, fecha=date.fromisoformat(x['fecha']), neto=Decimal(x['neto']), iva=Decimal(x['iva']), otros=Decimal(x['otros']) if 'otros' in x else None, total=Decimal(x['total']))


class Libros:
    """Todo lo de ARCA de un cliente, leído una vez."""
    def __init__(self, cliente):
        self.cliente, self.archivos = cliente, list(vigentes(cliente).defer('contenido').select_related('creado_por'))
        juntos, self.declarado = {VENTAS: {}, COMPRAS: {}}, {}
        for a in self.archivos:  # El último archivo manda.
            if a.lado == DECLARACION:
                self.declarado[a.desde] = {k: Decimal(v) for k, v in a.datos.items()}
            else:
                juntos[a.lado].update((clave(a.lado, x), x) for x in a.datos)
        self.ventas, self.compras = (sorted(map(como_dato, juntos[lado].values()), key=lambda x: (x['fecha'], x['tipo'], x['punto'], x['numero'])) for lado in (VENTAS, COMPRAS))
        self.cargado = {x.mes: x for x in m.IvaMes.objects.filter(cliente=cliente)}
        self.cuits = {a.cuit for a in self.archivos if a.cuit}

    def meses(self):
        return sorted({x['fecha'].replace(day=1) for x in (*self.ventas, *self.compras)} | set(self.declarado))

    def del_mes(self, lado, mes):
        hasta = siguiente(mes)
        return [x for x in (self.ventas if lado == VENTAS else self.compras) if mes <= x['fecha'] < hasta]

    def entero(self, lado, mes):
        """Si ese mes se bajó de ARCA cuando ya había terminado. Antes de eso, todavía le pueden faltar comprobantes."""
        return any(a.lado == lado and a.desde < siguiente(mes) and a.hasta >= mes and timezone.localdate(a.creado) >= siguiente(mes) for a in self.archivos)


def siguiente(mes):
    return limites_mes(f'{mes:%Y-%m}')[1]


# --- El IVA ----------------------------------------------------------------------------------

def cuenta_del_mes(libros, mes, tecnico, libre):
    """`tecnico` y `libre`: lo que quedó a favor del mes anterior. None si no se sabe."""
    ventas, recibidas = libros.del_mes(VENTAS, mes), libros.del_mes(COMPRAS, mes)
    compras = [x for x in recibidas if x['tipo'] not in SIN_CREDITO]
    suma = lambda filas, de: sum((x['iva'] for x in filas if signo(x['tipo']) == de), CERO)
    cargado, dj = libros.cargado.get(mes), libros.declarado.get(mes)
    r = dict(mes=mes, facturado=suma(ventas, 1), notas_recibidas=suma(compras, -1), comprado=suma(compras, 1), notas_hechas=suma(ventas, -1),
             importacion=cargado.importacion if cargado else CERO, a_cuenta=cargado.a_cuenta if cargado else CERO, dj=dj, hay_ventas=bool(ventas), hay_compras=bool(recibidas))
    if dj:
        tecnico, libre = dj['tecnico_anterior'], dj['libre_anterior']
    r.update(debito=r['facturado'] + r['notas_recibidas'], credito=r['comprado'] + r['notas_hechas'] + r['importacion'], tecnico_anterior=tecnico, libre_anterior=libre)
    queda = r['debito'] - r['credito'] - (tecnico or CERO)
    posicion = max(queda, CERO) - (libre or CERO) - r['a_cuenta']
    r.update(tecnico=max(-queda, CERO), libre=max(-posicion, CERO), pagar=max(posicion, CERO))
    return r


def cuentas(libros, hasta):
    """Mes por mes hasta el pedido: lo que sobra de uno entra en el siguiente. Lo presentado le gana a lo calculado."""
    meses = [x for x in libros.meses() if x <= hasta]
    r, mes, tecnico, libre = None, meses[0] if meses else hasta, None, None
    while mes <= hasta:
        r = cuenta_del_mes(libros, mes, tecnico, libre)
        if r['dj']:
            tecnico, libre = r['dj']['tecnico'], r['dj']['libre']
        elif r['hay_ventas'] and r['hay_compras'] and tecnico is not None:
            tecnico, libre = r['tecnico'], r['libre']
        else:
            tecnico = libre = None  # Con un mes incompleto no se sabe qué sobró.
        mes = siguiente(mes)
    return r


# --- El control de facturas ------------------------------------------------------------------

def importes(v):
    return {v.bruto, v.bruto + v.envio_cobrado, v.bruto + v.descuentos}


def sin_las_anuladas(facturas, notas):
    """Saca cada factura que ya tiene su nota de crédito: mismo cliente, mismo importe y de antes."""
    quedan = sorted(facturas, key=lambda x: (x['fecha'], x['numero']))
    for nota in sorted(notas, key=lambda x: x['fecha']):
        suya = next((x for x in reversed(quedan) if (x['doc'], x['total']) == (nota['doc'], nota['total']) and x['fecha'] <= nota['fecha']), None)
        if suya:
            quedan.remove(suya)
    return quedan


def dos_que_sumen(ventas, total):
    """De la más chica y de la más grande hacia el medio: con miles de ventas, probar todas con todas no termina más."""
    ventas = sorted(ventas, key=lambda v: v['bruto'])
    n, k = 0, len(ventas) - 1
    while n < k:
        falta = total - ventas[n]['bruto'] - ventas[k]['bruto']
        if abs(falta) <= REDONDEO:
            return ventas[n], ventas[k]
        n, k = (n + 1, k) if falta > 0 else (n, k - 1)
    return None


def emparejar(facturas, ventas):
    """Cada factura con una venta del mismo importe y de esos días. Devuelve (facturas que sobran, ventas que sobran).
    No hay otro dato en común: Mercado Libre no dice el documento del comprador. Con varias iguales se sabe cuántas sobran, no cuáles."""
    libres, faltan = sorted(ventas, key=lambda v: v['dia']), list(facturas)
    for antes, margen in ((CERCA, CENTAVO), (ANTES, CENTAVO), (CERCA, REDONDEO), (ANTES, REDONDEO), (ANTES, None)):
        siguen = []
        for x in faltan:
            tope = margen or max(Decimal(20), x['total'] / 2000)  # A veces se factura redondeado.
            suya = next((n for n, v in enumerate(libres) if x['fecha'] - antes <= v['dia'] <= x['fecha'] + DESPUES and any(abs(i - x['total']) <= tope for i in v['importes'])), None)
            siguen.append(x) if suya is None else libres.pop(suya)
        faltan = siguen
    siguen = []
    for x in faltan:  # Una factura por dos ventas del mismo día.
        por_dia = defaultdict(list)
        for v in libres:
            if x['fecha'] - ANTES <= v['dia'] <= x['fecha'] + DESPUES and 0 < v['bruto'] < x['total']:
                por_dia[v['dia']].append(v)
        par = next((p for suyas in por_dia.values() if (p := dos_que_sumen(suyas, x['total']))), None)
        if par:
            libres = [v for v in libres if v is not par[0] and v is not par[1]]
        else:
            siguen.append(x)
    return siguen, libres


def juntar_iguales(sobran, facturas, anuladas):
    """Un renglón por importe. Dice de quién es solo si no puede ser de otro."""
    grupos, todas = defaultdict(list), defaultdict(list)
    for x in sobran:
        grupos[x['total']].append(x)
    for x in facturas:
        todas[x['total']].append(x)
    lista = []
    for total, suyas in grupos.items():
        iguales = todas[total]
        docs = {x['doc'] for x in iguales}  # Sin documento puede ser cualquiera.
        seguro = len(suyas) == len(iguales) or len(docs) == 1 and '' not in docs
        lista.append(dict(total=total, cantidad=len(suyas), iguales=len(iguales), dia=max(x['fecha'] for x in suyas), facturas=iguales if seguro else [], anuladas=min(len(suyas), sum(any(abs(i - total) <= REDONDEO for i in v['importes']) for v in anuladas))))
    return sorted(lista, key=lambda x: -x['total'] * x['cantidad'])


def salteados(ventas, mes):
    por_punto, lista = defaultdict(list), []
    for x in ventas:
        por_punto[x['tipo'], x['punto']].append(x)
    for (tipo, punto), suyas in sorted(por_punto.items()):
        suyas.sort(key=lambda x: x['numero'])
        lista += [dict(clase=clase(tipo), punto=punto, desde=a['hasta'] + 1, hasta=b['numero'] - 1) for a, b in zip(suyas, suyas[1:]) if b['numero'] > a['hasta'] + 1 and mes <= b['fecha'] < siguiente(mes)]
    return lista


def controlar_ventas(cliente, libros, mes):
    """Qué no cierra entre lo facturado y lo vendido ese mes. Sin ventas cargadas acá, solo se miran los números salteados."""
    r, hasta_mes = dict(sin_venta=[], sin_factura=[], salteados=salteados(libros.ventas, mes)), siguiente(mes)
    if not libros.del_mes(VENTAS, mes):
        return r
    primera, ultima = libros.ventas[0]['fecha'], libros.ventas[-1]['fecha']
    # Se miran también los meses de al lado: si no, las del primer y el último día parecen no tener con quién.
    desde, hasta = max(primera, mes - AL_LADO), min(ultima, hasta_mes + ANTES)
    vendidas = [dict(venta=v, dia=dia, bruto=v.bruto, importes=importes(v), anulada=normalizar(v.estado) in ANULADAS, sin_pago=motivo_estado(v.estado, v.canal) == 'sin_pago') for v in m.Venta.objects.filter(
        cliente=cliente, moneda='ARS', fecha__date__gte=desde - ANTES, fecha__date__lte=hasta + DESPUES).order_by('fecha', 'pk') if (dia := timezone.localdate(v.fecha))]
    if not any(mes <= v['dia'] < hasta_mes for v in vendidas):
        return r
    en_rango = [x for x in libros.ventas if desde <= x['fecha'] <= hasta]
    facturas = sin_las_anuladas([x for x in en_rango if signo(x['tipo']) == 1], [x for x in libros.ventas if signo(x['tipo']) == -1])
    sobran, libres = emparejar(facturas, [v for v in vendidas if not v['anulada']])
    del_mes = lambda dia: mes <= dia < hasta_mes
    r['sin_venta'] = juntar_iguales([x for x in sobran if del_mes(x['fecha'])], [x for x in facturas if del_mes(x['fecha'])], [v for v in vendidas if v['anulada'] and v['bruto'] and mes - ANTES <= v['dia'] < hasta_mes + ANTES])
    r['sin_factura'] = [v for v in libres if v['bruto'] and not v['sin_pago'] and max(mes, primera) <= v['dia'] < hasta_mes and v['dia'] <= ultima - ESPERA]
    return r


def controlar_compras(cliente, libros, mes):
    """Las facturas recibidas, con el pago que les corresponde, y los pagos a alguien que no mandó ninguna."""
    suyas = libros.del_mes(COMPRAS, mes)
    if not suyas:
        return [], []
    hasta_mes, propio = siguiente(mes), libros.cuits | {cuit_propio(cliente)}
    salidas = []
    # Desde antes: un pago que ya cubrió la factura de otro mes no cubre también la de este.
    desde = mes - PAGO_DESPUES
    for f in reunir(cliente, desde - PAGO_ANTES, min(timezone.localdate() + timedelta(days=1), hasta_mes + PAGO_DESPUES)):
        cuit = next((n for n in re.findall(r'(?<!\d)\d{11}(?!\d)', f['detalle']) if cuit_valido(n) and n not in propio), None) if f['importe'] < 0 and f['moneda'] == 'ARS' and f['contra'] != PASES else None
        if cuit:
            salidas.append(dict(f, cuit=cuit, usada=False))
    filas = []
    for x in (x for x in libros.compras if desde <= x['fecha'] < hasta_mes):
        pago = next((p for p in salidas if not p['usada'] and p['cuit'] == x['doc'] and abs(-p['importe'] - x['total']) <= REDONDEO and x['fecha'] - PAGO_ANTES <= p['dia'] <= x['fecha'] + PAGO_DESPUES), None) if signo(x['tipo']) == 1 else None
        if pago:
            pago['usada'] = True
        if x['fecha'] >= mes:
            filas.append(dict(x, pagada=pago and pago['dia']))
    facturadas, ultima = defaultdict(list), suyas[-1]['fecha']
    for x in libros.compras:
        if signo(x['tipo']) == 1:
            facturadas[x['doc']].append(x['fecha'])
    # Lo primero que se cargó no dice qué había antes: un pago de esos días puede ser de una factura que acá no está.
    desde_cuando = max(mes, libros.compras[0]['fecha'] + PAGO_DESPUES / 3)
    tiene = lambda p: any(p['dia'] - PAGO_DESPUES <= f <= p['dia'] + PAGO_ANTES for f in facturadas[p['cuit']])
    por_cuit = defaultdict(list)
    for p in salidas:
        if desde_cuando <= p['dia'] <= ultima and not tiene(p) and 'SUELDO' not in normalizar(p['contra']):
            por_cuit[p['cuit']].append(p)
    sin_factura = [dict(quien=max((p['detalle'] for p in ps), key=len), dia=ps[-1]['dia'], total=-sum(p['importe'] for p in ps), cantidad=len(ps)) for ps in por_cuit.values()]
    return sorted(filas, key=lambda x: -abs(x['total'])), sorted(sin_factura, key=lambda x: -x['total'])


# --- Guardar ---------------------------------------------------------------------------------

def leer(archivo):
    from .recepcion import Rechazado, controlar_excel
    if archivo.size > MEGAS * 1024 * 1024:
        raise ValidationError(f'Pesa más de {MEGAS} MB.')
    contenido = archivo.read()
    if contenido.startswith(b'%PDF-'):
        extension = '.pdf'
    elif contenido.startswith(b'PK\x03\x04'):
        extension = '.xlsx'
        if b'[Content_Types].xml' not in contenido:
            raise ValidationError('Es un archivo comprimido. Abrilo y subí lo que trae adentro.')
        try:
            controlar_excel(contenido)
        except Rechazado:
            raise ValidationError('El Excel es demasiado grande. Bajá un período más corto.') from None
    elif archivo.name.lower().endswith(('.csv', '.txt')) and b'\x00' not in contenido:
        extension = '.csv'
    else:
        raise ValidationError('Tiene que ser el CSV o el Excel que da ARCA, o el PDF de la declaración.')
    try:
        leido = leer_aparte('libro_arca.py', contenido, extension, {}, SEGUNDOS)
    except NoSeLeyo:
        raise ValidationError('No se pudo leer. Bajalo de nuevo de ARCA y probá otra vez.') from None
    if leido.get('error'):
        raise ValidationError(leido['error'])
    return contenido, leido


def periodo(leido, hoy):
    """De qué día a qué día es. Con fechas que no pueden ser, no entra."""
    if leido['lado'] == DECLARACION:
        desde = date.fromisoformat(leido['mes'])
        hasta = siguiente(desde) - timedelta(days=1)
    else:
        dias = [x['fecha'] for x in leido['datos']]
        desde, hasta = date.fromisoformat(min(dias)), date.fromisoformat(max(dias))
    if hasta > hoy and leido['lado'] != DECLARACION or desde.year < 2015:
        raise ValidationError('Trae fechas que no pueden ser.')
    return desde, hasta


class CargadorArca(Gestion):
    def subir(self, archivo):
        """Lo lee y lo guarda. Devuelve (el archivo, si es nuevo)."""
        contenido, leido = leer(archivo)
        huella = hashlib.sha256(contenido).hexdigest()
        desde, hasta = periodo(leido, self.hoy)
        with transaction.atomic():
            self._trabar()
            if repetido := vigentes(self.cliente).filter(sha256=huella).first():
                return repetido, False
            self._que_sea_suyo(leido)
            nuevo = m.LibroArca(cliente=self.cliente, creado_por=self.acceso.usuario, lado=leido['lado'], nombre=limpiar_nombre(archivo.name, 'arca'), sha256=huella, contenido=contenido,
                                cuit=leido['cuit'], desde=desde, hasta=hasta, datos=leido['datos'])
            return self.acceso.guardar(nuevo), True

    def _que_sea_suyo(self, leido):
        """Que no entre el archivo de otra empresa. El CSV de ventas no dice de quién es: ahí se mira si pisa números que ya están con otro importe."""
        cuits = set(vigentes(self.cliente).exclude(cuit='').values_list('cuit', flat=True)) | set(m.Emisor.objects.filter(cliente=self.cliente).values_list('cuit', flat=True))
        propios = {re.sub(r'\D', '', c) for c in cuits} or {cuit_propio(self.cliente)} - {''}
        if leido['cuit'] and propios and leido['cuit'] not in propios:
            raise ValidationError(f"Es de otra empresa: CUIT {con_guiones(leido['cuit'])}.")
        if leido['lado'] == VENTAS and not leido['cuit']:
            estan = {clave(VENTAS, x): x for a in vigentes(self.cliente).filter(lado=VENTAS).defer('contenido') for x in a.datos}
            if any((y := estan.get(clave(VENTAS, x))) and (y['doc'], y['total']) != (x['doc'], x['total']) for x in leido['datos']):
                raise ValidationError('Trae números de factura que ya están cargados con otro importe. ¿Es de otra empresa?')
            if self._corta_la_numeracion(estan.values(), leido['datos']) or self._sin_ninguna_venta(leido['datos']):
                raise ValidationError('Las facturas no siguen a las que ya hay ni coinciden con las ventas. ¿Es de otra empresa?')

    @staticmethod
    def _corta_la_numeracion(estan, nuevas):
        """Un número más alto no puede ser de mucho antes que uno más bajo."""
        por_punto = defaultdict(list)
        for es_nueva, xs in ((False, estan), (True, nuevas)):
            for x in xs:
                por_punto[x['tipo'], x['punto']].append((x['numero'], date.fromisoformat(x['fecha']), es_nueva))
        return any(a[2] != b[2] and a[1] > b[1] + ANTES for suyas in map(sorted, por_punto.values()) for a, b in zip(suyas, suyas[1:]))

    def _sin_ninguna_venta(self, nuevas):
        """Con muchas facturas y muchas ventas de los mismos días, alguna tiene que coincidir."""
        facturas = [x for x in map(como_dato, nuevas) if signo(x['tipo']) == 1]
        if len(facturas) < MUCHAS:
            return False
        desde, hasta = min(x['fecha'] for x in facturas), max(x['fecha'] for x in facturas)
        ventas = list(m.Venta.objects.filter(cliente=self.cliente, moneda='ARS', fecha__date__gte=desde, fecha__date__lte=hasta).only('bruto', 'envio_cobrado', 'descuentos'))
        cobradas = {i.quantize(REDONDEO) for v in ventas for i in importes(v)}
        return len(ventas) >= MUCHAS and not any(x['total'].quantize(REDONDEO) in cobradas for x in facturas)

    @transaction.atomic
    def quitar(self, pk):
        self._trabar()
        libro = vigentes(self.cliente).filter(pk=pk).first() if str(pk).isdecimal() else None
        if libro:
            libro.borrado_en = timezone.now()
            self.acceso.guardar(libro)
        return libro

    @transaction.atomic
    def anotar(self, mes, puestos):
        """Lo de aduana y lo retenido de ese mes. Vacío es cero."""
        self._trabar()
        valores = {k: leer_importe(v) if (v := (puestos.get(k) or '').strip()) and not re.fullmatch(r'0+([.,]0+)?', v) else CERO for k in ('importacion', 'a_cuenta')}
        fila = m.IvaMes.objects.filter(cliente=self.cliente, mes=mes).first()
        if fila is None:
            return self._guardar(m.IvaMes, mes=mes, **valores) if any(valores.values()) else None
        if any(getattr(fila, k) != v for k, v in valores.items()):
            for k, v in valores.items():
                setattr(fila, k, v)
            return self.acceso.guardar(fila)
