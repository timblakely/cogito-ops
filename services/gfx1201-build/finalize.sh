#!/bin/bash
set -u
set +e
mkdir -p /artifacts

infra=0
: > /artifacts/summary.txt
for f in /artifacts/*.exit; do
  [ -f "$f" ] || continue
  name=${f##*/}; name=${name%.exit}
  value=$(cat "$f")
  printf '%-24s %s\n' "$name" "$value" >> /artifacts/summary.txt
  case "$name" in
    ctest|ctest-junit|overall|infrastructure|final) ;;
    *) [ "$value" = 0 ] || infra=1 ;;
  esac
done
printf '%s\n' "$infra" > /artifacts/infrastructure.exit
ctest_status=$(cat /artifacts/ctest.exit 2>/dev/null || echo 99)
overall=$infra
[ "$ctest_status" = 0 ] || overall=1
printf '%s\n' "$overall" > /artifacts/overall.exit

{
  echo 'sha256 of logs, reports and proof files'
  find /artifacts -maxdepth 1 -type f \
    ! -name 'checksums.txt' ! -name 'summary.txt' ! -name 'infrastructure.exit' \
    ! -name 'overall.exit' ! -name 'final.exit' ! -name '*.tmp' \
    -exec sha256sum {} \;
  echo 'sha256 of engine and HIP artifacts'
  if [ -f /artifacts/artifact-inventory.txt ]; then
    while IFS= read -r f; do [ -f "$f" ] && sha256sum "$f"; done < /artifacts/artifact-inventory.txt
  fi
} > /artifacts/checksums.txt 2>/dev/null

{
  echo 'gfx1201 reference build diagnostic'
  echo "infrastructure_exit=$(cat /artifacts/infrastructure.exit)"
  echo "ctest_exit=$(cat /artifacts/ctest.exit 2>/dev/null || echo 99)"
  echo "overall_exit=$(cat /artifacts/overall.exit)"
  echo 'A nonzero overall_exit is a measured result, not a converted success.'
} >> /artifacts/summary.txt
exit 0
