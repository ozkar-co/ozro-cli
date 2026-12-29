#!/usr/bin/env bash
# Prepara Linux para jugar OzRo: Wine, libs 32-bit, prefix propio y Setup.exe.
# Uso: ./setup.sh
# Se puede volver a correr para cambiar resolución u otras opciones gráficas.
set -euo pipefail

CLIENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${OZRO_WINEPREFIX:-${XDG_DATA_HOME:-$HOME/.local/share}/ozro/wine}"
STAMP="$PREFIX/.ozro-setup-done"

log() { printf '%s\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

need_file() {
  [[ -e "$CLIENT_DIR/$1" ]] || die "falta $1 en $CLIENT_DIR"
}

have_cmd() { command -v "$1" >/dev/null 2>&1; }

is_debian() { have_cmd apt-get && have_cmd dpkg; }

pkg_installed() {
  dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q 'install ok installed'
}

wine_lib_dir() {
  local wine_bin lib
  wine_bin="$(readlink -f "$(command -v wine)")"
  for lib in \
    "$(dirname "$wine_bin")/../lib/wine" \
    /usr/lib/wine \
    /usr/lib/i386-linux-gnu/wine \
    /usr/lib/x86_64-linux-gnu/wine \
    /opt/wine-stable/lib/wine \
    /opt/wine-devel/lib/wine \
    /opt/wine-staging/lib/wine
  do
    if [[ -d "$lib" ]]; then
      printf '%s\n' "$(readlink -f "$lib")"
      return 0
    fi
  done
  return 1
}

# Wine "viejo" (paquetes de distro) usa libs i386 del sistema.
# WineHQ reciente (new wow64) corre el exe 32-bit con OpenGL 64-bit.
wine_needs_host_i386() {
  local lib
  lib="$(wine_lib_dir)" || return 0
  [[ -d "$lib/i386-unix" ]]
}

host_has_i386_gl() {
  local d
  for d in /usr/lib/i386-linux-gnu /lib/i386-linux-gnu /usr/lib32; do
    [[ -e "$d/libGL.so.1" ]] && return 0
  done
  return 1
}

missing_packages() {
  local pkgs=()
  if ! have_cmd wine; then
    pkgs+=(wine)
  fi
  if is_debian; then
    if ! dpkg --print-foreign-architectures | grep -qx i386; then
      pkgs+=(i386-arch)
    fi
    if have_cmd wine && wine_needs_host_i386; then
      pkg_installed wine32:i386 || pkg_installed wine32 || pkgs+=(wine32:i386)
      host_has_i386_gl || pkgs+=(libgl1:i386 libgl1-mesa-dri:i386 libegl1:i386)
    elif ! have_cmd wine; then
      pkgs+=(wine32:i386 libgl1:i386 libgl1-mesa-dri:i386 libegl1:i386)
    fi
  fi
  printf '%s\n' "${pkgs[@]+"${pkgs[@]}"}"
}

install_packages() {
  local pkgs=("$@")
  local apt_pkgs=()
  local p
  is_debian || die "faltan dependencias y este sistema no usa apt. Instalá Wine y OpenGL 32-bit, después volvé a correr ./setup.sh"

  for p in "${pkgs[@]}"; do
    [[ "$p" == "i386-arch" ]] && continue
    apt_pkgs+=("$p")
  done

  log "Faltan componentes para ver el juego en Linux:"
  printf '  - %s\n' "${pkgs[@]}"
  log
  log "Hace falta instalarlos con apt (pide sudo)."

  if [[ "$(id -u)" -eq 0 ]]; then
    dpkg --add-architecture i386
    apt-get update
    apt-get install -y "${apt_pkgs[@]}"
  elif have_cmd sudo; then
    sudo dpkg --add-architecture i386
    sudo apt-get update
    sudo apt-get install -y "${apt_pkgs[@]}"
  else
    die "no hay sudo. Corré como root: dpkg --add-architecture i386 && apt-get update && apt-get install -y ${apt_pkgs[*]}"
  fi
}

ensure_deps() {
  local missing=()
  mapfile -t missing < <(missing_packages)
  if [[ ${#missing[@]} -eq 0 || -z "${missing[0]:-}" ]]; then
    have_cmd wine || die "no está wine en el PATH"
    return 0
  fi
  install_packages "${missing[@]}"
  hash -r
  have_cmd wine || die "Wine sigue sin estar disponible después de instalar"
  if wine_needs_host_i386 && ! host_has_i386_gl; then
    die "Wine necesita OpenGL 32-bit (libgl1:i386 / libgl1-mesa-dri:i386) y todavía no está"
  fi
}

wine_env() {
  export WINEPREFIX="$PREFIX"
  export WINEDEBUG="${WINEDEBUG:--all}"
  export WINEDLLOVERRIDES="mscoree,mshtml="
}

init_prefix() {
  mkdir -p "$(dirname "$PREFIX")"
  wine_env
  if [[ ! -f "$PREFIX/system.reg" ]]; then
    log "Creando prefix de Wine en $PREFIX"
    wineboot -u
  fi
}

configure_prefix() {
  local ragpath
  wine_env
  ragpath="$(winepath -w "$CLIENT_DIR")"
  wine reg add 'HKCU\Software\Gravity\RagnarokOnline' /v RagPath /t REG_SZ /d "$ragpath" /f >/dev/null
  # Linux usa DirectDraw de Wine. Los DLL de dgVoodoo quedan para Windows.
  wine reg add 'HKCU\Software\Wine\DllOverrides' /v ddraw /t REG_SZ /d builtin /f >/dev/null
  wine reg add 'HKCU\Software\Wine\DllOverrides' /v d3dimm /t REG_SZ /d builtin /f >/dev/null
  wine reg add 'HKCU\Software\Wine\DllOverrides' /v d3d8 /t REG_SZ /d builtin /f >/dev/null
  wine reg add 'HKCU\Software\Wine\DllOverrides' /v d3d9 /t REG_SZ /d builtin /f >/dev/null
  # Si un setup anterior dejó DirectDrawRenderer, sacarlo.
  wine reg delete 'HKCU\Software\Wine\Direct3D' /v DirectDrawRenderer /f >/dev/null 2>&1 || true
}

open_setup() {
  if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    die "hace falta una sesión gráfica para abrir Setup.exe"
  fi
  wine_env
  export WINEDLLOVERRIDES="ddraw,d3dimm,d3d8,d3d9=b;mscoree,mshtml="
  log "Abriendo Ragnarok Setup. Elegí resolución y pulsá OK."
  cd "$CLIENT_DIR"
  wine Setup.exe
}

main() {
  need_file OzRo.exe
  need_file Setup.exe
  need_file data.ini
  need_file data.grf

  ensure_deps
  init_prefix
  configure_prefix
  date -Iseconds >"$STAMP"
  open_setup

  log "Listo."
  log "Prefix: $PREFIX"
  log "Para jugar: ./ozro.sh"
  log "Para cambiar resolución: ./setup.sh"
}

main "$@"
