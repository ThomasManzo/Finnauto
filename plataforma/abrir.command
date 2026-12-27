#!/bin/bash
# Se usa la instalación de esta carpeta: no depende de dónde se hizo doble clic.
cd "$(dirname "$0")" || exit 1
export FINAUTO_DEBUG=1
PYTHON=".venv/bin/python"
fallar() {
  echo "$1"
  read -r -p "Apretá Enter para cerrar. "
  exit 1
}
[ -x "$PYTHON" ] || fallar "Falta el entorno .venv de esta carpeta. Revisá la instalación del LEEME."
"$PYTHON" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",8000)); s.close()' 2>/dev/null || fallar "El puerto 8000 está ocupado. Cerrá el servidor anterior antes de abrir otro."
"$PYTHON" manage.py migrate --check || fallar "No se pudo abrir: puede haber migraciones pendientes o faltar conexión a la base. No se aplicó ningún cambio."
# El navegador espera unos segundos para que el servidor llegue a arrancar.
(sleep 2; open "http://127.0.0.1:8000/") &
"$PYTHON" manage.py runserver 127.0.0.1:8000 --noreload
