"""Coordina las bajadas; la espera de archivos e internet queda fuera de transacciones."""
import json
import os
import subprocess
import sys
import time as reloj
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import datetime, time, timedelta, timezone as zona
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.db import connection, transaction
from django.db.models import Prefetch
from django.utils import timezone

from . import models as m
from .adaptadores.csv_ecommerce import importar_archivo, importar_filas
from . import memoria
from .auditoria import abrir_conexion, registrar
from .conectores import ARCHIVOS, DESDE, FRECUENTES, LIMITE_RAPIDA, LIMITES, PERMISOS
from .integridad import ArchivoMemoria, fecha, pendientes, serializar, original
from .verificacion import CSV_MODELOS, bytes_original

SEGUNDOS_LIMITE = 5 * 60
MINUTOS_REINTENTO = (5, 15, 45)
MINUTOS_REINTENTO_SOSTENIDO = 120
HORA_DIARIA = time(7, 30)
MINUTOS_FRECUENTES = 30
# Lo único que recibe del entorno el proceso que sale a internet.
ENTORNO = ('PATH', 'HOME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TZ', 'TMPDIR', 'SSL_CERT_FILE', 'SSL_CERT_DIR')


class Fallo(ValueError):
    pass


class Avance(Fallo):
    """Se terminó el tiempo pero lo bajado quedó guardado: la próxima sigue desde ahí."""


@contextmanager
def candado_de(clave, espera=0):
    # Es de sesión: Postgres lo libera incluso si se mata el proceso. Va en su propia conexión: si la de trabajo
    # se corta o se renueva, el candado sigue tomado.
    conexion = abrir_conexion()
    try:
        limite = reloj.monotonic() + espera
        while True:
            tomado = conexion.execute('SELECT pg_try_advisory_lock(hashtextextended(%s, 0))', [clave]).fetchone()[0]
            if tomado or reloj.monotonic() >= limite:
                break
            reloj.sleep(.5)
        yield tomado
    finally:
        conexion.close()  # Al cerrarla se suelta. No falla aunque la base ya la haya cortado.


def candado(cliente, fuente):
    return candado_de('bajada:%s:%s' % (cliente.pk, fuente))


def vigentes(cliente, nombre):
    modelo = CSV_MODELOS[nombre]
    consulta = modelo.objects.filter(cliente=cliente, **{'origen' if modelo is m.Cotizacion else 'fuente': nombre})
    if modelo is m.Venta:
        consulta = consulta.prefetch_related(Prefetch('items', m.VentaItem.todos.order_by('posicion')))
    return consulta.select_related('cuenta') if hasattr(modelo, 'cuenta') else consulta


def productos(venta):
    items = getattr(venta, 'productos', None)
    if items is None:
        items = [m.VentaItem.comparable({c: getattr(i, c) for c in m.VentaItem.CAMPOS}) for i in venta.items.all()]
    return items


def mismo(valor):
    # La base devuelve la hora en UTC y los importes con todos sus decimales; el archivo, como vinieron. Es el mismo dato.
    if isinstance(valor, datetime):
        return valor.astimezone(zona.utc)
    if isinstance(valor, Decimal):
        return format((valor + 0).normalize(), 'f')
    return valor


def firma(dato, con_estados=True):
    # La comparación cuenta repeticiones; la posición no cambia el movimiento.
    omitir = {'id', 'cliente', 'cuenta', 'clave', 'corrida', 'corrida_alta', 'corrida_cambio',
              'corrida_baja', 'baja_en', 'base_identidad', 'orden_origen'}
    valores = {f.name: getattr(dato, f.attname) for f in dato._meta.concrete_fields if f.name not in omitir}
    valores = {c: mismo(v) for c, v in valores.items()}
    if hasattr(dato, 'cuenta'):
        valores['cuenta'] = [dato.cuenta.identificador, dato.cuenta.moneda]
    if isinstance(dato, m.Venta):
        valores['productos'] = [{c: mismo(v) for c, v in p.items() if con_estados or c != 'estado'} for p in productos(dato)]
    return json.dumps(serializar(valores), sort_keys=True)


