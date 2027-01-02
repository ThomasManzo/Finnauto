# -*- coding: utf-8 -*-
"""Manda a la plataforma de finauto los archivos que la notebook de NAVAR ya junta en Drive. Solo los lee: no cambia nada.

Usa el programa general (herramientas/enviar.py). Lo único propio de NAVAR es qué archivos van y dónde está la carpeta de
Drive en esta máquina. La configuración queda en clientes/navar/privado/envio.json y se arma de nuevo en cada corrida.

  python clientes/navar/herramientas/enviar_plataforma.py --mirar         dice qué mandaría
  python clientes/navar/herramientas/enviar_plataforma.py --crear-llave   muestra el código de esta computadora (no es secreto)
  python clientes/navar/herramientas/enviar_plataforma.py                 manda lo que cambió
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / 'herramientas')]

DIRECCION = 'https://finauto-plataforma.onrender.com'
TANGO = ['*/A cobranzas *.xlsx', '*/AA cobranzas *.xlsx', '*/A pagos *.xlsx', '*/AA pagos *.xlsx', 'Cheques/A cheques *.xlsx', 'Cheques/AA cheques *.xlsx',
         '*/A tesoreria detalle *.xlsx', '*/AA tesoreria detalle *.xlsx', '*/A ventas detalle *.xlsx', '*/AA ventas detalle *.xlsx', 'Proveedores/lista_administracion.json']
# Los saldos que ve el bot en cada banco, de varios días: con eso la plataforma sabe cuánto descubierto da cada uno.
BANCOS = ['_para la Sheet/para_pegar_*.xlsx', {'patron': 'Bancos/*/_SALDOS_*.json', 'ultimos': 15}]


def configuracion(datos):
    return {'direccion': DIRECCION, 'cliente': 'navar', 'paquetes': [
        {'tipo': 'tango', 'carpeta': str(datos), 'archivos': TANGO}, {'tipo': 'bancos', 'carpeta': str(datos), 'archivos': BANCOS},
        {'tipo': 'planilla', 'carpeta': str(Path(datos) / 'Tablero' / 'fuente'), 'archivos': ['NAVAR - Cash Flow *.xlsx']}]}


def main(args):
    from enviar import main as enviar
    from ingestas.drive_local import carpeta_datos
    datos = carpeta_datos('NAVAR - Datos')
    if not datos or not Path(datos).is_dir():
        print('No se encuentra «NAVAR - Datos». ¿Está abierto Google Drive?')
        return 1
    ruta = REPO / 'clientes' / 'navar' / 'privado' / 'envio.json'
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(configuracion(datos), ensure_ascii=False, indent=1), encoding='utf-8')
    return enviar(['--config', str(ruta), *args])


if __name__ == '__main__':
    for salida in (sys.stdout, sys.stderr):
        if hasattr(salida, 'reconfigure'):
            salida.reconfigure(encoding='utf-8', errors='replace')  # En Windows la consola no entiende los acentos.
    sys.exit(main(sys.argv[1:]))
