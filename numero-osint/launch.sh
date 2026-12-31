#!/usr/bin/env bash
# Abre Numero OSINT en modo interactivo dentro de una terminal gráfica.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if command -v qterminal >/dev/null 2>&1; then
  exec qterminal -w "$DIR" -e "$DIR/numero-osint" --interactive
elif command -v x-terminal-emulator >/dev/null 2>&1; then
  exec x-terminal-emulator -e "$DIR/numero-osint" --interactive
elif command -v gnome-terminal >/dev/null 2>&1; then
  exec gnome-terminal -- bash -lc "cd '$DIR' && ./numero-osint --interactive; exec bash"
elif command -v xterm >/dev/null 2>&1; then
  exec xterm -e "cd '$DIR' && ./numero-osint --interactive"
else
  echo "No se encontró una terminal gráfica; ejecuta: $DIR/numero-osint --interactive" >&2
  exit 1
fi