def filas_csv(cliente, nombre, contenido):
    filas = []
    token = pendientes.set(filas)
    try:
        # El número provisorio permite comparar claves sin guardar una cuenta en la base.
        identificador = 'mercadopago' if nombre.startswith('mp_') else 'galicia-principal'
        cuenta = m.Cuenta(pk=0, cliente=cliente, identificador=identificador, moneda='ARS')
        totales, mensaje = importar_filas(cliente, ArchivoMemoria(nombre, contenido),
                                         m.Corrida(cliente=cliente), cuenta=cuenta)
        if mensaje or totales['rechazadas']:
            raise Fallo('El archivo contiene filas inválidas.')
        datos = []
        for modelo, clave, valores, items, _ in filas:
            dato = modelo(**clave, **valores)
            if items is not None:
                dato.productos = items
            datos.append(dato)
        return datos
    finally:
        pendientes.reset(token)


def historia(cliente, fuente):
    resultado = {}
    for nombre in ARCHIVOS[fuente]:
        ultima = m.Corrida.objects.filter(cliente=cliente, fuente=nombre, es_control=False,
                    estado='ok', original__isnull=False).order_by('-fin', '-pk').first()
        # Las ventas guardadas antes de que cada producto tuviera su propio estado se comparan sin él: la bajada que sigue lo completa.
        viejas, otras = [], []
        for d in vigentes(cliente, nombre):
            (viejas if isinstance(d, m.Venta) and not any(p.get('estado') for p in productos(d)) else otras).append(d)
        contenido = bytes_original(ultima.original) if ultima else None
        del_archivo = filas_csv(cliente, nombre, contenido) if contenido is not None else []
        if Counter(firma(d) for d in otras) - Counter(firma(d) for d in del_archivo) or Counter(firma(d, False) for d in viejas) - Counter(firma(d, False) for d in del_archivo):
            raise Fallo('Primero hay que importar un CSV completo que respalde la historia actual.')
        if contenido is not None:
            resultado[nombre] = contenido
    return resultado


def pedido_ecommerce(cliente, fuente, ahora, trabajo):
    """Qué tiene que hacer el proceso aparte y cuánto tiempo tiene."""
    marca = memoria.leer_marca(cliente, fuente)
    local = timezone.localtime(ahora)
    # La pasada completa repasa lo de los últimos días. Va una vez por día, desde la hora diaria.
    dia = local.date() if local.time() >= HORA_DIARIA else local.date() - timedelta(days=1)
    # Si se amplió el período, la rápida no alcanza: solo mira desde ayer.
    rapida = fuente == 'mercadolibre' and marca.get('completa', '') >= dia.isoformat() and marca.get('desde', '9999') <= DESDE
    if fuente == 'mercadopago':
        ventas = m.Corrida.objects.filter(cliente=cliente, fuente='ml_ventas.csv', es_control=False, estado='ok',
                                          original__isnull=False).order_by('-fin', '-pk').first()
        if ventas:
            (trabajo / 'ventas.csv').write_bytes(bytes_original(ventas.original))
    return dict(marca=marca, rapida=rapida, ahora=local.isoformat()), LIMITE_RAPIDA if rapida else LIMITES[fuente], dia


