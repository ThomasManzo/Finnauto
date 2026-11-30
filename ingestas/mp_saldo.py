"""Saldo diario de Mercado Pago: conserva el historial y agrega días cerrados."""
import csv
import datetime as dt
from decimal import Decimal, InvalidOperation
import io
import json
from pathlib import Path
import time
import urllib.parse

from ingestas import meli_oauth
from ingestas.mp_liquidaciones import _http
from ingestas.meli_ventas import ErrorDatos, atomico, fecha, instante, limites, meses, monto

BASE = 'https://api.mercadopago.com/v1/account/release_report'
COLUMNAS = ['fecha', 'disponible', 'a_liberar', 'intereses_del_dia']
REPEDIR_SEGUNDOS = 2 * 60 * 60
REQUERIDAS = {'DATE', 'DESCRIPTION', 'NET_CREDIT_AMOUNT', 'NET_DEBIT_AMOUNT', 'BALANCE_AMOUNT'}


def leer_reporte(contenido, configuracion, desde, hasta):
    """Comprueba toda la cadena antes de calcular los cierres que faltan."""
    try:
        lector = csv.DictReader(io.StringIO(contenido.decode('utf-8-sig')),
                                delimiter=configuracion.get('separator') or ';')
        if not REQUERIDAS.issubset(lector.fieldnames or []):
            raise ErrorDatos('al reporte de saldo le faltan columnas obligatorias')
        saldo, apertura, anterior = None, None, None
        cierres, intereses = {}, {}
        for registro in lector:
            if not registro.get('DATE'):
                continue  # El total del reporte no es un movimiento.
            dia = dt.date.fromisoformat(registro['DATE'][:10])
            # Validar la fecha completa sin cambiar el día escrito por la cuenta.
            instante(registro['DATE'])
            valores = [Decimal(registro[c].replace(',', '.')) for c in
                       ('NET_CREDIT_AMOUNT', 'NET_DEBIT_AMOUNT', 'BALANCE_AMOUNT')]
            if not all(v.is_finite() for v in valores):
                raise ErrorDatos('el reporte de saldo trae un importe inválido')
            credito, debito, nuevo = valores
            if saldo is None:
                if registro['DESCRIPTION'].strip():
                    raise ErrorDatos('al reporte de saldo le falta la fila de apertura')
                apertura = dia
            elif nuevo != saldo + credito - debito:
                raise ErrorDatos('los saldos del reporte no encadenan con sus créditos y débitos')
            if anterior is not None and dia < anterior:
                raise ErrorDatos('el reporte de saldo tiene fechas fuera de orden')
            saldo, anterior = nuevo, dia
            cierres[dia] = saldo
            if registro['DESCRIPTION'] == 'asset_management':
                intereses[dia] = intereses.get(dia, Decimal(0)) + credito - debito
        if apertura is None or apertura > desde:
            raise ErrorDatos('falta una apertura que cubra los días solicitados')
        saldo = cierres[max(d for d in cierres if d <= desde)]
        filas = []
        dia = desde
        while dia <= hasta:
            saldo = cierres.get(dia, saldo)
            filas.append(dict(fecha=dia.isoformat(), disponible=monto(saldo), a_liberar='',
                              intereses_del_dia=monto(intereses.get(dia, 0))))
            dia += dt.timedelta(days=1)
        return filas
    except (ValueError, TypeError, KeyError, InvalidOperation, csv.Error):
        raise ErrorDatos('el reporte de saldo tiene fechas, importes o columnas inválidos') from None


