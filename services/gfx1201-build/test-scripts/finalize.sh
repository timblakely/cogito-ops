#!/bin/bash
set -u
set +e
mkdir -p /artifacts
: > /artifacts/gate-failures.txt
fail=0
reject() { printf '%s\n' "$*" >> /artifacts/gate-failures.txt; fail=1; }
need() { [ -s "$1" ] || reject "MISSING_EVIDENCE $1"; }
zero() {
  f=$1
  if [ ! -f "$f" ]; then reject "MISSING_EXIT $f"; return; fi
  v=$(cat "$f")
  case "$v" in
    ''|*[!0-9]*) reject "NON_INTEGER_EXIT $f=$v" ;;
    *) [ "$v" -eq 0 ] || reject "NONZERO_INFRA_EXIT $f=$v" ;;
  esac
}
measured() {
  f=$1
  if [ ! -f "$f" ]; then reject "MISSING_EXIT $f"; return; fi
  case "$(cat "$f")" in ''|*[!0-9]*) reject "NON_INTEGER_EXIT $f" ;; esac
}

for f in ffmpeg-fetch ffmpeg-checksum ffmpeg-extract ffmpeg-configure ffmpeg-make ffmpeg-install ffmpeg-docs; do
  zero "/artifacts/ffmpeg/$f.exit"
done
for f in llvm-fetch llvm-patch-verify llvm-apply llvm-configure llvm-build llvm-export; do
  zero "/artifacts/llvm/$f.exit"
done
for f in shadow-setup configure build install llvm-check; do zero "/artifacts/$f.exit"; done
measured /artifacts/ctest.exit
need /artifacts/ctest-junit.xml
need /artifacts/ctest.log
for f in source.txt source-files.sha256 CMakeCache.txt configure-proof.txt toolchain.txt \
         artifact-inventory.txt llvm-check.log test-exclusions.txt; do need "/artifacts/$f"; done

grep -q 'libr4d_hy4flash' /artifacts/artifact-inventory.txt || reject 'NO_ENGINE_HIP_LIBRARY_IN_INVENTORY'
grep -q '\.hip\.o' /artifacts/artifact-inventory.txt || reject 'NO_DEVICE_OBJECTS_IN_INVENTORY'
grep -q 'RAD_GPU_TARGETS:STRING=gfx1201' /artifacts/configure-proof.txt || reject 'NO_GFX1201_CONFIGURE_PROOF'

OBJDUMP=/opt/rocm/lib/llvm/bin/llvm-objdump
READELF=/opt/rocm/lib/llvm/bin/llvm-readelf
{
  echo 'gfx1201 architecture verification from pinned ROCm LLVM tooling'
  if [ -x "$OBJDUMP" ]; then "$OBJDUMP" --version | head -1; else echo 'llvm-objdump unavailable'; fi
  if [ -x "$READELF" ]; then "$READELF" --version | head -1; else echo 'llvm-readelf unavailable'; fi
} > /artifacts/gfx1201-proof.txt
arch=unproven
if [ -x "$OBJDUMP" ] && [ -s /artifacts/artifact-inventory.txt ]; then
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    head -c4 "$f" | grep -q ELF || continue
    if "$OBJDUMP" --offloading "$f" > /artifacts/object-probe.tmp 2>&1 \
       && grep -qi 'gfx1201' /artifacts/object-probe.tmp; then
      printf 'OBJECT %s\n' "$f" >> /artifacts/gfx1201-proof.txt
      cat /artifacts/object-probe.tmp >> /artifacts/gfx1201-proof.txt
      arch=proven
    fi
    if [ -x "$READELF" ] && "$READELF" --notes "$f" > /artifacts/note-probe.tmp 2>&1 \
       && grep -qi 'gfx1201\|AMDGPU' /artifacts/note-probe.tmp; then
      printf 'NOTES %s\n' "$f" >> /artifacts/gfx1201-proof.txt
      cat /artifacts/note-probe.tmp >> /artifacts/gfx1201-proof.txt
      arch=proven
    fi
  done < /artifacts/artifact-inventory.txt
fi
printf 'architecture_verification=%s\n' "$arch" >> /artifacts/gfx1201-proof.txt
[ "$arch" = proven ] || reject 'ARCHITECTURE_UNPROVEN_NO_GFX1201_CODE_OBJECT'

infra=0
: > /artifacts/summary.txt
for f in /artifacts/*.exit; do
  [ -f "$f" ] || continue
  name=${f##*/}; name=${name%.exit}
  value=$(cat "$f")
  printf '%-24s %s\n' "$name" "$value" >> /artifacts/summary.txt
  case "$name" in ctest|export-gate) ;; *) [ "$value" = 0 ] || infra=1 ;; esac
done
printf '%s\n' "$infra" > /artifacts/infrastructure.exit
ctest_status=$(cat /artifacts/ctest.exit 2>/dev/null || echo 99)
overall=$infra
[ "$ctest_status" = 0 ] || overall=1
[ "$fail" = 0 ] || overall=1
printf '%s\n' "$overall" > /artifacts/overall.exit
printf '%s\n' "$fail" > /artifacts/export-gate.exit

{
  echo 'sha256 of logs, reports, proof files and stage evidence'
  find /artifacts -type f \
    ! -name 'checksums.txt' ! -name 'summary.txt' ! -name 'infrastructure.exit' \
    ! -name 'overall.exit' ! -name 'final.exit' ! -name 'export-gate.exit' \
    ! -name 'object-probe.tmp' ! -name 'note-probe.tmp' \
    -exec sha256sum {} \;
  echo 'sha256 of engine and HIP artifacts'
  if [ -s /artifacts/artifact-inventory.txt ]; then
    while IFS= read -r f; do [ -f "$f" ] && sha256sum "$f"; done < /artifacts/artifact-inventory.txt
  fi
} > /artifacts/checksums.txt 2>/dev/null

{
  echo 'gfx1201 reference build diagnostic'
  echo "export_gate_exit=$(cat /artifacts/export-gate.exit)"
  echo "infrastructure_exit=$(cat /artifacts/infrastructure.exit)"
  echo "ctest_exit=$(cat /artifacts/ctest.exit 2>/dev/null || echo 99)"
  echo "overall_exit=$(cat /artifacts/overall.exit)"
  echo "architecture_verification=$arch"
  echo 'A nonzero ctest_exit is a measured host-test FAILURE, never overall success.'
  echo 'A nonzero export_gate_exit means required evidence was missing or invalid.'
  echo 'Job Complete and buildctl export success say nothing about build or test success.'
} >> /artifacts/summary.txt
rm -f /artifacts/object-probe.tmp /artifacts/note-probe.tmp
exit 0
