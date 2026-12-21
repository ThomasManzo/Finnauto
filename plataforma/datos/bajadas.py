"""Coordina las bajadas; la espera de archivos e internet queda fuera de transacciones."""
import json
import os
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.db import connection, transaction
from django.utils import timezone

from . import models as m
from .adaptadores.csv_ecommerce import importar_archivo, importar_filas
from .conectores import ARCHIVOS, DESDE
from .integridad import ArchivoMemoria, pendientes, serializar, original
from .verificacion import CSV_MODELOS, bytes_original

SEGUNDOS_LIMITE = 5 * 60
MINUTOS_REINTENTO = (5, 15, 45)
MINUTOS_REINTENTO_SOSTENIDO = 120
HORA_DIARIA = time(7, 30)


class Fallo(ValueError):
    pass


@contextmanager
def candado(cliente, fuente):
    # Es de sesión: Postgres lo libera incluso si se mata el proceso.
    clave = 'bajada:%s:%s' % (cliente.pk, fuente)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_lock(hashtextextended(%s, 0))', [clave])
        tomado = cursor.fetchone()[0]
    try:
        yield tomado
    finally:
        if tomado:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(hashtextextended(%s, 0))', [clave])


def vigentes(cliente, nombre):
    modelo = CSV_MODELOS[nombre]
    consulta = modelo.objects.filter(cliente=cliente, **{'origen' if modelo is m.Cotizacion else 'fuente': nombre})
    return consulta if modelo is m.Cotizacion else consulta.select_related('cuenta')


def firma(dato):
    # La comparación cuenta repeticiones; la posición no cambia el movimiento.
    omitir = {'id', 'cliente', 'cuenta', 'clave', 'corrida', 'corrida_alta', 'corrida_cambio',
              'corrida_baja', 'baja_en', 'base_identidad', 'orden_origen'}
    valores = {f.name: getattr(dato, f.attname) for f in dato._meta.concrete_fields if f.name not in omitir}
    if hasattr(dato, 'cuenta'):
        valores['cuenta'] = [dato.cuenta.identificador, dato.cuenta.moneda]
    return json.dumps(serializar(valores), sort_keys=True)


def filas_csv(cliente, nombre, contenido):
    filas = []
    token = pendientes.set(filas)
    try:
        # El número provisorio permite comparar claves sin guardar una cuenta en la base.
        cuenta = m.Cuenta(pk=0, cliente=cliente, identificador='galicia-principal', moneda='ARS')
        totales, mensaje = importar_filas(cliente, ArchivoMemoria(nombre, contenido),
                                         m.Corrida(cliente=cliente), cuenta=cuenta)
        if mensaje or totales['rechazadas']:
            raise Fallo('El archivo contiene filas inválidas.')
        return [modelo(**clave, **valores) for modelo, clave, valores, _, _ in filas]
    finally:
        pendientes.reset(token)


def historia(cliente, fuente):
    resultado = {}
    for nombre in ARCHIVOS[fuente]:
        ultima = m.Corrida.objects.filter(cliente=cliente, fuente=nombre, es_control=False,
                    estado='ok', original__isnull=False).order_by('-fin', '-pk').first()
        actuales = Counter(firma(d) for d in vigentes(cliente, nombre))
        contenido = bytes_original(ultima.original) if ultima else None
        respaldo = Counter(firma(d) for d in filas_csv(cliente, nombre, contenido)) if contenido is not None else Counter()
        if actuales - respaldo:
            raise Fallo('Primero hay que importar un CSV completo que respalde la historia actual.')
        if contenido is not None:
            resultado[nombre] = contenido
    return resultado


def preparar(cliente, fuente, anteriores, ahora, *, limite=None):
    with TemporaryDirectory(prefix='finauto-bajada-') as carpeta:
        trabajo = Path(carpeta)
        trabajo.chmod(0o700)
        for nombre, contenido in anteriores.items():
            (trabajo / nombre).write_bytes(contenido)
        hoy = timezone.localdate(ahora)
        hasta = hoy if fuente == 'galicia' else hoy - timedelta(days=1)
        pedido = dict(cliente=cliente.codigo, fuente=fuente, desde=DESDE, hasta=hasta.isoformat())
        (trabajo / 'pedido.json').write_text(json.dumps(pedido))
        programa = Path(__file__).parent / 'conectores' / 'preparar.py'
        # Sin credenciales de base en el hijo; su única salida son archivos privados.
        entorno = {k: v for k, v in os.environ.items() if not k.startswith(('FINAUTO_DB', 'PG', 'DJANGO'))}
        try:
            subprocess.run([sys.executable, str(programa), str(trabajo)], env=entorno,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=SEGUNDOS_LIMITE if limite is None else limite, check=True)
        except subprocess.TimeoutExpired:
            raise Fallo('La fuente superó el tiempo máximo; se volverá a intentar.') from None
        except subprocess.CalledProcessError:
            raise Fallo('No se pudo preparar la bajada.') from None
        resultado = json.loads((trabajo / 'resultado.json').read_text())
        if resultado.get('error'):
            raise Fallo(resultado['error'])
        if set(resultado['archivos']) != set(ARCHIVOS[fuente]) or resultado['resumen'].get('ok') is not True:
            raise Fallo('La fuente no devolvió una respuesta válida.')
        return {n: (trabajo / ('nuevo_' + n)).read_bytes() for n in ARCHIVOS[fuente]}, resultado['resumen']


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
    bajada.ultimo_intento = ahora
    bajada.motivo = motivo
    if ok:
        bajada.ultimo_exito = ahora
        bajada.fallos_seguidos = 0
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
            repetida = all(not (c.nuevas or c.actualizadas or c.bajas) for c in corridas)
            return not fallidas, motivo or ('Repetida, sin cambios.' if repetida else 'Bajada publicada.')
        except Exception as error:
            motivo = str(error) if isinstance(error, Fallo) else 'No se pudo completar la bajada; se conserva lo último bueno.'
            with transaction.atomic():
                registrar_resultado(bajada, ahora, False, motivo)
            return False, motivo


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
    fechas_base, fechas_archivo = {d.fecha for d in base}, {d.fecha for d in archivo}
    comunes = fechas_base & fechas_archivo
    detalle = []
    for fecha in sorted(comunes):
        a = Counter(firma(d) for d in base if d.fecha == fecha)
        b = Counter(firma(d) for d in archivo if d.fecha == fecha)
        faltan, sobran = sum((b-a).values()), sum((a-b).values())
        difieren = min(faltan, sobran)
        detalle.append(dict(fecha=fecha.isoformat(), coinciden=sum((a & b).values()),
                            faltan=faltan-difieren, sobran=sobran-difieren, difieren=difieren))
    return dict(fechas=detalle, solo_base=sorted(str(f) for f in fechas_base-fechas_archivo),
                solo_archivo=sorted(str(f) for f in fechas_archivo-fechas_base))