def bajar(sesion, carpeta, ruta_csv, desde, hasta):
    """Devuelve el historial ampliado; el llamador guarda solo si no hay faltantes."""
    ruta_csv, carpeta = Path(ruta_csv), Path(carpeta)
    filas = []
    if ruta_csv.exists():
        with ruta_csv.open(encoding='utf-8-sig', newline='') as archivo:
            filas = list(csv.DictReader(archivo))
        if filas:
            desde = max(dt.date.fromisoformat(f['fecha']) for f in filas) + dt.timedelta(days=1)
    if desde > hasta:
        return filas, ''  # No hace falta ni consultar el permiso cuando ya está al día.

    def pedir(sufijo='', cuerpo=None, crudo=False):
        return sesion.pedir('mercadopago', BASE + sufijo, _http, cuerpo, crudo)

    configuracion, listado = None, None

    def listar():
        datos = pedir('/list')
        if not isinstance(datos, list):
            raise ErrorDatos('la lista de reportes de saldo vino en un formato inesperado')
        return datos

    tramos = list(meses(desde, hasta))
    esperas = 0
    hoy = fecha(dt.datetime.now(meli_oauth.HORA_BA).isoformat())[:10]
    for numero, (inicio, fin) in enumerate(tramos):
        clave = inicio.isoformat() + '_' + fin.isoformat()
        ruta = carpeta / (clave + '.csv')
        config_ruta = ruta.with_suffix('.config.json')
        corte = max(inicio, desde)
        if ruta.exists():
            config = json.loads(config_ruta.read_text()) if config_ruta.exists() else {'separator': ';'}
            filas.extend(leer_reporte(ruta.read_bytes(), config, corte, fin))
            continue
        if configuracion is None:
            configuracion = pedir('/config')  # Solo lectura; no cambiar ni programar reportes.
            listado = listar()
        a, b = limites(inicio, fin)

        def coincide(reporte):
            return instante(reporte['begin_date']) == a and instante(reporte['end_date']) == b

        def candidato():
            return next((r for r in listado if r.get('status') in ('enabled', 'processed')
                         and (r.get('format') or Path(r.get('file_name', '')).suffix[1:]).upper() == 'CSV'
                         and coincide(r)), None)

        reporte = candidato()
        marca = carpeta / (clave + '.pedido.json')
        pendiente = any(r.get('status') == 'pending' and coincide(r) for r in listado)
        # Mercado Pago a veces acepta un pedido y no lo genera: pasado un rato se puede volver a pedir.
        pedido = json.loads(marca.read_text()) if marca.exists() else {}
        vigente = pedido.get('fecha') == hoy and time.time() - pedido.get('hora', 0) < REPEDIR_SEGUNDOS
        if not reporte and not pendiente and not vigente:
            utc = lambda valor: valor.astimezone(dt.timezone.utc).isoformat().replace('+00:00', 'Z')
            pedir(cuerpo={'begin_date': utc(a), 'end_date': utc(b)})
            atomico(marca, json.dumps({'fecha': hoy, 'hora': time.time()}).encode())
        # Cinco minutos compartidos entre todos los meses, no cinco por cada uno.
        while not reporte and esperas < 10:
            time.sleep(30)
            esperas += 1
            listado = listar()
            reporte = candidato()
        if not reporte:
            faltantes = [i.isoformat() + '_' + f.isoformat() for i, f in tramos[numero:]]
            return filas, 'faltan saldos de: ' + ', '.join(faltantes)
        contenido = pedir('/' + urllib.parse.quote(reporte['file_name'], safe=''), crudo=True)
        nuevas = leer_reporte(contenido, configuracion, corte, fin)
        atomico(config_ruta, json.dumps(configuracion).encode())
        atomico(ruta, contenido)
        filas.extend(nuevas)
    return filas, ''


# 27/11/2026 (tarea 100): todos los movimientos del reporte de liberaciones en un CSV, para el cierre de mes.
# Es el único reporte que trae los retiros (payout) y cierra con el saldo; el de liquidaciones no los trae.
# De cada mes se usa el reporte más largo (ver armar_liberaciones): así no hay repetidos y el saldo encadena.
COLUMNAS_LIBERACIONES = ['fecha', 'id', 'descripcion', 'credito', 'debito', 'saldo', 'medio', 'unidad']