def preparar(cliente, fuente, anteriores, ahora, *, limite=None):
    with TemporaryDirectory(prefix='finauto-bajada-') as carpeta:
        trabajo = Path(carpeta)
        trabajo.chmod(0o700)
        for nombre, contenido in anteriores.items():
            (trabajo / nombre).write_bytes(contenido)
        hoy = timezone.localdate(ahora)
        hasta = hoy if fuente == 'galicia' or fuente in FRECUENTES else hoy - timedelta(days=1)
        pedido = dict(cliente=cliente.codigo, fuente=fuente, desde=DESDE, hasta=hasta.isoformat())
        con_permiso, permisos, huellas, segundos, hechos = fuente in PERMISOS, {}, {}, SEGUNDOS_LIMITE, None
        if con_permiso:
            from .permisos import prestar
            permisos = prestar(cliente, fuente)
            (trabajo / 'memoria').mkdir()
            if not memoria.atar(cliente, fuente, {p: str(d.get('user_id') or d.get('store_id')) for p, d in permisos.items()}):
                raise Fallo('El permiso es de otra cuenta que la de los datos guardados. No se bajó nada: hay que volver a autorizar con la de siempre.')
            huellas = memoria.sacar(cliente, fuente, trabajo / 'memoria')
            extra, minutos, dia = pedido_ecommerce(cliente, fuente, ahora, trabajo)
            pedido.update(extra)
            if fuente == 'mercadolibre' and not pedido['rapida']:
                hechos = memoria.leer_hechos(cliente, fuente)
                pedido['hechos'] = sorted(hechos)
            segundos = minutos * 60
        (trabajo / 'pedido.json').write_text(json.dumps(pedido))
        programa = Path(__file__).parent / 'conectores' / 'preparar.py'
        permitidas = ENTORNO + (('FINAUTO_DRIVE',) if fuente == 'galicia' else ())
        entorno = {k: v for k, v in os.environ.items() if k in permitidas}
        problema, cortada = None, False
        try:
            subprocess.run([sys.executable, str(programa), str(trabajo)], env=entorno,
                           input=json.dumps(permisos).encode() if con_permiso else b'',
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=segundos if limite is None else limite, check=True)
        except subprocess.TimeoutExpired:
            cortada = True
            problema = Fallo('La fuente superó el tiempo máximo; se volverá a intentar.')
        except subprocess.CalledProcessError:
            problema = Fallo('No se pudo preparar la bajada.')
        if con_permiso:
            # También si se cortó: lo que ya bajó no se vuelve a pedir.
            nuevos = memoria.recoger(cliente, fuente, trabajo / 'memoria', huellas, hechos)
            if cortada and nuevos:
                problema = Avance(f'Se terminó el tiempo; quedaron listos {nuevos} archivos más y sigue desde ahí.')
        if problema:
            raise problema
        resultado = json.loads((trabajo / 'resultado.json').read_text())
        if resultado.get('error'):
            for permiso in resultado.get('rechazados', ()):
                from .permisos import vencer
                vencer(cliente, permiso, permisos[permiso]['access_token'])
            raise Fallo(resultado['error'])
        if set(resultado['archivos']) != set(ARCHIVOS[fuente]) or resultado['resumen'].get('ok') is not True:
            raise Fallo('La fuente no devolvió una respuesta válida.')
        resumen = resultado['resumen']
        if con_permiso:
            resumen['marca']['completa'] = pedido['marca'].get('completa') if pedido['rapida'] else dia.isoformat()
        return {n: (trabajo / ('nuevo_' + n)).read_bytes() for n in ARCHIVOS[fuente]}, resumen


def publicar(cliente, fuente, archivos, confirmar=()):
    intento = uuid4().hex
    with transaction.atomic():
        m.Cliente.objects.select_for_update().get(pk=cliente.pk)
        corridas = []
        with transaction.atomic():
            for nombre in ARCHIVOS[fuente]:
                c = importar_archivo(cliente, ArchivoMemoria(nombre, archivos[nombre]), confirmar=nombre in confirmar)
                c.parametros.update(intento_bajada=intento, fuente_bajada=fuente,
                                    origino_rechazo=c.estado != 'ok')
                c.save(update_fields=['parametros'])
                corridas.append(c)
            if any(c.estado != 'ok' for c in corridas):
                transaction.set_rollback(True)
        if any(c.estado != 'ok' for c in corridas):
            # El rollback se llevó los originales y corridas: los guardamos de nuevo como fallidos.
            for c in corridas:
                c.pk = None
                c.original = original(cliente, c.fuente, archivos[c.fuente])
                c.estado = 'fallo'
                c.nuevas = c.actualizadas = c.repetidas = c.bajas = c.posteriores = 0
                c.mensaje = c.mensaje or 'No se publicó: falló otro archivo de la misma bajada.'
                c.save(force_insert=True)
        return corridas


