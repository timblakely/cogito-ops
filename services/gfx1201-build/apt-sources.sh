#!/bin/sh
set -eu
rm -f /etc/apt/sources.list
find /etc/apt/sources.list.d -maxdepth 1 -type f \( -name '*.list' -o -name '*.sources' \) -exec sh -c '
  for f do
    if grep -q "ubuntu.com" "$f" 2>/dev/null; then rm -f "$f"; fi
  done
' _ {} +
printf 'Acquire::ForceIPv4 "true";\n' > /etc/apt/apt.conf.d/99force-ipv4
printf '%s\n' \
  'Types: deb' \
  'URIs: http://mirrors.edge.kernel.org/ubuntu/' \
  'Suites: noble noble-updates' \
  'Components: main universe' \
  'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg' \
  > /etc/apt/sources.list.d/ubuntu.sources
