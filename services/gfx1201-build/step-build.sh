#!/bin/bash
set -u
set +e
mkdir -p /artifacts /stage /src
echo 1000 > /proc/self/oom_score_adj 2>/dev/null || true

record() {
  name=$1; shift
  "$@" > "/artifacts/$name.log" 2>&1
  printf '%s\n' "$?" > "/artifacts/$name.exit"
}

shadow_setup() {
  (
    set -e
    R=/opt/rocm; D=/opt/rocm-repeatable; L=lib/llvm
    so=$(basename "$(readlink -f "$R/$L/lib/libLLVM.so")")
    [ -f "/tmp/llvm-out/$so" ] || { echo "the llvm stage built no $so" >&2; exit 1; }
    mkdir -p "$D/$L/lib"
    for e in "$R"/*; do n=${e##*/}; [ "$n" = lib ] || ln -s "$e" "$D/$n"; done
    for e in "$R/lib"/*; do n=${e##*/}; [ "$n" = llvm ] || ln -s "$e" "$D/lib/$n"; done
    for e in "$R/$L"/*; do n=${e##*/}; [ "$n" = bin ] || [ "$n" = lib ] || ln -s "$e" "$D/$L/$n"; done
    cp -a "$R/$L/bin" "$D/$L/"
    for e in "$R/$L/lib"/*; do
      n=${e##*/}
      if [ "$n" = "$so" ]; then mv "/tmp/llvm-out/$so" "$D/$L/lib/"
      elif [ -L "$e" ] && [ "$(readlink "$e")" = "$so" ]; then ln -s "$so" "$D/$L/lib/$n"
      else ln -s "$e" "$D/$L/lib/$n"; fi
    done
    rm -rf /tmp/llvm-out
  )
}

radiance_configure() {
  cd /src && cmake -S . -B /build -G Ninja \
    -DCMAKE_INSTALL_PREFIX=/opt/radiance \
    -DRAD_WITH_HIP=ON -DRAD_WITH_FFMPEG=ON \
    "-DRAD_GPU_TARGETS=${GPU_TARGETS}" \
    -DCMAKE_HIP_COMPILER=/opt/rocm-repeatable/lib/llvm/bin/clang++ \
    -DCMAKE_HIP_COMPILER_ROCM_ROOT=/opt/rocm \
    -DCMAKE_HIP_FLAGS=--rocm-path=/opt/rocm \
    -DRAD_HIP_VOPD_REPEATABLE=ON
}
radiance_build() { cmake --build /build -j"${JOBS}"; }
radiance_install() {
  DESTDIR=/stage cmake --install /build &&
    mkdir -p /stage/opt/radiance/share/radiance/recipes &&
    cp /src/data/recipes/*.recipe /stage/opt/radiance/share/radiance/recipes/
}

record shadow-setup shadow_setup
if [ "$(cat /artifacts/shadow-setup.exit)" = 0 ]; then
  record configure radiance_configure
  if [ "$(cat /artifacts/configure.exit)" = 0 ]; then
    record build radiance_build
    if [ "$(cat /artifacts/build.exit)" = 0 ]; then
      record install radiance_install
    fi
  fi
fi

{
  echo "source=$(git -C /src rev-parse HEAD)"
  echo "dirty=$(git -C /src status --porcelain | wc -l)"
  echo "gpu_targets=${GPU_TARGETS}"
  echo "jobs=${JOBS}"
  echo "vopd_repeatable=ON (set only after the exact patch was verified and applied in the llvm stage)"
} > /artifacts/source.txt
sha256sum /src/Dockerfile /src/docker/llvm-vopd-pairing.patch /src/docker/llvm-check.sh \
  > /artifacts/source-files.sha256 2>/dev/null
if [ -f /build/CMakeCache.txt ]; then
  cp /build/CMakeCache.txt /artifacts/CMakeCache.txt
  grep -E '^(RAD_WITH_HIP|RAD_GPU_TARGETS|RAD_HIP_VOPD_REPEATABLE|CMAKE_HIP_COMPILER|CMAKE_HIP_COMPILER_ROCM_ROOT|CMAKE_HIP_FLAGS|CMAKE_INSTALL_PREFIX):' \
    /build/CMakeCache.txt > /artifacts/configure-proof.txt
else
  echo 'no /build/CMakeCache.txt' > /artifacts/configure-proof.txt
fi
{
  cmake --version
  ninja --version
  g++-14 --version
  /opt/rocm/lib/llvm/bin/clang++ --version
  /opt/rocm-repeatable/lib/llvm/bin/clang++ --version
} > /artifacts/toolchain.txt 2>&1
if [ -f /opt/rocm/.info/version ]; then cat /opt/rocm/.info/version > /artifacts/rocm-version.txt; fi
find /build -type f \( -name '*.hip.o' -o -name '*.so' -o -name '*.a' \) > /artifacts/artifact-inventory.txt 2>/dev/null
exit 0