def registrar_resultado(bajada, ahora, ok, motivo='', resumen=None):
    fin = timezone.now()
    # Al terminar bien, los dos quedan iguales. Si no, el último intento falló o se cortó por tiempo.
    venia_mal = bajada.ultimo_intento != bajada.ultimo_exito or not bajada.ultimo_exito
    bajada.ultimo_intento = ahora
    bajada.motivo = motivo
    if ok:
        if bajada.fuente == 'mercadolibre' and venia_mal:
            # Mercado Pago pudo haber corrido sin las ventas de ayer: se repite para vincularlas.
            m.Bajada.objects.filter(cliente=bajada.cliente, fuente='mercadopago').update(proximo_intento=None)
        bajada.ultimo_exito = ahora
        bajada.fallos_seguidos = 0
        if bajada.fuente in FRECUENTES:
            bajada.proximo_intento = ahora + timedelta(minutes=MINUTOS_FRECUENTES)
        else:
            bajada.proximo_intento = timezone.make_aware(datetime.combine(timezone.localdate(ahora) + timedelta(days=1), HORA_DIARIA))
    else:
        bajada.fallos_seguidos += 1
        n = bajada.fallos_seguidos
        minutos = MINUTOS_REINTENTO[n - 1] if n <= len(MINUTOS_REINTENTO) else MINUTOS_REINTENTO_SOSTENIDO
        bajada.proximo_intento = fin + timedelta(minutes=minutos)
    bajada.save()
    detalle = dict(resumen or {}, ok=ok, motivo=motivo, origen='plataforma')
    if not bajada.activa:
        detalle['pausada'] = True
    m.Corrida.objects.update_or_create(cliente=bajada.cliente, fuente=bajada.fuente, es_control=True,
        defaults=dict(inicio=ahora, fin=fin, estado='ok' if ok else 'fallo', mensaje=motivo,
                      leidas=detalle.get('filas', 0), detalle_control=detalle, original=None))


def correr(bajada, *, ahora=None, forzar=False):
    ahora = ahora or timezone.now()
    with candado(bajada.cliente, bajada.fuente) as tomado:
        if not tomado:
            return None, 'Ya hay otra corrida trabajando.'
        bajada.refresh_from_db()
        if not bajada.activa or (not forzar and bajada.proximo_intento and bajada.proximo_intento > ahora):
            return None, 'Todavía no toca.'
        try:
            anteriores = historia(bajada.cliente, bajada.fuente)
            archivos, resumen = preparar(bajada.cliente, bajada.fuente, anteriores, ahora)
            marca = resumen.pop('marca', None)
            if resumen.get('ok') is not True:
                raise Fallo('La fuente informó un fallo; se conserva lo último bueno.')
            with transaction.atomic():
                m.Cliente.objects.select_for_update().get(pk=bajada.cliente_id)
                # Una importación manual pudo llegar durante la espera; no pisamos esa publicación.
                if historia(bajada.cliente, bajada.fuente) != anteriores:
                    raise Fallo('La historia cambió durante la bajada; se volverá a intentar.')
                corridas = publicar(bajada.cliente, bajada.fuente, archivos)
                fallidas = [c for c in corridas if c.estado != 'ok']
                motivo = '; '.join(c.mensaje for c in fallidas if c.parametros.get('origino_rechazo'))
                registrar_resultado(bajada, ahora, not fallidas, motivo, resumen)
                if marca and not fallidas:
                    # Junto con la publicación: si no se publicó, la próxima vuelve a mirar el mismo tramo.
                    memoria.guardar_marca(bajada.cliente, bajada.fuente, marca)
            repetida = all(not (c.nuevas or c.actualizadas or c.bajas) for c in corridas)
            return not fallidas, motivo or ('Repetida, sin cambios.' if repetida else 'Bajada publicada.')
        except Avance as avance:
            bajada.ultimo_intento, bajada.proximo_intento, bajada.motivo = ahora, None, str(avance)
            bajada.save()
            return None, bajada.motivo
        except Exception as error:
            # Si falló después de anotar un éxito, la base lo deshizo pero este objeto todavía lo tiene.
            bajada.refresh_from_db()
            motivo = str(error) if isinstance(error, Fallo) else 'No se pudo completar la bajada; se conserva lo último bueno.'
            with transaction.atomic():
                registrar_resultado(bajada, ahora, False, motivo)
            return False, motivo


def trabajando(cliente):
    """Las fuentes que se están bajando ahora. Solo mira: tomar el candado para averiguarlo podría frenar a la que está por empezar."""
    with connection.cursor() as cursor:
        cursor.execute("""SELECT f FROM unnest(%s::text[]) f WHERE EXISTS (SELECT 1 FROM pg_locks
            WHERE locktype = 'advisory' AND granted AND objsubid = 1 AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
              AND (classid::bigint << 32 | objid::bigint) = hashtextextended('bajada:' || %s || ':' || f, 0))""", [list(ARCHIVOS), str(cliente.pk)])
        return {f for f, in cursor.fetchall()}


OCUPADA = 'Hay una corrida trabajando; intentá de nuevo cuando termine.'