def armar_liberaciones(carpeta, ruta_csv):
    # 28/11/2026: los reportes de un mismo mes se pisan (01/11 al 03/11, 01/11 al 04/11...) y MP ordena distinto los movimientos
    # del mismo segundo, así que el saldo de cada fila cambia de un reporte a otro y "sacar los repetidos" dejaba duplicados.
    # Ahora, de cada mes se usa UN solo reporte: el que llega más lejos (el nombre es inicio_fin.csv). Sus filas, enteras.
    elegidos = {}
    for reporte in Path(carpeta).glob('*.csv'):
        partes = reporte.stem.split('_')
        if len(partes) != 2:
            continue
        inicio, fin = partes
        if inicio not in elegidos or fin > elegidos[inicio][0]:
            elegidos[inicio] = (fin, reporte)
    inicios = sorted(elegidos)
    filas = []
    saldo_union = None
    fin_anterior = None
    if not inicios:
        raise ErrorDatos('no hay reportes de liberaciones; se conserva el CSV anterior')
    for k, inicio in enumerate(inicios):
        fin, reporte = elegidos[inicio]
        siguiente = inicios[k + 1] if k + 1 < len(inicios) else None
        config = reporte.with_suffix('.config.json')
        try:
            inicio_d, fin_d = dt.date.fromisoformat(inicio), dt.date.fromisoformat(fin)
            if inicio_d > fin_d or (fin_anterior and inicio_d > fin_anterior + dt.timedelta(days=1)):
                raise ErrorDatos('faltan días entre los reportes de liberaciones')
            sep = (json.loads(config.read_text(encoding='utf-8')).get('separator') or ';') if config.exists() else ';'
            with reporte.open(encoding='utf-8-sig', newline='') as archivo:
                lector = csv.DictReader(archivo, delimiter=sep)
                if not REQUERIDAS.issubset(lector.fieldnames or []):
                    raise ErrorDatos('al reporte de liberaciones le faltan columnas obligatorias')
                saldo, anterior = None, None
                saldo_corte = None
                for numero, r in enumerate(lector, 2):
                    if not r.get('DATE'):
                        if (r.get('DESCRIPTION') or '').strip():
                            raise ErrorDatos('hay un movimiento sin fecha en liberaciones')
                        continue  # El resumen no es un movimiento.
                    dia = dt.date.fromisoformat(r['DATE'][:10])
                    momento = instante(r['DATE'])
                    credito, debito, nuevo = [Decimal(r[c].replace(',', '.')) for c in
                        ('NET_CREDIT_AMOUNT', 'NET_DEBIT_AMOUNT', 'BALANCE_AMOUNT')]
                    if not all(v.is_finite() for v in (credito, debito, nuevo)) or credito < 0 or debito < 0:
                        raise ErrorDatos('hay importes inválidos en liberaciones')
                    if not inicio_d <= dia <= fin_d or (anterior is not None and momento < anterior):
                        raise ErrorDatos('hay fechas fuera de orden o del período en liberaciones')
                    apertura = saldo is None
                    if apertura:
                        if (r.get('DESCRIPTION') or '').strip():
                            raise ErrorDatos('falta la apertura del reporte de liberaciones')
                        if saldo_union is not None and nuevo != saldo_union:
                            raise ErrorDatos('la apertura no coincide con el cierre del reporte anterior')
                    elif nuevo != saldo + credito - debito:
                        raise ErrorDatos('los saldos de liberaciones no encadenan en la fila ' + str(numero))
                    elif not (r.get('DESCRIPTION') or '').strip():
                        raise ErrorDatos('hay una apertura repetida o un movimiento sin descripción')
                    saldo, anterior = nuevo, momento
                    if siguiente and r['DATE'][:10] >= siguiente:
                        continue  # Se valida también el resto, aunque la salida use el reporte siguiente.
                    saldo_corte = nuevo
                    if apertura:
                        continue
                    filas.append(dict(fecha=r['DATE'][:19].replace('T', ' '), id=r.get('SOURCE_ID', ''), descripcion=r['DESCRIPTION'],
                                      credito=monto(credito), debito=monto(debito), saldo=monto(nuevo),
                                      medio=r.get('PAYMENT_METHOD', ''), unidad=r.get('BUSINESS_UNIT', '')))
                if saldo is None or saldo_corte is None:
                    raise ErrorDatos('el reporte de liberaciones está vacío o no tiene apertura útil')
                saldo_union = saldo_corte
                fin_anterior = fin_d
        except (ValueError, TypeError, KeyError, InvalidOperation, csv.Error, UnicodeError) as exc:
            raise ErrorDatos('reporte de liberaciones inválido; se conserva el CSV anterior') from None
    # Se conserva el orden validado: reordenar filas del mismo instante rompe sus saldos.
    salida = io.StringIO()
    escritor = csv.DictWriter(salida, fieldnames=COLUMNAS_LIBERACIONES, lineterminator='\n')
    escritor.writeheader()
    escritor.writerows(filas)
    atomico(ruta_csv, salida.getvalue().encode('utf-8'))
    return len(filas)
