"""Los conectores preparan archivos; solamente el proceso principal publica."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
# El orden importa: Mercado Pago vincula sus movimientos con las ventas que recién bajaron.
ARCHIVOS = {
    'dolar': ('dolar.csv',),
    'dolar_tipos': ('dolar_tipos.csv',),
    'galicia': ('galicia_movimientos.csv', 'galicia_saldo.csv'),
    'mercadolibre': ('ml_ventas.csv',),
    'tiendanube': ('tn_ordenes.csv',),
    'mercadolibre_publicidad': ('ml_publicidad.csv',),
    'mercadopago': ('mp_movimientos.csv',),
    'mercadopago_saldo': ('mp_saldo.csv', 'mp_liberaciones.csv'),
}
DESDE = '2025-10-01'  # El mismo comienzo que mercado_datos.
# Las ventas también consultan cada pago, que está del lado de Mercado Pago.
PERMISOS = {
    'mercadolibre': ('mercadolibre', 'mercadopago'),
    'tiendanube': ('tiendanube',),
    'mercadolibre_publicidad': ('mercadolibre',),
    'mercadopago': ('mercadopago',),
    'mercadopago_saldo': ('mercadopago',),
}
# Muestran el día en curso y se repiten cada media hora; el resto trabaja con días cerrados.
FRECUENTES = {'mercadolibre', 'tiendanube'}
# Minutos. La pasada completa de ventas repasa pago y envío de los últimos 15 días, uno por uno.
LIMITES = {'mercadolibre': 45, 'mercadolibre_publicidad': 15, 'mercadopago': 15, 'mercadopago_saldo': 15, 'tiendanube': 10}
LIMITE_RAPIDA = 10


def usar_ingestas():
    # Las ingestas son las mismas que usa el sistema actual y viven en la raíz del repo.
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