@contextmanager
def turno(cliente):
    """Un cambio por vez en las conexiones de un cliente, desde la pantalla o la consola: qué se prende depende de lo que ya está prendido."""
    with candado_de(f'conexiones:{cliente.pk}', 10) as tomado:
        if not tomado:
            raise Fallo(OCUPADA)
        yield


def cambiar(cliente, fuentes, accion, usuario=None, request=None):
    """Activar, pausar o reintentar: todas o ninguna. Con los candados: al terminar, una corrida guarda su bajada entera y pisaría el cambio."""
    with ExitStack() as tomados:
        for fuente in sorted(fuentes):
            if not tomados.enter_context(candado(cliente, fuente)):
                raise Fallo(OCUPADA)
        with transaction.atomic():
            m.Cliente.objects.select_for_update().get(pk=cliente.pk)
            for fuente in sorted(fuentes):
                b, _ = m.Bajada.objects.get_or_create(cliente=cliente, fuente=fuente)
                # Prender lo que ya anda no borra cómo le fue la última vez.
                if accion == 'pausar' or accion == 'activar' and not b.activa:
                    b.activa = accion == 'activar'
                    ahora = timezone.now()
                    m.Corrida.objects.update_or_create(cliente=cliente, fuente=fuente, es_control=True,
                        defaults=dict(inicio=ahora, fin=ahora, estado='ok', original=None, mensaje='',
                                      detalle_control={'origen': 'plataforma', 'esperando' if b.activa else 'pausada': True}))
                b.proximo_intento = None
                b.save()
                registrar('bajada_' + accion, cliente_id=cliente.pk, modelo='bajada', detalle={'fuente': fuente}, usuario=usuario, request=request)


def confirmar_bajas(bajada, numero):
    elegida = m.Corrida.objects.filter(pk=numero, cliente=bajada.cliente, estado='fallo', es_control=False).first()
    if not elegida or elegida.parametros.get('fuente_bajada') != bajada.fuente:
        raise Fallo('La corrida no corresponde a un intento rechazado de esta fuente.')
    if not (elegida.parametros.get('origino_rechazo') and elegida.parametros.get('rechazo_por_bajas')):
        raise Fallo('Esta corrida no originó un rechazo por bajas.')
    intento = elegida.parametros.get('intento_bajada')
    grupo = list(m.Corrida.objects.filter(cliente=bajada.cliente, parametros__intento_bajada=intento).order_by('pk'))
    if {c.fuente for c in grupo} != set(ARCHIVOS[bajada.fuente]) or any(not c.original_id for c in grupo):
        raise Fallo('No están todos los originales de ese intento.')
    with transaction.atomic():
        m.Cliente.objects.select_for_update().get(pk=bajada.cliente_id)
        if m.Corrida.objects.filter(cliente=bajada.cliente, fuente__in=ARCHIVOS[bajada.fuente],
                estado='ok', es_control=False, pk__gt=min(c.pk for c in grupo)).exists():
            raise Fallo('Hubo una publicación posterior; esta confirmación ya no sirve.')
        # Autoriza sólo el archivo elegido; el compañero no recibe permiso para nuevas bajas.
        corridas = publicar(bajada.cliente, bajada.fuente,
                            {c.fuente: bytes_original(c.original) for c in grupo}, {elegida.fuente})
        ok = all(c.estado == 'ok' for c in corridas)
        registrar_resultado(bajada, timezone.now(), ok, '' if ok else 'La confirmación no pudo publicarse completa.')
        return ok


def comparar(cliente, nombre, contenido):
    base = list(vigentes(cliente, nombre))
    archivo = filas_csv(cliente, nombre, contenido)
    fechas_base, fechas_archivo = {fecha(d) for d in base}, {fecha(d) for d in archivo}
    comunes = fechas_base & fechas_archivo
    detalle = []
    for dia in sorted(comunes):
        a = Counter(firma(d) for d in base if fecha(d) == dia)
        b = Counter(firma(d) for d in archivo if fecha(d) == dia)
        faltan, sobran = sum((b-a).values()), sum((a-b).values())
        difieren = min(faltan, sobran)
        detalle.append(dict(fecha=dia.isoformat(), coinciden=sum((a & b).values()),
                            faltan=faltan-difieren, sobran=sobran-difieren, difieren=difieren))
    return dict(fechas=detalle, solo_base=sorted(str(f) for f in fechas_base-fechas_archivo),
                solo_archivo=sorted(str(f) for f in fechas_archivo-fechas_base))
