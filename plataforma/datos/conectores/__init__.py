"""Los conectores preparan archivos; solamente el proceso principal publica."""
ARCHIVOS = {
    'dolar': ('dolar.csv',),
    'dolar_tipos': ('dolar_tipos.csv',),
    'galicia': ('galicia_movimientos.csv', 'galicia_saldo.csv'),
}
DESDE = '2025-10-01'  # El mismo comienzo que mercado_datos.
