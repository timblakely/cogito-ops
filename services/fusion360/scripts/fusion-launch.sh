#!/usr/bin/env bash
set -Eeuo pipefail

WINE_BIN=/opt/wine-fusion/bin/wine
PREFIX=/home/retro/.autodesk_fusion/wineprefixes/default

export WINEPREFIX=$PREFIX WINEDEBUG=-all WINEARCH=win64 LANG=C.UTF-8 LC_ALL=C.UTF-8
export FUSION_WINE_BIN=$WINE_BIN
export WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--no-sandbox
export QTWEBENGINE_DISABLE_SANDBOX=1
unset QTWEBENGINE_CHROMIUM_FLAGS

python3 - <<'PY'
import ctypes
import ctypes.util
import time

x = ctypes.CDLL(ctypes.util.find_library('X11') or 'libX11.so.6')
x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultScreen.restype = ctypes.c_int
x.XDefaultScreen.argtypes = [ctypes.c_void_p]
x.XInternAtom.restype = ctypes.c_ulong
x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x.XGetSelectionOwner.restype = ctypes.c_ulong
x.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XCloseDisplay.argtypes = [ctypes.c_void_p]

display = x.XOpenDisplay(None)
if not display:
    raise SystemExit('No X display')
screen = x.XDefaultScreen(display)
atom = x.XInternAtom(display, f'WM_S{screen}'.encode(), 0)
deadline = time.monotonic() + 60
while not x.XGetSelectionOwner(display, atom):
    if time.monotonic() >= deadline:
        x.XCloseDisplay(display)
        raise SystemExit('No X window manager after 60 seconds')
    time.sleep(0.25)
x.XCloseDisplay(display)
PY

xfconf-query -c xfwm4 -p /general/vblank_mode -n -t string -s off || true
xfconf-query -c xfwm4 -p /general/use_compositing -n -t bool -s true || true
xfconf-query -c xfwm4 -p /general/box_move -n -t bool -s true || true
xfconf-query -c xfwm4 -p /general/box_resize -n -t bool -s true || true

if compgen -G '/dev/nvidia[0-9]*' > /dev/null; then
  unset MESA_LOADER_DRIVER_OVERRIDE GALLIUM_DRIVER LIBGL_ALWAYS_SOFTWARE LIBGL_KOPPER_DRI2
  export __GLX_VENDOR_LIBRARY_NAME=nvidia
  export WINE_D3D_CONFIG=renderer=vulkan
fi

find_fusion() {
  find "$PREFIX/drive_c" -type f -name Fusion360.exe -printf '%T@ %p\n' | sort -rn | head -1 | cut -d' ' -f2-
}

exe=$(find_fusion)
if [[ -z "$exe" ]]; then
  installer="$PREFIX/drive_c/users/retro/Downloads/FusionClientInstaller.exe"
  mkdir -p "$(dirname "$installer")"
  if [[ ! -s "$installer" ]]; then
    curl --fail --location --retry 3 --connect-timeout 20 \
      'https://dl.appstreaming.autodesk.com/production/installers/Fusion%20Client%20Downloader.exe' \
      -o "$installer.part"
    mv "$installer.part" "$installer"
  fi
  zenity --progress --pulsate --no-cancel --auto-close \
    --title='Autodesk Fusion 360' \
    --text='Installing Autodesk Fusion 360 (~2 minutes)...' >/dev/null 2>&1 &
  dialog=$!
  "$WINE_BIN" 'C:\users\retro\Downloads\FusionClientInstaller.exe' --quiet || true
  kill "$dialog" 2>/dev/null || true
  wait "$dialog" 2>/dev/null || true
  exe=$(find_fusion)
fi

test -n "$exe"
cd "$(dirname "$exe")"
exec "$WINE_BIN" "$exe"
