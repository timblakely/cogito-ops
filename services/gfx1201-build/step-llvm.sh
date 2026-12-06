#!/bin/bash
set -u
set +e
mkdir -p /artifacts /out
echo 1000 > /proc/self/oom_score_adj 2>/dev/null || true
L=/opt/rocm/lib/llvm
S=/opt/rocm/lib/rocm_sysdeps
PATCH_SHA=e31a868975ffb21e30a394c8da0934f1440993c9214c9150be1db0696af31ce9

record() {
  name=$1; shift
  "$@" > "/artifacts/$name.log" 2>&1
  printf '%s\n' "$?" > "/artifacts/$name.exit"
}

rev=$("$L/bin/clang" --version | sed -n 's|.*ROCm/llvm-project.git \([0-9a-f]\{40\}\).*|\1|p')
printf '%s\n' "$rev" > /artifacts/llvm-clang-revision.txt
if [ -z "$rev" ]; then
  printf 'llvm: no ROCm/llvm-project commit in %s\n' "$("$L/bin/clang" --version | head -1)" > /artifacts/llvm-gate.log
  echo 1 > /artifacts/llvm-gate.exit
  exit 0
fi

llvm_fetch() {
  git init -q /llvm-project || return 1
  cd /llvm-project || return 1
  git remote add origin https://github.com/ROCm/llvm-project.git || return 1
  git sparse-checkout set --no-cone '/*' '!/*/' /cmake/ /libc/ /llvm/ /third-party/ \
    '!/llvm/test/' '!/llvm/unittests/' '!/llvm/docs/' '!/llvm/benchmarks/' || return 1
  git fetch -q --depth 1 --filter=blob:none origin "$rev" || return 1
  git checkout -q FETCH_HEAD || return 1
}
llvm_patch_verify() {
  actual=$(sha256sum /tmp/llvm-vopd-pairing.patch | cut -d' ' -f1)
  printf 'expected=%s\nactual=%s\n' "$PATCH_SHA" "$actual"
  [ "$actual" = "$PATCH_SHA" ]
}
llvm_apply() { git -C /llvm-project apply /tmp/llvm-vopd-pairing.patch; }
llvm_configure() {
  cmake -G Ninja -S /llvm-project/llvm -B /build-llvm \
    -DCMAKE_BUILD_TYPE=Release -DLLVM_ENABLE_ASSERTIONS=OFF \
    -DLLVM_TARGETS_TO_BUILD="AMDGPU;SPIRV;X86" -DLLVM_BUILD_LLVM_DYLIB=ON -DLLVM_LINK_LLVM_DYLIB=ON \
    -DLLVM_DYLIB_COMPONENTS=all -DLLVM_ENABLE_RTTI=OFF -DLLVM_ENABLE_EH=OFF -DLLVM_ENABLE_FFI=OFF \
    -DLLVM_ENABLE_LIBXML2=OFF -DLLVM_ENABLE_LIBEDIT=OFF -DLLVM_ENABLE_CURL=OFF \
    -DLLVM_ENABLE_HTTPLIB=OFF -DLLVM_ENABLE_TELEMETRY=ON -DLLVM_ENABLE_PLUGINS=ON \
    -DLLVM_ENABLE_LIBPFM=OFF \
    -DLLVM_ENABLE_ZLIB=FORCE_ON -DZLIB_INCLUDE_DIR="$S/include" -DZLIB_LIBRARY="$S/lib/librocm_sysdeps_z.so.1" \
    -DLLVM_ENABLE_ZSTD=FORCE_ON -Dzstd_INCLUDE_DIR="$S/include" -Dzstd_LIBRARY="$S/lib/librocm_sysdeps_zstd.so.1" \
    -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF \
    -DLLVM_INCLUDE_DOCS=OFF -DLLVM_BUILD_TOOLS=OFF -DLLVM_USE_LINKER=lld -DLLVM_PARALLEL_LINK_JOBS=2 \
    "-DCMAKE_C_COMPILER=$L/bin/clang" "-DCMAKE_CXX_COMPILER=$L/bin/clang++"
}
llvm_build() { ninja -C /build-llvm -j"${JOBS}" LLVM; }
llvm_export() {
  so=$(basename "$(readlink -f "$L/lib/libLLVM.so")")
  printf '%s\n' "$so" > /artifacts/llvm-libllvm-name.txt
  cp "/build-llvm/lib/$so" "/out/$so"
}

record llvm-fetch llvm_fetch
if [ "$(cat /artifacts/llvm-fetch.exit)" = 0 ]; then
  record llvm-patch-verify llvm_patch_verify
  if [ "$(cat /artifacts/llvm-patch-verify.exit)" = 0 ]; then
    record llvm-apply llvm_apply
    if [ "$(cat /artifacts/llvm-apply.exit)" = 0 ]; then
      record llvm-configure llvm_configure
      if [ "$(cat /artifacts/llvm-configure.exit)" = 0 ]; then
        record llvm-build llvm_build
        if [ "$(cat /artifacts/llvm-build.exit)" = 0 ]; then
          record llvm-export llvm_export
        fi
      fi
    fi
  fi
fi
exit 0
