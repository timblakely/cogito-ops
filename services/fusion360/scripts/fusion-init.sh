#!/usr/bin/env bash
set -Eeuo pipefail

WINE_BIN=/opt/wine-fusion/bin/wine
WINESERVER=/opt/wine-fusion/bin/wineserver
PREFIX=/home/retro/.autodesk_fusion/wineprefixes/default
SEED=/opt/fusion-seed/prefix.tar.gz
CHECKSUM=$SEED.sha256
APPS=/home/retro/.local/share/applications
staging=

export WINEPREFIX=$PREFIX WINEDEBUG=-all LANG=C.UTF-8 LC_ALL=C.UTF-8

cleanup() {
  [[ -z "$staging" ]] || rm -rf "$staging"
}
trap cleanup EXIT

install_seed() {
  local expected
  if [[ -s "$PREFIX/system.reg" ]]; then
    return 0
  fi
  if [[ -e /home/retro/.autodesk_fusion ]]; then
    echo 'Existing Fusion directory is incomplete; refusing to replace it' >&2
    return 1
  fi
  expected=$(cut -d' ' -f1 < "$CHECKSUM")
  staging=$(mktemp -d /home/retro/.fusion-seed.XXXXXX)
  [[ $(sha256sum "$SEED" | cut -d' ' -f1) = "$expected" ]]
  tar -xzf "$SEED" -C "$staging"
  test -s "$staging/.autodesk_fusion/wineprefixes/default/system.reg"
  mv "$staging/.autodesk_fusion" /home/retro/.autodesk_fusion
  rm -rf "$staging"
  staging=
}

install_seed

mkdir -p "$APPS" /home/retro/Desktop /home/retro/.config/autostart
cp -f /etc/skel/Desktop/fusion360.desktop /home/retro/Desktop/fusion360.desktop
cp -f /etc/xdg/autostart/fusion360.desktop /home/retro/.config/autostart/fusion360.desktop

cat > "$APPS/fusion-adskidmgr.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Fusion Autodesk Login
Exec=/opt/fusion/bin/fusion-login.sh %u
Terminal=false
NoDisplay=true
MimeType=x-scheme-handler/adskidmgr;
DESKTOP
update-desktop-database "$APPS" >/dev/null 2>&1 || true
xdg-mime default fusion-adskidmgr.desktop x-scheme-handler/adskidmgr >/dev/null 2>&1 || true
gio mime x-scheme-handler/adskidmgr fusion-adskidmgr.desktop >/dev/null 2>&1 || true
xdg-settings set default-web-browser firefox.desktop >/dev/null 2>&1 || true
xdg-mime default firefox.desktop x-scheme-handler/http x-scheme-handler/https >/dev/null 2>&1 || true

"$WINE_BIN" reg add 'HKCU\Software\Wine\X11 Driver' /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\X11 Driver' /v FusionWindowPolicy /t REG_SZ /d Y /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\X11 Driver' /v UnmanageOwnedWindows /t REG_SZ /d N /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\X11 Driver' /v UseEGL /t REG_SZ /d Y /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v Managed /t REG_SZ /d N /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v Decorated /t REG_SZ /d Y /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v UseTakeFocus /t REG_SZ /d N /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v FusionWindowPolicy /t REG_SZ /d Y /f

if compgen -G '/dev/nvidia[0-9]*' > /dev/null; then
  "$WINE_BIN" reg add 'HKCU\Software\Wine\X11 Driver' /v UseEGL /t REG_SZ /d N /f
fi

"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\msedgewebview2.exe' /v Version /t REG_SZ /d win8 /f

"$WINESERVER" -w
