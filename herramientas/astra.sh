#!/bin/bash
# Pide UNA revisión a Astra gastando lo menos posible del cupo de ChatGPT (lo comparten todos los chats y Codex).
# uso: herramientas/astra.sh <pedido.md> <respuesta.md> [carpeta base..rama]...
#   ej.: herramientas/astra.sh docs/pedido.md /tmp/r.md ~/Documents/finauto-tarea-200 main..HEAD
# Con PRUEBA=1 arma el pedido y dice cuánto pesa, sin mandarlo.
# Por qué ahorra: los cambios van adentro del pedido, así no recorre el repo archivo por archivo (cada paso vuelve a
# mandar todo lo anterior), y piensa en nivel medio. Para algo realmente difícil: NIVEL=high.
set -euo pipefail
[ $# -ge 2 ] || { sed -n 2,7p "$0"; exit 1; }
pedido=$1; respuesta=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); shift 2
aparte=$(mktemp -d); trap 'rm -rf "$aparte"' EXIT
{
  cat "$pedido"
  echo; echo 'Todo lo que hace falta está abajo. No recorras el repo ni corras comandos: si te falta algo, decí qué.'
  while [ $# -ge 2 ]; do
    echo; echo "=== Cambios de $(basename "$1") ($2) ==="
    git -C "$1" diff -U12 "$2" -- . ':!*.md' ':!*.svg' ':!*.lock'
    shift 2
  done
} > "$aparte/pedido.md"
echo "Pedido: $(( $(wc -c < "$aparte/pedido.md") / 3500 )) mil tokens, más o menos."
[ -z "${PRUEBA:-}" ] || exit 0
cd "$aparte"
/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex exec -m gpt-6.3-astra -c "model_reasoning_effort=\"${NIVEL:-medium}\"" \
  --skip-git-repo-check -s read-only -o "$respuesta" - < pedido.md > "$aparte/registro.log" 2>&1 || { grep -m1 ERROR "$aparte/registro.log"; exit 1; }
grep -A1 '^tokens used' "$aparte/registro.log" | tail -1 | sed 's/^/Gastó (tokens): /'
