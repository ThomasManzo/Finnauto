"""Lee los saldos y movimientos de bancos y cajas, las cuotas de préstamos y los impuestos que el sistema actual ya deja ordenados.

No interpreta extractos: usa los `para_pegar_<qué>_<fecha>.xlsx`, los mismos que alimentan la planilla del cliente.
"""
from io import BytesIO
from pathlib import Path
import re

from django.utils import timezone
from openpyxl import load_workbook

from datos.adaptadores.cargas_excel import sin_avisos_excel
from datos.adaptadores.csv_ecommerce import FilaInvalida
from datos.adaptadores.tango_excel import leer_hoja, publicar_foto, ultimas

NOMBRE = re.compile(r'para_pegar_(bancos|cajas|deuda|impuestos)_(\d{4}-\d{2}-\d{2})')
COMUNES = {'fecha': 'Fecha', 'cuenta': 'Banco / Cuenta', 'empresa': 'Empresa', 'tipo': 'Tipo', 'categoria': 'Categoria', 'concepto': 'Concepto / Detalle',
           'importe': 'Importe', 'referencia': 'Referencia', 'estado': 'Estado'}
# Qué lista sale de qué archivo y solapa, con sus columnas y cuántas bajas se aceptan sin preguntar.
LISTAS = {
    'Banco_saldos': ('bancos', 'Saldos Bancarios', {'fecha': 'Fecha', 'banco': 'Banco', 'cuenta': 'Cuenta / Nro', 'empresa': 'Empresa',
                     'saldo': 'Saldo (caja real, sin cheques)', 'notas': 'Observaciones'}, (15, .02)),
    'Banco_movimientos': ('bancos', 'Movimientos', {**COMUNES, 'medio': 'Medio de Pago', 'notas': 'Observaciones'}, (15, .02)),
    # En las cajas se corrigen comprobantes de Tango todo el tiempo: hay más bajas normales.
    'Caja_movimientos': ('cajas', 'Movimientos', {**COMUNES, 'cuenta_tango': 'Cuenta Tango', 'leyenda': 'Leyenda'}, (60, .10)),
    # Estas dos se rehacen enteras cuando se refinancia o se firma un plan: ahí conviene que alguien lo confirme.
    'Cuotas_prestamos': ('deuda', 'Cronograma', {'banco': 'Banco', 'empresa': 'Empresa', 'linea': 'Linea / Producto', 'cuota': 'Nro Cuota', 'vencimiento': 'Fecha Vencimiento',
                         'capital': 'Importe Capital', 'interes': 'Importe Interes', 'estado': 'Estado', 'debito_automatico': 'Debito Automatico', 'notas': 'Observaciones'}, (15, .40)),
    'Impuestos_a_pagar': ('impuestos', 'Deuda Impositiva', {'impuesto': 'Impuesto', 'empresa': 'Empresa', 'periodo': 'Periodo', 'vencimiento': 'Fecha Vencimiento', 'importe': 'Importe',
                          'estado': 'Estado', 'cuota': 'Nro Cuota (si aplica)', 'debito_automatico': 'Debito Automatico', 'notas': 'Observaciones'}, (15, .40)),
}


def sirve(lista, columnas):
    """Qué se controla en cada fila además de los tipos."""
    if lista == 'Cuotas_prestamos':
        return lambda v: any(v.get(c) not in (None, '') for c in ('capital', 'interes'))  # El total del Excel es una fórmula: vale la suma.
    if lista == 'Impuestos_a_pagar' or 'estado' not in columnas:
        return None
    # En los movimientos solo hay plata que ya se movió. Un renglón proyectado se sumaría como si hubiera pasado.
    return lambda v: v.pop('estado', None) == 'Real'


def buscar_fotos(carpeta):
    """La última foto de cada archivo, en la carpeta o un nivel adentro. Las copias y lo que tenga otro nombre se ignoran."""
    encontradas = []
    carpeta = Path(carpeta)
    for ruta in sorted([*carpeta.glob('*.xlsx'), *carpeta.glob('*/*.xlsx')]):
        partes = NOMBRE.fullmatch(ruta.stem)
        if not partes:
            continue
        try:
            foto = timezone.datetime.strptime(partes[2], '%Y-%m-%d').date()
        except ValueError:
            continue
        encontradas.append((partes[1], foto, ruta))
    archivos = ultimas(encontradas)
    return {lista: archivos[archivo] for lista, (archivo, *_) in LISTAS.items() if archivo in archivos}


@sin_avisos_excel()
def leer_lista(cliente, lista, contenido):
    _, solapa, columnas, _ = LISTAS[lista]
    libro = load_workbook(BytesIO(contenido), read_only=True, data_only=True)
    try:
        if solapa not in libro.sheetnames:
            raise FilaInvalida(f'Falta la solapa «{solapa}».')
        return leer_hoja(cliente, libro[solapa], lista, columnas, revisar=sirve(lista, columnas))
    finally:
        libro.close()


def importar_foto(cliente, lista, foto, ruta, confirmar=False):
    archivo, _, _, limites = LISTAS[lista]
    return publicar_foto(cliente, lista, foto, ruta, leer_lista, limites, f'{archivo}.xlsx', confirmar)
