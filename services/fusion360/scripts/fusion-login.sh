#!/usr/bin/env bash
set -Eeuo pipefail

WINE_BIN=/opt/wine-fusion/bin/wine
PREFIX=/home/retro/.autodesk_fusion/wineprefixes/default

[[ $# = 1 && $1 = adskidmgr:* ]] || exit 2

exe=$(find "$PREFIX/drive_c" -type f -name AdskIdentityManager.exe -printf '%T@ %p\n' | sort -rn | head -1 | cut -d' ' -f2-)
test -n "$exe"

export WINEPREFIX=$PREFIX WINEDEBUG=-all LANG=C.UTF-8 LC_ALL=C.UTF-8
cd "$(dirname "$exe")"
exec "$WINE_BIN" "$exe" "$1" >/dev/null 2>&1
