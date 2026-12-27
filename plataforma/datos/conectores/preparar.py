"""Se ejecuta en otro proceso, sin importar Django ni abrir la base."""
import csv
import io
import json
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

# Las ingestas siguen siendo compartidas con el sistema actual.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from ingestas import dolar, galicia_datos as galicia


class Fallo(ValueError):
    pass


def csv_bytes(columnas, filas):
    salida = io.StringIO(newline='')
    escritor = csv.DictWriter(salida, fieldnames=columnas)
    escritor.writeheader()
    escritor.writerows(filas)
    return salida.getvalue().encode('utf-8')


def cuenta(valor):
    # Un número con decimales (ej. 123.0 en un JSON) se convertiría en "123-0":
    # otra cuenta. Sólo aceptamos texto o enteros.
    if isinstance(valor, (float, bool)):
        raise Fallo('La cuenta está enmascarada o es ambigua.')
    texto = str(valor or '').strip()
    if not re.fullmatch(r'[0-9]+(?:[ ./-][0-9]+)*', texto):
        raise Fallo('La cuenta está enmascarada o es ambigua.')
    return re.sub(r'[^0-9]', '', texto).lstrip('0')


def preparar_galicia(trabajo, cfg, hoy):
    if not cfg or not cuenta(cfg.get('cuenta')):
        raise Fallo('Falta configurar la cuenta y carpeta de Galicia.')
    carpeta = Path(cfg['carpeta_drive_destino'])
    if not carpeta.is_absolute() or not carpeta.is_dir():
        raise Fallo('No se puede leer la carpeta de Galicia.')
    # Trabajamos sobre una foto: validar un archivo y después leer otro sería inseguro.
    foto = trabajo / 'banco'
    foto.mkdir(mode=0o700)
    patron = re.compile(re.escape(cfg['prefijo_archivo']) + r' \d{4}-\d{2}-\d{2}\.xlsx')
    for ruta in carpeta.iterdir():
        if patron.fullmatch(ruta.name) or ruta.match('_SALDOS_Galicia_*.json') or ruta.name == hoy.strftime('_ESTADO_Galicia_%d-%m.txt'):
            (foto / ruta.name).write_bytes(ruta.read_bytes())
    saldos = list(foto.glob('_SALDOS_Galicia_*.json'))
    if not saldos:
        raise Fallo('No se puede comprobar la cuenta de Galicia.')
    extractos_comprobados = set()
    for ruta in saldos:
        empresas = json.loads(ruta.read_text())['empresas']
        if len(empresas) != 1 or cuenta(empresas[0].get('cuenta')) != cuenta(cfg['cuenta']):
            raise Fallo('La cuenta de Galicia no coincide o no se puede comprobar.')
        extractos_comprobados.add(empresas[0].get('archivo_extracto'))
    extractos = {ruta.name for ruta in foto.glob('*.xlsx')}
    if extractos_comprobados - extractos:
        raise Fallo('Falta el extracto correspondiente a un saldo de Galicia.')
    # El bot pisa los JSON por día/mes. Un Excel viejo sin comprobante sólo se omite
    # si todas sus filas ya están en la historia confiable recibida del principal.
    def cantidades(filas):
        return Counter(tuple(galicia._movimiento(f)[c] for c in galicia.COLUMNAS_MOVIMIENTOS[:-1]) for f in filas)
    respaldo = cantidades(galicia._leer_csv(trabajo / 'galicia_movimientos.csv'))
    for nombre in extractos - extractos_comprobados:
        ruta = foto / nombre
        fecha = date.fromisoformat(nombre[-15:-5])
        if fecha.year >= hoy.year or cantidades(galicia.leer_planilla_galicia(ruta, cuenta=cfg['cuenta'])['movimientos']) - respaldo:
            raise Fallo('No se puede vincular cada extracto de Galicia con su cuenta; importar historia completa.')
        ruta.unlink()

    cfg = dict(cfg, carpeta_drive_destino=str(foto))
    filas, saldos, resumen = galicia.leer(cfg, trabajo, hoy)
    if not resumen['ok']:
        raise Fallo('El bot de Galicia no tiene una descarga válida y reciente.')
    # La ingesta deduplica; aquí conservamos el máximo por archivo, nunca la suma.
    anteriores = galicia._leer_csv(trabajo / 'galicia_movimientos.csv')
    fuentes = [anteriores]
    for ruta in sorted(foto.glob('*.xlsx')):
        fuentes.append(galicia.leer_planilla_galicia(ruta, cuenta=cfg['cuenta'])['movimientos'])
    maximos, filas = Counter(), []
    for origen in fuentes:
        cantidades = Counter()
        for original in origen:
            fila = galicia._movimiento(original)
            clave = tuple(fila[c] for c in galicia.COLUMNAS_MOVIMIENTOS[:-1])
            cantidades[clave] += 1
            if cantidades[clave] > maximos[clave]:
                filas.append(fila)
        maximos |= cantidades
    filas.sort(key=lambda f: f['fecha'])
    resumen['filas'] = len(filas)
    return {'galicia_movimientos.csv': csv_bytes(galicia.COLUMNAS_MOVIMIENTOS, filas),
            'galicia_saldo.csv': csv_bytes(galicia.COLUMNAS_SALDO, saldos)}, resumen


