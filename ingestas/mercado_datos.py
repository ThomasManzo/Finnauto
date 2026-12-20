"""Bajada diaria. Cada fuente conserva su CSV anterior si no pudo completarse.
El dólar oficial, MEP y blue suma días cerrados a dolar_tipos.csv.
El saldo de Mercado Pago agrega días cerrados y conserva las lecturas anteriores.
Con --solo-pendientes se repite solamente lo que todavía no salió bien hoy.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
from contextlib import contextmanager
from ingestas.drive_local import revisar_drive_escritorio

try:
    import fcntl
except ImportError:
    # Windows no trae flock: allí seguimos con la bajada sin candado.
    fcntl = None
from ingestas import mp_saldo, dolar, galicia_datos as galicia
from ingestas import meli_oauth, meli_ventas as ml, mp_liquidaciones as mp, meli_publicidad as ads, tiendanube as tn


def escribir_csv(ruta, columnas, filas):
    texto = io.StringIO(newline='')
    escritor = csv.DictWriter(texto, fieldnames=columnas)
    escritor.writeheader()
    escritor.writerows(filas)
    ml.atomico(ruta, texto.getvalue().encode('utf-8'))


def leer_csv(ruta):
    if not ruta.exists():
        return []
    with ruta.open(encoding='utf-8', newline='') as archivo:
        return list(csv.DictReader(archivo))


@contextmanager
def candado(cliente, rapida):
    """Una sola bajada escribe los CSV y la caché de este cliente a la vez."""
    if fcntl is None:
        yield True
        return
    ruta = meli_oauth.BASE_REPO / 'clientes' / cliente / '.run/mercado_datos.lock'
    ruta.parent.mkdir(parents=True, exist_ok=True)
    # No borrar el archivo al salir: otro proceso puede estar esperando sobre él.
    with ruta.open('a') as archivo:
        limite = time.monotonic() + 20 * 60
        while True:
            try:
                fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if rapida or time.monotonic() >= limite:
                    yield False
                    return
                time.sleep(1)
        try:
            yield True
        finally:
            fcntl.flock(archivo, fcntl.LOCK_UN)


class Vigilante:
    """Corta una bajada trabada para que las siguientes puedan tomar el candado."""

    def __init__(self, minutos):
        self.minutos = minutos
        self.fuente = 'preparación de la bajada'
        # Mientras se lee el llavero otra parte tapa stderr: guardar el original para que el aviso llegue al log.
        self.salida_errores = sys.stderr
        self.temporizador = threading.Timer(minutos * 60, self.cortar)
        self.temporizador.daemon = True

    def cortar(self):
        # Esperar el permiso que se esté renovando y no dejar empezar otro entre
        # esa espera y el corte. El permiso viejo puede haber dejado de servir.
        tomado = meli_oauth.CERROJO_TOKEN.acquire(timeout=meli_oauth.ESPERA_TOKEN_AL_CORTAR)
        try:
            if not tomado:
                print('Se agotó la espera para terminar de guardar el permiso; se fuerza el corte.',
                      file=self.salida_errores, flush=True)
            print(f'Se cortó la bajada al llegar al tope de {self.minutos:g} minutos. '
                  f'Fuente o paso en curso: {self.fuente}. Lo que quedó pendiente se volverá a intentar.',
                  file=self.salida_errores, flush=True)
        finally:
            # Salir desde el hilo corta también una fuente que no responde, en Mac y Windows.
            # El sistema suelta el candado; los CSV completos y el estado ya guardado quedan.
            try:
                os._exit(1)
            finally:
                if tomado:
                    meli_oauth.CERROJO_TOKEN.release()

    def __enter__(self):
        self.temporizador.start()
        return self

    def __exit__(self, *exc):
        # Una corrida terminada no debe dejar un corte pendiente para más tarde.
        self.temporizador.cancel()
        self.temporizador.join()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Ventas y liquidaciones a CSV')
    parser.add_argument('--cliente', required=True)
    parser.add_argument('--salida', required=True, type=Path)
    parser.add_argument('--desde', type=dt.date.fromisoformat, default=dt.date(2025, 10, 1))
    parser.add_argument('--solo', choices=['mercadolibre', 'mercadopago', 'mercadopago_saldo', 'mercadolibre_publicidad', 'tiendanube', 'galicia', 'dolar', 'dolar_tipos'])
    parser.add_argument('--solo-pendientes', action='store_true')
    parser.add_argument('--rapida', action='store_true', help='Actualizar solo ventas recientes')
    parser.add_argument('--tope-minutos', type=float,
                        help='Tiempo máximo de bajada: 30 minutos, o 10 con --rapida (acepta decimales)')
    args = parser.parse_args(argv)
    if args.tope_minutos is None:
        args.tope_minutos = 10 if args.rapida else 30
    if not math.isfinite(args.tope_minutos) or not 0 < args.tope_minutos <= threading.TIMEOUT_MAX / 60:
        parser.error('--tope-minutos debe ser un número positivo dentro del máximo del temporizador')
    if args.rapida and args.solo and args.solo not in ('mercadolibre', 'tiendanube'):
        parser.error('--rapida solo permite mercadolibre o tiendanube')
    try:
        # Validar antes de usar el nombre del cliente para armar la ruta del candado.
        meli_oauth._validar(args.cliente, 'mercadolibre')
        with candado(args.cliente, args.rapida) as tomado:
            if not tomado:
                if args.rapida:
                    print('Hay otra bajada en curso; esta se saltea.')
                    return 0
                print('Hay otra bajada en curso; se agotó la espera de 20 minutos.', file=sys.stderr)
                return 1
            # La espera del candado tiene su propio límite; este tope empieza al tomarlo.
            with Vigilante(args.tope_minutos) as vigilante:
                return correr(args, vigilante)
    except (OSError, meli_oauth.ErrorAutorizacion):
        print('No se pudo preparar la corrida: revisar el cliente y el candado.', file=sys.stderr)
        return 1


def correr(args, vigilante):
    ahora = dt.datetime.now(ml.HORA_BA)
    try:
        sesion = ml.Sesion(args.cliente)
        control_ruta = args.salida / 'control.json'
        control = json.loads(control_ruta.read_text(encoding='utf-8')) if control_ruta.exists() else {}
        control.setdefault('fuentes', {})
        estado_ruta = meli_oauth.BASE_REPO / 'clientes' / args.cliente / '.run/mercado_datos_estado.json'
        # La rápida no lee ni marca pendientes: la pasada diaria sigue siendo completa.
        estado = {} if args.rapida else (json.loads(estado_ruta.read_text(encoding='utf-8')) if estado_ruta.exists() else {})
        if not isinstance(estado, dict):
            raise ValueError('estado inválido')
    except Exception:
        print('No se pudo preparar la corrida: revisar el cliente, control.json y el estado de las bajadas.', file=sys.stderr)
        return 1
    intentadas = 0

    def guardar_control_parcial():
        # Lo terminado debe verse aunque la fuente siguiente se cuelgue.
        # Si este guardado falla, seguimos: el del final vuelve a intentar y avisa el error.
        if intentadas:
            control['corrida'] = ml.fecha(ahora.isoformat())
        try:
            ml.guardar_json(control_ruta, control)
        except OSError:
            print('No se pudo guardar control.json después de la fuente; se volverá a intentar al final.',
                  file=sys.stderr)

    # Un problema del sincronizador se avisa, pero nunca frena las ventas.
    vigilante.fuente = 'revisión de Google Drive para escritorio'
    try:
        aviso = revisar_drive_escritorio(args.salida)
    except Exception:
        aviso = 'No se pudo revisar Google Drive para escritorio.'
    control_cambio = control.get('aviso_drive', '') != aviso
    if aviso:
        print(aviso)
        control['aviso_drive'] = aviso
    else:
        control_cambio |= 'aviso_drive' in control
        control.pop('aviso_drive', None)
    ventas = None
    fallo = False
    for fuente in ('mercadolibre', 'mercadopago', 'mercadopago_saldo', 'mercadolibre_publicidad', 'tiendanube', 'galicia', 'dolar', 'dolar_tipos'):
        if args.rapida and fuente not in ('mercadolibre', 'tiendanube'): continue
        if args.solo and fuente != args.solo: continue
        # Las ventas muestran hoy; las demás fuentes siguen con días cerrados.
        hasta = ahora.date() if fuente in ('mercadolibre', 'tiendanube') else ahora.date() - dt.timedelta(days=1)
        if not args.rapida and args.solo_pendientes and estado.get(fuente) == ahora.date().isoformat():
            # Mercado Pago vincula sus pagos con ml_ventas.csv. Si Mercado Libre se acaba de bajar bien
            # en esta corrida, se rehace Mercado Pago para que las ventas nuevas no queden sin vincular.
            if not (fuente == 'mercadopago' and ventas is not None):
                continue
        vigilante.fuente = fuente
        carpeta = meli_oauth.BASE_REPO / 'clientes' / args.cliente / '.run' / fuente
        # El avance queda en liquidaciones, junto a los reportes, separado por fuente.
        marca = meli_oauth.BASE_REPO / 'clientes' / args.cliente / '.run/mercadopago/liquidaciones' / ('ultima-' + fuente + '.json')
        ruta = args.salida / {'mercadolibre': 'ml_ventas.csv', 'mercadopago': 'mp_movimientos.csv', 'mercadopago_saldo': 'mp_saldo.csv', 'mercadolibre_publicidad': 'ml_publicidad.csv', 'tiendanube': 'tn_ordenes.csv', 'galicia': 'galicia_movimientos.csv', 'dolar': 'dolar.csv', 'dolar_tipos': 'dolar_tipos.csv'}[fuente]
        resumen = dict(ok=False, filas=0, desde='', hasta='', motivo='')
        if fuente == 'mercadolibre': resumen['descuadradas'] = 0
        if fuente == 'tiendanube': resumen['raras'] = 0
        if fuente == 'galicia': resumen['ultima_descarga'] = ''
        try:
            if fuente == 'tiendanube' and (not tn.tiene_aplicacion(args.cliente)
                    or not tn.estado(args.cliente)['hay_token']):
                if fuente in control['fuentes']:
                    control_cambio = True
                    control['fuentes'].pop(fuente)
                    guardar_control_parcial()
                continue
            if fuente == 'galicia':
                cfg = galicia.configuracion(meli_oauth.BASE_REPO, args.cliente)
                if cfg is None:
                    if fuente in control['fuentes']:
                        control_cambio = True
                        control['fuentes'].pop(fuente)
                        guardar_control_parcial()
                    continue
                filas, saldos, resumen = galicia.leer(cfg, args.salida, ahora.date())
                escribir_csv(ruta, galicia.COLUMNAS_MOVIMIENTOS, filas)
                escribir_csv(args.salida / 'galicia_saldo.csv', galicia.COLUMNAS_SALDO, saldos)
            else:
                if args.desde > hasta: raise ml.ErrorDatos('la fecha desde debe ser anterior a hoy')
                if fuente == 'mercadolibre':
                    anterior = json.loads(marca.read_text()) if marca.exists() else {}
                    # Si se amplía el período, volver a buscar lo que antes no se había pedido.
                    ultima = anterior.get('corrida') if anterior.get('desde', '9999') <= args.desde.isoformat() else None
                    filas, resumen['descuadradas'] = ml.bajar(sesion, carpeta / 'cache', args.desde, hasta, ultima, **({'rapida': True} if args.rapida else {}))
                    columnas, campo_fecha = ml.COLUMNAS, 'fecha_venta'
                elif fuente == 'mercadopago_saldo':
                    filas, motivo = mp_saldo.bajar(sesion, carpeta / 'reportes', ruta, args.desde, hasta)
                    if motivo: raise ml.ErrorDatos(motivo)
                    columnas, campo_fecha = mp_saldo.COLUMNAS, 'fecha'
                    # Tarea 100: todos los movimientos de MP (con retiros) para el cierre de mes.
                    mp_saldo.armar_liberaciones(carpeta / 'reportes', args.salida / 'mp_liberaciones.csv')
                elif fuente == 'dolar':
                    filas = dolar.bajar(args.salida, args.desde, hasta)
                    columnas, campo_fecha = dolar.COLUMNAS, 'fecha'
                elif fuente == 'dolar_tipos':
                    filas = dolar.bajar_tipos(args.salida, args.desde, hasta)
                    columnas, campo_fecha = dolar.COLUMNAS_TIPOS, 'fecha'
                elif fuente == 'tiendanube':
                    sesion_tn = tn.Sesion(args.cliente)
                    marca = carpeta / 'cache' / 'ultima.json'
                    anterior = json.loads(marca.read_text(encoding='utf-8')) if marca.exists() else {}
                    ultima = anterior.get('corrida') if (anterior.get('desde', '9999') <= args.desde.isoformat()
                        and anterior.get('store_id') == sesion_tn.permiso['store_id']) else None
                    filas, resumen['raras'] = tn.bajar(sesion_tn, carpeta / 'cache', args.desde, hasta, ultima)
                    columnas, campo_fecha = tn.COLUMNAS, 'fecha'
                elif fuente == 'mercadolibre_publicidad':
                    carpeta = meli_oauth.BASE_REPO / 'clientes' / args.cliente / '.run/mercadolibre/publicidad'
                    filas = ads.bajar(sesion, carpeta, args.desde, hasta)
                    columnas, campo_fecha = ads.COLUMNAS, 'fecha'
                else:
                    if ventas is None: ventas = leer_csv(args.salida / 'ml_ventas.csv')
                    filas, motivo = mp.bajar(sesion, carpeta / 'liquidaciones', args.desde, hasta, ventas)
                    if motivo: raise ml.ErrorDatos(motivo)
                    columnas, campo_fecha = mp.COLUMNAS, 'fecha_liquidacion'
                escribir_csv(ruta, columnas, filas)
                if fuente == 'mercadolibre': ventas = filas
                fechas = [f[campo_fecha][:10] for f in filas if f[campo_fecha]]
                resumen.update(ok=True, filas=len(filas), desde=min(fechas, default=''), hasta=max(fechas, default=''))
                try:
                    avance = dict(corrida=ahora.isoformat(), desde=args.desde.isoformat())
                    if fuente == 'tiendanube': avance['store_id'] = sesion_tn.permiso['store_id']
                    ml.guardar_json(marca, avance)
                except OSError:
                    # El CSV ya está completo. Sin marca se repite la búsqueda en la
                    # próxima corrida; eso cuesta tiempo pero no pierde movimientos.
                    print(f'{fuente}: no se pudo guardar el avance; se volverá a buscar en la próxima corrida.')
        except meli_oauth.ErrorAutorizacion as exc:
            resumen['motivo'] = 'hay que volver a autorizar o revisar el permiso: ' + exc.motivo
        except ml.ErrorDatos as exc:
            resumen['motivo'] = str(exc)
        except Exception:
            resumen['motivo'] = 'no se pudo completar la fuente; revisar los archivos, el formato y la conexión'
        intentadas += 1
        if resumen['ok'] and not resumen['motivo']:
            # El tablero puede mostrar la hora de cada fuente por separado.
            resumen['actualizado'] = dt.datetime.now(ml.HORA_BA).strftime('%Y-%m-%d %H:%M')
        if resumen['ok'] and not resumen['motivo'] and not args.rapida:
            # Recién con los CSV escritos damos el día por terminado para esta fuente.
            # Guardarlo ahora conserva lo terminado aunque el vigilante corte la siguiente.
            estado[fuente] = ahora.date().isoformat()
            if fuente == 'mercadolibre':
                # Los pagos quedaron vinculados a ventas viejas. Sacar su marca en
                # el mismo guardado, aun con --solo mercadolibre: la próxima diaria
                # tiene que rehacerlos si esta corrida no llega a hacerlo.
                estado.pop('mercadopago', None)
            try:
                ml.guardar_json(estado_ruta, estado)
            except OSError:
                print(f'{fuente}: no se pudo guardar el estado; se volverá a intentar en la próxima corrida.')
        if resumen['motivo']:
            resumen['ok'] = False
            fallo = True
        control['fuentes'][fuente] = resumen
        guardar_control_parcial()
        print(f"{fuente}: {resumen['filas']} filas" + (f", {resumen['descuadradas']} descuadradas" if fuente == 'mercadolibre' else '') + (f"; {resumen['motivo']}" if resumen['motivo'] else ''))
    vigilante.fuente = 'guardado final de control.json'
    if intentadas:
        control['corrida'] = ml.fecha(ahora.isoformat())
    elif not args.rapida and args.solo_pendientes and not control_cambio:
        print('Nada pendiente: todo se bajó bien hoy.')
        return 0
    try:
        ml.guardar_json(control_ruta, control)
    except OSError:
        print('No se pudo guardar control.json; revisar la carpeta de salida.', file=sys.stderr)
        return 1
    return int(fallo)


if __name__ == '__main__':
    sys.exit(main())
