"""Lee los cierres de caja y los descubiertos acordados de la copia en Excel que la planilla del cliente ya deja en Drive.

La planilla no se toca. Trae mucho más de lo que hace falta: se guarda solo el recorte que se usa, no el archivo entero.
"""
from datetime import date, datetime
from decimal import Decimal
import json
from pathlib import Path
import re

from django.utils import timezone

from datos.adaptadores.cargas_excel import abrir_excel, sin_avisos_excel
from datos.adaptadores.csv_ecommerce import FilaInvalida
from datos.adaptadores.tango_excel import anotar_fila, publicar_foto, simple
from datos.cargas import PLANILLA
from datos.models import Corrida

NOMBRE = re.compile(r'(.+) - Cash Flow (\d{4}-\d{2}-\d{2} \d{4})')
CIERRES, DESCUBIERTOS = 'Cierres_caja', 'Descubiertos'
# Solapa, columnas y cuántas bajas se aceptan sin preguntar. Los cierres se acumulan: que falten varios no es normal.
LISTAS = {
    CIERRES: ('Saldos Bancarios', {'cuenta': 'Banco', 'fecha': 'Fecha', 'saldo': 'Saldo (caja real, sin cheques)', 'origen': 'Origen', 'notas': 'Observaciones'}, (2, .10)),
    DESCUBIERTOS: ('Deuda Bancaria', {'cuenta': 'Banco', 'linea': 'Linea / Producto', 'importe': 'Capital Original', 'vence': 'Fecha Vto. Final'}, (0, .50)),
}
OPCIONALES = {'vence'}  # Si la planilla no tiene esa columna, se sigue sin el dato.


def buscar_copia(cliente, carpeta):
    """La copia más nueva de ese cliente, por la fecha y la hora del nombre. Devuelve (día, hora, ruta) o None."""
    carpeta, copias = Path(carpeta), []
    for ruta in [*carpeta.glob('*.xlsx'), *carpeta.glob('*/*.xlsx')]:
        partes = NOMBRE.fullmatch(ruta.stem)
        if not partes or simple(partes[1]) != simple(cliente.nombre):
            continue
        try:
            copias.append((datetime.strptime(partes[2], '%Y-%m-%d %H%M'), str(ruta)))
        except ValueError:
            continue
    if not copias:
        return None
    momento = max(copias)[0]
    ultimas = [ruta for cuando, ruta in copias if cuando == momento]
    if len({Path(r).read_bytes() for r in ultimas}) > 1:
        raise FilaInvalida(f'Hay copias distintas de la planilla con la misma fecha y hora ({momento:%d/%m/%Y %H:%M}). No se sabe cuál vale.')
    ruta = min(ultimas)
    return momento.date(), f'{momento:%H%M}', Path(ruta)


def filas_de(hoja, columnas):
    """Los renglones que siguen a los títulos, con su número. Corta donde empieza otra tabla: «B) …», o sus propios títulos."""
    lugar = None
    for numero, celdas in enumerate(hoja.iter_rows(values_only=True), 1):
        if lugar is None:
            titulos = [simple(v) for v in celdas]
            if all(titulos.count(simple(c)) == 1 for campo, c in columnas.items() if campo not in OPCIONALES):
                lugar = {campo: titulos.index(simple(c)) for campo, c in columnas.items() if simple(c) in titulos}
            elif numero == 10:
                break
        elif re.match(r'[a-z]\)', simple(celdas[0] if celdas else '')) or lugar['cuenta'] < len(celdas) and simple(celdas[lugar['cuenta']]) == simple(columnas['cuenta']):
            return
        else:
            yield numero, {campo: celdas[i] if i < len(celdas) else None for campo, i in lugar.items()}
    if lugar is None:
        raise FilaInvalida(f'Falta alguna columna: {", ".join(f"«{c}»" for c in columnas.values())}.')


def cierres(filas):
    """Los cierres de las cajas. Los saldos de los bancos ya entran por su lista: uno puesto a mano no se toma, se cuenta para avisar."""
    propias, bancos_a_mano = [], 0
    for numero, f in filas:
        origen = simple(f.pop('origen'))
        if origen.startswith('extracto') or not simple(f['cuenta']) and f['fecha'] is None and f['saldo'] in (None, ''):
            continue
        if not simple(f['cuenta']) or simple(f['cuenta']).startswith('#'):
            propias.append((numero, dict(f, cuenta=None)))  # Un saldo sin decir de quién es: se rechaza al leerlo.
            continue
        if simple(f['cuenta']).startswith('caja'):
            propias.append((numero, f))
        else:
            bancos_a_mano += 1
    return propias, f'No se tomaron saldos de bancos puestos a mano en la planilla: {bancos_a_mano}.' if bancos_a_mano else ''


