#!/usr/bin/env bash
# Arranca OzRo en Linux. Si falta el prefix, corre setup.sh primero.
# La resolución se cambia con ./setup.sh
# Uso: ./ozro.sh
set -euo pipefail

CLIENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${OZRO_WINEPREFIX:-${XDG_DATA_HOME:-$HOME/.local/share}/ozro/wine}"

die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

[[ -x "$CLIENT_DIR/setup.sh" ]] || die "falta setup.sh junto a ozro.sh"
[[ -f "$CLIENT_DIR/OzRo.exe" ]] || die "falta OzRo.exe en $CLIENT_DIR"

if [[ ! -f "$PREFIX/.ozro-setup-done" || ! -f "$PREFIX/system.reg" ]]; then
  "$CLIENT_DIR/setup.sh"
fi

command -v wine >/dev/null 2>&1 || die "no está wine en el PATH. Corré ./setup.sh"

export WINEPREFIX="$PREFIX"
export WINEDEBUG="${WINEDEBUG:--all}"
# builtin = DirectDraw/D3D de Wine. dgVoodoo queda en la carpeta para Windows.
export WINEDLLOVERRIDES="ddraw,d3dimm,d3d8,d3d9=b;mscoree,mshtml="

cd "$CLIENT_DIR"
exec wine OzRo.exe "$@"
