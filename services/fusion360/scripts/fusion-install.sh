#!/usr/bin/env bash
set -Eeuo pipefail

WINE_BIN=/opt/wine-fusion/bin/wine
WINESERVER=/opt/wine-fusion/bin/wineserver
WINEPREFIX=/home/retro/.autodesk_fusion/wineprefixes/default
DOWNLOADS=/home/retro/.autodesk_fusion/downloads
SEED_DIR=/opt/fusion-seed
FUSION_INSTALLER_URL=https://dl.appstreaming.autodesk.com/production/installers/Fusion%20Admin%20Install.exe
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

latest_exe() {
  local name=$1
  find "$WINEPREFIX/drive_c" -type f -name "$name" -printf '%T@ %p\n' | sort -rn | head -1 | cut -d' ' -f2-
}

cleanup() {
  "$WINESERVER" -k >/dev/null 2>&1 || true
}
trap cleanup EXIT

"$WINE_BIN" --version
"$WINE_BIN" wineboot --init
timeout --kill-after=10s 180s "$WINESERVER" -w
test -s "$WINEPREFIX/system.reg"
test -L "$WINEPREFIX/dosdevices/c:"
test -L "$WINEPREFIX/dosdevices/z:"

"$WINETRICKS_BIN" -q atmlib gdiplus corefonts cjkfonts dotnet20 dotnet48 msxml4 msxml6 vcrun2022 fontsmooth=rgb winhttp win10

for setting in adpclientservice.exe:native AdCefWebBrowser.exe:builtin msvcp140:native mfc140u:native bcp47langs:; do
  "$WINE_BIN" reg add 'HKCU\Software\Wine\DllOverrides' /v "${setting%%:*}" /t REG_SZ /d "${setting#*:}" /f
done

x11_key='HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver'
"$WINE_BIN" reg add "$x11_key" /f
"$WINE_BIN" reg add "$x11_key" /v Managed /t REG_SZ /d N /f
"$WINE_BIN" reg add "$x11_key" /v Decorated /t REG_SZ /d Y /f
"$WINE_BIN" reg add "$x11_key" /v UseTakeFocus /t REG_SZ /d N /f

fetch "$WEBVIEW_INSTALLER_URL" "$DOWNLOADS/WebView2.exe"
"$WINE_BIN" "${DOWNLOADS}/WebView2.exe" /silent /install || true
"$WINESERVER" -k >/dev/null 2>&1 || true
timeout --kill-after=10s 60s "$WINESERVER" -w >/dev/null 2>&1 || true

fetch "$FUSION_INSTALLER_URL" "$DOWNLOADS/FusionClientInstaller.exe"

for pass in 1 2; do
  timeout --kill-after=30s 900s "$WINE_BIN" "${DOWNLOADS}/FusionClientInstaller.exe" --quiet || true
  "$WINESERVER" -k >/dev/null 2>&1 || true
  timeout --kill-after=10s 60s "$WINESERVER" -w >/dev/null 2>&1 || true
done

fusion_exe=$(latest_exe Fusion360.exe)
identity_exe=$(latest_exe AdskIdentityManager.exe)
test -n "$fusion_exe"
test -n "$identity_exe"
test -s "$fusion_exe"
test -s "$identity_exe"

for area in Local Roaming; do
  options_dir="$WINEPREFIX/drive_c/users/retro/AppData/$area/Autodesk/Neutron Platform/Options"
  mkdir -p "$options_dir"
  cp /opt/fusion/config/OpenGL.xml "$options_dir/NMachineSpecificOptions.xml"
done

rm -f "$DOWNLOADS"/*.exe "$DOWNLOADS"/*.part
rm -rf "$HOME/.cache/mesa_shader_cache"

tar -C /home/retro -czf "$SEED_DIR/prefix.tar.gz" .autodesk_fusion/wineprefixes/default
sha256sum "$SEED_DIR/prefix.tar.gz" | cut -d' ' -f1 > "$SEED_DIR/prefix.tar.gz.sha256"
chmod 0644 "$SEED_DIR/prefix.tar.gz" "$SEED_DIR/prefix.tar.gz.sha256"

echo "$fusion_exe"
echo "$identity_exe"
