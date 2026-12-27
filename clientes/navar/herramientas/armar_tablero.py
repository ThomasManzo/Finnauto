# -*- coding: utf-8 -*-
"""
armar_tablero — rearma el tablero de NAVAR (el de siempre) a partir de la copia en Excel de la Sheet.

POR QUÉ (tarea 52, 07/10/2026)
    El tablero que ve la dirección (`finauto.html`, el de la barra lateral y las solapas Posición,
    A quién pagar, A cobrar, Proyección y Hallazgos) se armaba a mano: bajar la Sheet como Excel,
    correr dos comandos y copiar el resultado a Drive. Por eso quedaba viejo. Ahora:

      1. La Sheet deja sola una copia en Excel en `NAVAR - Datos/Tablero/fuente/` cada vez que importa
         algo nuevo (exportarParaTablero, en el Apps Script del tablero).
      2. El vigilante de la notebook ve la copia nueva (o que cambió el día) y corre ESTE script.
      3. Este script corre los mismos dos pasos de siempre y deja `finauto.html` en
         `NAVAR - Datos/Tablero/`. El link del tablero muestra siempre el último.

    No cambia nada del diseño ni de las cuentas: son los mismos programas (lector/cash_limpio.py y
    finauto.py) que se corrían a mano.

QUÉ NO PUEDE PASAR
    Que una corrida fallida deje el tablero roto o vacío. El nuevo se arma aparte, se controla que
    sea un tablero de verdad (tamaño y contenido), y recién ahí reemplaza al anterior de un saque.
    Si algo falla, queda el de antes (con la banda roja de "viejo" que pone la página a las 48 horas).

USO
    python clientes/navar/herramientas/armar_tablero.py --archivo "<Drive>/Tablero/fuente/NAVAR - Cash Flow ....xlsx"
"""

import os
import sys
import shutil
import argparse
import datetime
import subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))
BASE_REPO = os.path.abspath(os.path.join(AQUI, "..", "..", ".."))
if BASE_REPO not in sys.path:
    sys.path.insert(0, BASE_REPO)
TRABAJO = os.path.join(BASE_REPO, "clientes", "navar", ".run", "tablero")
TAMANO_MINIMO = 100 * 1024        # un tablero de verdad pesa cientos de KB; uno roto, casi nada
LIMITE_EXTRAS = 12 * 60          # segundos: menos de la mitad de lo que el vigilante espera por el tablero
LIMITE_MODULOS = 10 * 60         # los dos juntos quedan por debajo de los 30 minutos del vigilante


