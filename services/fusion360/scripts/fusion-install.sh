#!/usr/bin/env bash
set -Eeuo pipefail

WINE_BIN=/opt/wine-fusion/bin/wine
WINESERVER=/opt/wine-fusion/bin/wineserver
WINEPREFIX=/home/retro/.autodesk_fusion/wineprefixes/default
DOWNLOADS=/home/retro/.autodesk_fusion/downloads
SEED_DIR=/opt/fusion-seed
WEBVIEW_INSTALLER_URL=https://go.microsoft.com/fwlink/?linkid=2124701
WINETRICKS_BIN=/usr/local/bin/winetricks

export WINEPREFIX WINEDEBUG=-all WINEDLLOVERRIDES=
export WINE=$WINE_BIN
export WINESERVER=$WINESERVER

mkdir -p "$WINEPREFIX" "$DOWNLOADS" "$SEED_DIR" "$HOME/.cache"

fetch() {
  local url=$1 dest=$2 attempt code
  for attempt in 1 2 3; do
    code=0
    curl --fail --location --retry 3 --connect-timeout 20 --speed-limit 1024 --speed-time 60 "$url" -o "$dest.part" || code=$?
    if (( code == 0 )) && [[ -s "$dest.part" ]] && [[ $(head -c 2 "$dest.part") = MZ ]]; then
      mv "$dest.part" "$dest"
      return 0
    fi
    rm -f "$dest.part"
  done
  return 1
}

cleanup() {
  "$WINESERVER" -k >/dev/null 2>&1 || true
}
trap cleanup EXIT

"$WINE_BIN" --version
export WINEDLLOVERRIDES=mscoree,mshtml=
timeout --kill-after=10s 180s "$WINE_BIN" wineboot --init || true
timeout --kill-after=10s 180s "$WINESERVER" -w || true
export WINEDLLOVERRIDES=
"$WINESERVER" -k >/dev/null 2>&1 || true
timeout --kill-after=10s 60s "$WINESERVER" -w >/dev/null 2>&1 || true
test -s "$WINEPREFIX/system.reg"
test -L "$WINEPREFIX/dosdevices/c:"
test -L "$WINEPREFIX/dosdevices/z:"

for verb in atmlib gdiplus corefonts cjkfonts dotnet20 dotnet48 msxml4 msxml6 vcrun2022 fontsmooth=rgb winhttp win10; do
  echo "winetricks: $verb"
  timeout --kill-after=30s 600s "$WINETRICKS_BIN" -q "$verb" || true
  "$WINESERVER" -k >/dev/null 2>&1 || true
  timeout --kill-after=10s 60s "$WINESERVER" -w >/dev/null 2>&1 || true
done

for setting in adpclientservice.exe:native AdCefWebBrowser.exe:builtin msvcp140:native mfc140u:native bcp47langs:; do
  "$WINE_BIN" reg add 'HKCU\Software\Wine\DllOverrides' /v "${setting%%:*}" /t REG_SZ /d "${setting#*:}" /f
done

x11_key='HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver'
"$WINE_BIN" reg add "$x11_key" /f
"$WINE_BIN" reg add "$x11_key" /v Managed /t REG_SZ /d N /f
"$WINE_BIN" reg add "$x11_key" /v Decorated /t REG_SZ /d Y /f
"$WINE_BIN" reg add "$x11_key" /v UseTakeFocus /t REG_SZ /d N /f

fetch "$WEBVIEW_INSTALLER_URL" "$DOWNLOADS/WebView2.exe"
win_downloads="$WINEPREFIX/drive_c/users/retro/Downloads"
mkdir -p "$win_downloads"
cp "$DOWNLOADS/WebView2.exe" "$win_downloads/WebView2.exe"
cd "$win_downloads"
"$WINE_BIN" 'C:\users\retro\Downloads\WebView2.exe' /silent /install || true
"$WINESERVER" -k >/dev/null 2>&1 || true
timeout --kill-after=10s 60s "$WINESERVER" -w >/dev/null 2>&1 || true

for area in Local Roaming; do
  options_dir="$WINEPREFIX/drive_c/users/retro/AppData/$area/Autodesk/Neutron Platform/Options"
  mkdir -p "$options_dir"
  cp /opt/fusion/config/OpenGL.xml "$options_dir/NMachineSpecificOptions.xml"
done

rm -f "$DOWNLOADS"/*.exe "$DOWNLOADS"/*.part "$win_downloads"/*.exe
rm -rf "$HOME/.cache/mesa_shader_cache"

test -s "$WINEPREFIX/system.reg"
tar -C /home/retro -czf "$SEED_DIR/prefix.tar.gz" .autodesk_fusion/wineprefixes/default
sha256sum "$SEED_DIR/prefix.tar.gz" | cut -d' ' -f1 > "$SEED_DIR/prefix.tar.gz.sha256"
chmod 0644 "$SEED_DIR/prefix.tar.gz" "$SEED_DIR/prefix.tar.gz.sha256"
