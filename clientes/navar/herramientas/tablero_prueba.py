# -*- coding: utf-8 -*-
"""
tablero_prueba — el tablero con TODOS los módulos nuevos, solo para verlo Thomas (tarea 161).

No escribe nada en Drive: deja todo en `clientes/navar/privado/salidas/` (que no se sube a GitHub):
    tablero_prueba.html                 el tablero completo, con lo nuevo marcado "en prueba"
    mail_cobranza_quincenal.html        cómo quedaría el mail de cada 15 días
    Cuotas y gastos bancarios AAAA-MM-DD.xlsx

USO
    python clientes/navar/herramientas/tablero_prueba.py --privado "<repo principal>/clientes/navar/privado" --cache "<...>/.run/fotos"
"""

import argparse
import datetime
import glob
import io
import json
import os
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
BASE_REPO = os.path.abspath(os.path.join(AQUI, "..", "..", ".."))
sys.path[:0] = [BASE_REPO, AQUI]

import modulos_tablero
from lector import cruce_semanal, cuotas_prestamos, cuotas_y_gastos, gastos_banco, plazos_cobranza


def main(argv=None):
    ap = argparse.ArgumentParser(description="El tablero de NAVAR con lo nuevo, solo para probar")
    ap.add_argument("--drive", default=None)
    ap.add_argument("--privado", default=os.path.join(BASE_REPO, "clientes", "navar", "privado"))
    ap.add_argument("--cache", default=None)
    ap.add_argument("--hoy", default=datetime.date.today().isoformat())
    ap.add_argument("--proyecciones", default=None, help="carpeta con proyecciones guardadas, para probar Hallazgos")
    a = ap.parse_args(argv)
    if not a.drive:
        from ingestas.drive_local import carpeta_datos
        a.drive = carpeta_datos()
    hoy = datetime.date.fromisoformat(a.hoy)
    salidas = os.path.join(a.privado, "salidas")
    os.makedirs(salidas, exist_ok=True)
    if a.proyecciones:
        os.environ["FINAUTO_PROYECCIONES"] = a.proyecciones

    fuente = max(glob.glob(os.path.join(a.drive, "Tablero", "fuente", "*.xlsx")), key=os.path.getmtime)
    contrato = os.path.join(salidas, "contrato_prueba.json")
    subprocess.run([sys.executable, os.path.join(BASE_REPO, "lector", "cash_limpio.py"), "--archivo", fuente, "--cliente", "navar",
                    "--hoy", a.hoy, "--salida", contrato], check=True, capture_output=True, cwd=BASE_REPO)
    from dashboard import app, datos
    with io.open(contrato, encoding="utf-8") as f:
        paquete = datos.armar(json.load(f), "navar")
    extra, avisos = modulos_tablero.armar(paquete, a.drive, hoy, cache=a.cache, privado=a.privado)
    paquete.update(extra, en_prueba=True)

    def guardar(nombre, texto):
        with io.open(os.path.join(salidas, nombre), "w", encoding="utf-8") as f:
            f.write(texto)
        print(os.path.join(salidas, nombre))
    guardar("tablero_prueba.html", "<!doctype html>\n<html lang=\"es\">\n%s\n</html>" % app.render(paquete))
    if extra.get("cobranza"):
        guardar("mail_cobranza_quincenal.html", '<!doctype html><meta charset="utf-8">' + plazos_cobranza.mail(extra["cobranza"], hoy)["html"])

    d = cruce_semanal.armar(a.drive, "navar", hoy)
    tabla = cuotas_prestamos.leer(os.path.join(a.drive, "Deuda bancaria", cuotas_prestamos.ARCHIVO))
    filas, renglones = cuotas_y_gastos.gastos(d["detalle"])
    from lector import cruce_mail
    hasta = cruce_mail.cobertura(a.drive, d["sheet"], list(d["cuentas"]), d["ultimo_movimiento"], hoy)
    print(cuotas_y_gastos.escribir(os.path.join(salidas, "Cuotas y gastos bancarios %s.xlsx" % a.hoy),
                                   cuotas_y_gastos.cuotas(tabla, d["detalle"], hoy, d["meses"][0]), filas, renglones,
                                   gastos_banco.comparar(d["detalle"], hoy, hasta)))
    for x in avisos:
        print("NO SALIÓ %s" % x)
    return 1 if avisos else 0


if __name__ == "__main__":
    sys.exit(main())