def _correr(cmd, entorno=None):
    r = subprocess.run(cmd, cwd=BASE_REPO, env=dict(os.environ, **(entorno or {})), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        ultima = (r.stderr.strip().splitlines() or r.stdout.strip().splitlines() or ["sin detalle"])[-1]
        raise RuntimeError("%s falló: %s" % (os.path.basename(cmd[1]), ultima[:300]))
    return r.stdout


def agregar_extras(contrato, drive, hoy, trabajo):
    """Días reales de cobro y fecha de cada extracto (tarea 165). Si algo falla o tarda, avisa y el tablero sale igual.

    Corre como un programa aparte para poder cortarlo: el vigilante mata todo a los 30 minutos y nos quedaríamos sin
    tablero. Las fotos de Tango ya leídas quedan en .run/fotos: si se corta, la próxima pasada sigue desde ahí.
    """
    import io
    import json
    try:
        r = subprocess.run([sys.executable, os.path.join(BASE_REPO, "lector", "extras_tablero.py"), "--contrato", contrato, "--drive", drive,
                            "--hoy", hoy.isoformat(), "--trabajo", trabajo, "--cache", os.path.join(os.path.dirname(TRABAJO), "fotos")],
                           cwd=BASE_REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=LIMITE_EXTRAS,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        if r.returncode == 0:
            print(r.stdout.strip())
            return
        aviso = (r.stderr.strip().splitlines() or ["sin detalle"])[-1][:300]
    except subprocess.TimeoutExpired:
        aviso = "los días de cobro tardaron más de %d minutos; se siguen calculando en la próxima pasada" % (LIMITE_EXTRAS // 60)
    except OSError as e:
        aviso = str(e)
    print("aviso: %s" % aviso)
    try:                                  # sin el dato de hoy se usa el último guardado, si es de estos días
        from lector import extras_tablero
        with io.open(contrato, encoding="utf-8") as f:
            c = json.load(f)
        extras_tablero.usar_guardada(c, hoy, trabajo)
        with io.open(contrato + ".parte", "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False)
        os.replace(contrato + ".parte", contrato)
    except Exception as e:
        print("aviso: %s" % e)


def modulos(contrato, drive, hoy, trabajo):
    """Lo de la tarea 161 que esté prendido en el perfil del cliente. Devuelve el archivo con los módulos, o "" si no hay.

    Igual que los extras: corre aparte, con límite de tiempo, y si falla el tablero sale sin eso.
    """
    from dashboard.datos import opciones_tablero
    prendidos = [m for m in opciones_tablero("navar").get("modulos") or [] if m != "comparacion"]      # esa la dibuja el tablero solo
    if not prendidos:
        return ""
    salida = os.path.join(trabajo, "modulos.json")
    if os.path.isfile(salida):
        os.remove(salida)
    try:
        r = subprocess.run([sys.executable, os.path.join(AQUI, "modulos_tablero.py"), "--contrato", contrato, "--drive", drive, "--hoy", hoy.isoformat(),
                            "--cache", os.path.join(os.path.dirname(TRABAJO), "fotos"), "--salida", salida, "--modulos", ",".join(prendidos)],
                           cwd=BASE_REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=LIMITE_MODULOS,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        if r.stdout.strip():
            print(r.stdout.strip())
        if r.returncode:
            print("aviso: módulos del tablero: %s" % (r.stderr.strip().splitlines() or ["sin detalle"])[-1][:300])
    except subprocess.TimeoutExpired:
        print("aviso: módulos del tablero: tardaron más de %d minutos; se siguen en la próxima pasada" % (LIMITE_MODULOS // 60))
    except OSError as e:
        print("aviso: módulos del tablero: %s" % e)
    return salida if os.path.isfile(salida) else ""


def dejar_demora(contrato, fuente):
    """Deja en Drive los días de cobro que usa el tablero, para que la planilla corra su cobranza igual (tarea 166).

    Si el tablero se quedó sin el dato, se saca el archivo: la planilla tiene que volver al vencimiento, como él.
    """
    import io
    import json
    ruta = os.path.join(fuente, "demora_cobranza.json")
    try:
        with io.open(contrato, encoding="utf-8") as f:
            demora = json.load(f).get("demora_cobranza")
        if not demora:
            if os.path.isfile(ruta):
                os.remove(ruta)
            return
        texto = json.dumps(demora, sort_keys=True)
        if os.path.isfile(ruta):
            with io.open(ruta, encoding="utf-8") as f:
                if f.read() == texto:
                    return                # sin cambios: no se vuelve a subir en cada pasada
        os.makedirs(fuente, exist_ok=True)
        with io.open(ruta + ".parte", "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(ruta + ".parte", ruta)
    except (OSError, ValueError) as e:
        print("aviso: días de cobro para la planilla: %s" % e)


def armar(archivo, destino, hoy, trabajo=TRABAJO):
    """Arma el tablero en `trabajo` y, si está bien, lo deja en `destino` (la carpeta Tablero)."""
    if not os.path.isfile(archivo):
        raise RuntimeError("no encuentro la copia de la Sheet: %s" % archivo)
    os.makedirs(trabajo, exist_ok=True)
    contrato = os.path.join(trabajo, "contrato.json")
    salidas = os.path.join(trabajo, "salidas")
    if os.path.isdir(salidas):
        shutil.rmtree(salidas)
    _correr([sys.executable, os.path.join(BASE_REPO, "lector", "cash_limpio.py"), "--archivo", archivo,
             "--cliente", "navar", "--hoy", hoy.isoformat(), "--salida", contrato])
    agregar_extras(contrato, os.path.dirname(os.path.abspath(destino)), hoy, trabajo)
    dejar_demora(contrato, os.path.join(destino, "fuente"))
    _correr([sys.executable, os.path.join(BASE_REPO, "finauto.py"), "--contrato", contrato,
             "--cliente", "navar", "--salidas", salidas, "--sin-memoria"],
            # Una proyección por día (tarea 161). En Drive y no en la notebook: si se cambia la máquina, la historia queda.
            {"FINAUTO_PROYECCIONES": os.path.join(destino, "fuente", "proyecciones"),
             "FINAUTO_MODULOS": modulos(contrato, os.path.dirname(os.path.abspath(destino)), hoy, trabajo)})
    nuevo = os.path.join(salidas, "finauto.html")
    if not os.path.isfile(nuevo) or os.path.getsize(nuevo) < TAMANO_MINIMO:
        raise RuntimeError("el tablero nuevo salió vacío o incompleto; queda el anterior")
    with open(nuevo, encoding="utf-8") as f:
        html = f.read()
    if "NAVAR" not in html or "</html>" not in html:
        raise RuntimeError("el tablero nuevo no parece un tablero de NAVAR; queda el anterior")
    # Se copia al lado con otro nombre y se reemplaza de un saque: nadie ve un archivo a medias.
    os.makedirs(destino, exist_ok=True)
    final = os.path.join(destino, "finauto.html")
    temporal = final + ".parte"
    shutil.copyfile(nuevo, temporal)
    os.replace(temporal, final)
    return final


def main(argv=None):
    ap = argparse.ArgumentParser(description="Rearma el tablero de NAVAR con la copia en Excel de la Sheet")
    ap.add_argument("--archivo", required=True, help="la copia en Excel de la Sheet")
    ap.add_argument("--destino", default=None, help="carpeta Tablero (default: la que contiene a fuente/)")
    ap.add_argument("--hoy", default=datetime.date.today().isoformat())
    a = ap.parse_args(argv)
    destino = a.destino or os.path.dirname(os.path.dirname(os.path.abspath(a.archivo)))
    final = armar(a.archivo, destino, datetime.date.fromisoformat(a.hoy))
    print("tablero rearmado: %s (%d KB)" % (final, os.path.getsize(final) // 1024))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError) as e:
        sys.exit("No se rearmó el tablero: %s" % e)