def preparar(fuente, trabajo, desde, hasta, cfg):
    trabajo = Path(trabajo)
    if fuente == 'galicia':
        cfg = cfg or galicia.configuracion(Path(__file__).resolve().parents[3], cfg_cliente(trabajo))
        return preparar_galicia(trabajo, cfg, hasta)
    tipos = fuente == 'dolar_tipos'
    nombre = fuente + '.csv'
    anteriores = galicia._leer_csv(trabajo / nombre)
    filas = (dolar.bajar_tipos if tipos else dolar.bajar)(trabajo, desde, hasta)
    claves = lambda fs: {(f['fecha'], f.get('tipo', 'oficial')) for f in fs}
    guardadas = claves(anteriores)
    esperadas = {( (desde + timedelta(days=n)).isoformat(), tipo)
                 for n in range((hasta - desde).days + 1)
                 for tipo in (('oficial', 'mep', 'blue') if tipos else ('oficial',))}
    if esperadas - guardadas and not (claves(filas) - guardadas):
        raise Fallo('Faltan cotizaciones y la consulta no agregó días nuevos.')
    fechas = [f['fecha'] for f in filas]
    return {nombre: csv_bytes(dolar.COLUMNAS_TIPOS if tipos else dolar.COLUMNAS, filas)}, dict(
        ok=True, filas=len(filas), desde=min(fechas, default=''), hasta=max(fechas, default=''), motivo='')


def cfg_cliente(trabajo):
    return json.loads((trabajo / 'pedido.json').read_text())['cliente']


def principal(trabajo, permisos):
    """Devuelve lo que lee el proceso principal. Un error inesperado no cuenta su texto: puede traer datos."""
    rechazados = []
    try:
        pedido = json.loads((trabajo / 'pedido.json').read_text())
        fuente, desde, hasta = pedido['fuente'], date.fromisoformat(pedido['desde']), date.fromisoformat(pedido['hasta'])
        if fuente in ('dolar', 'dolar_tipos', 'galicia'):
            archivos, resumen = preparar(fuente, trabajo, desde, hasta, pedido.get('configuracion'))
        else:
            from ecommerce import preparar_ecommerce, rechazados
            archivos, resumen = preparar_ecommerce(fuente, trabajo, desde, hasta, pedido, permisos, csv_bytes)
        for nombre, contenido in archivos.items():
            (trabajo / ('nuevo_' + nombre)).write_bytes(contenido)
        return dict(archivos=list(archivos), resumen=resumen)
    except Exception as error:
        propio = isinstance(error, (Fallo, dolar.ml.ErrorDatos, dolar.ml.meli_oauth.ErrorAutorizacion))
        return dict(error=str(error) if propio else 'No se pudo consultar o leer la fuente.', rechazados=sorted(rechazados))


if __name__ == '__main__':
    carpeta = Path(sys.argv[1])
    # Los permisos llegan por la entrada del programa: no quedan en un archivo ni en la lista de procesos.
    recibido = sys.stdin.read()
    (carpeta / 'resultado.json').write_text(json.dumps(principal(carpeta, json.loads(recibido) if recibido else {})))