def descubiertos(filas):
    """Lo acordado con cada banco, un renglón por línea. Sin importe no es cero: no se informa."""
    acuerdos = {}
    for numero, f in filas:
        importe = f['importe']
        if 'descubierto' not in simple(f['linea']) or importe is None or importe == '' or importe == 0:
            continue
        if isinstance(importe, bool) or not isinstance(importe, (int, float)) or importe < 0 or not simple(f['cuenta']) or simple(f['cuenta']).startswith('#'):
            acuerdos[f'renglón {numero}'] = numero, dict(cuenta=f['cuenta'], importe='No se entiende')  # Se rechaza al leerlo.
            continue
        vence = f.get('vence')
        if isinstance(vence, (int, float)) or isinstance(vence, str) and re.search(r'[#\d]', vence):  # «A confirmar» sí vale: todavía no se sabe.
            acuerdos[f'renglón {numero}'] = numero, dict(cuenta=f['cuenta'], importe='No se entiende')  # Sin fecha parecería que no vence nunca.
            continue
        vence = vence.date() if isinstance(vence, datetime) else vence if isinstance(vence, date) else None
        # Dos líneas iguales con distinto vencimiento van aparte; con el mismo, se suman.
        nombre, vuelta = ' '.join(str(f['linea']).split()), 1
        while (clave := (simple(f['cuenta']), simple(nombre))) in acuerdos and acuerdos[clave][1].get('vence') != vence:
            vuelta += 1
            nombre = f"{' '.join(str(f['linea']).split())} ({vuelta})"
        _, junto = acuerdos.setdefault(clave, (numero, dict(cuenta=f['cuenta'], linea=nombre, importe='0', **({'vence': vence} if vence else {}))))
        junto['importe'] = str(Decimal(junto['importe']) + Decimal(format(importe, '.15g')))
    return list(acuerdos.values()), ''


@sin_avisos_excel()
def recortar(lista, contenido):
    """De la planilla entera, solo los renglones que se usan. El mismo contenido da siempre el mismo recorte."""
    solapa, columnas, _ = LISTAS[lista]
    libro = abrir_excel(contenido)
    try:
        if solapa not in libro.sheetnames:
            raise FilaInvalida(f'Falta la solapa «{solapa}».')
        filas, aviso = (cierres if lista == CIERRES else descubiertos)(filas_de(libro[solapa], columnas))
    finally:
        libro.close()
    fechas = lambda v: v.isoformat() if isinstance(v, (date, datetime)) else str(v)
    return json.dumps({'lista': lista, 'filas': filas}, ensure_ascii=False, sort_keys=True, default=fechas).encode(), aviso


def leer_recorte(cliente, lista, contenido):
    recorte = json.loads(contenido)
    if recorte['lista'] != lista:
        raise FilaInvalida('El recorte es de otra lista.')
    errores, vistas = [], set()
    for numero, valores in recorte['filas']:
        try:
            for campo in ('fecha', 'vence'):
                if isinstance(valores.get(campo), str):
                    valores[campo] = datetime.fromisoformat(valores[campo])
            if lista == DESCUBIERTOS and Decimal(valores['importe']) <= 0:
                raise ValueError
            anotar_fila(cliente, lista, valores, vistas)
        except (ValueError, TypeError, ArithmeticError):
            errores.append(str(numero))
    return {'leidas': len(recorte['filas']), 'rechazadas': len(errores)}, errores


def sin_copia(cliente, motivo):
    """Si no hay de dónde leer también queda anotado: si no, Conexiones seguiría en verde con lo de ayer."""
    ahora = timezone.now()
    for lista in LISTAS:
        Corrida.objects.create(cliente=cliente, fuente=lista, inicio=ahora, fin=ahora, estado='fallo', mensaje=motivo, parametros={'foto': str(timezone.localdate())})


def importar_lista(cliente, lista, foto, hora, ruta, confirmar=False):
    avisos = []

    def recorte():
        contenido, aviso = recortar(lista, Path(ruta).read_bytes())
        avisos.append(aviso)
        return contenido

    corrida = publicar_foto(cliente, lista, foto, recorte, leer_recorte, LISTAS[lista][2], PLANILLA, confirmar, hora)
    if corrida.estado == 'ok' and any(avisos):
        corrida.mensaje = avisos[0]
        corrida.save(update_fields=['mensaje'])
    return corrida
