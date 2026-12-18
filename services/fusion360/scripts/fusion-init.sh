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
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v Managed /t REG_SZ /d Y /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v Decorated /t REG_SZ /d Y /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v UseTakeFocus /t REG_SZ /d N /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\fusion360.exe\X11 Driver' /v FusionWindowPolicy /t REG_SZ /d Y /f

if compgen -G '/dev/nvidia[0-9]*' > /dev/null; then
  "$WINE_BIN" reg add 'HKCU\Software\Wine\X11 Driver' /v UseEGL /t REG_SZ /d N /f
fi

"$WINE_BIN" reg add 'HKCU\Software\Wine\AppDefaults\msedgewebview2.exe' /v Version /t REG_SZ /d win8 /f
"$WINE_BIN" reg add 'HKCU\Software\Wine\DllOverrides' /v dcomp /t REG_SZ /d '' /f
"$WINE_BIN" reg add 'HKCU\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments' /v '*' /t REG_SZ /d '--no-sandbox --disable-direct-composition' /f

python3 - <<'PY'
import pathlib
import re

source = pathlib.Path('/opt/fusion/config/OpenGL.xml')
base = pathlib.Path('/home/retro/.autodesk_fusion/wineprefixes/default/drive_c/users/retro/AppData')
option = '<graphicsApiOptionId ToolTip="Graphics API" UserName="Graphics API" Value="OpenGL"/>'
for area in ('Local', 'Roaming'):
    path = base / area / 'Autodesk/Neutron Platform/Options/NMachineSpecificOptions.xml'
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(source.read_bytes())
    raw = path.read_bytes()
    encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8'
    text = raw.decode(encoding)
    if 'graphicsApiOptionId' not in text:
        if '<CompatibilityGroup' in text:
            text = re.sub(r'(<CompatibilityGroup[^>]*>)', r'\1\n    ' + option, text, count=1)
        else:
            group = '<CompatibilityGroup SchemaVersion="2" ToolTip="Compatibility" UserName="Compatibility">\n    ' + option + '\n  </CompatibilityGroup>'
            text = text.replace('</OptionGroups>', '  ' + group + '\n</OptionGroups>')
        path.write_text(text, encoding=encoding)
    path.chmod(0o644)
PY

"$WINESERVER" -w
