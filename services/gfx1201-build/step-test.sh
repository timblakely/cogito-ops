#!/bin/bash
set -u
set +e
mkdir -p /artifacts

record() {
  name=$1; shift
  "$@" > "/artifacts/$name.log" 2>&1
  printf '%s\n' "$?" > "/artifacts/$name.exit"
}

llvm_check() {
  cd /build && bash /src/docker/llvm-check.sh /build
}
ctest_host() {
  cd /build
  RAD_TEST_CPU_BUDGET_SCALE="${TEST_CPU_BUDGET_SCALE}" \
    ctest --test-dir /build -LE 'gpu|oot|parity' \
      -j"${TEST_JOBS:-${JOBS}}" --output-on-failure \
      --output-junit /artifacts/ctest-junit.xml
}

record llvm-check llvm_check
if [ "$(cat /artifacts/llvm-check.exit)" = 0 ]; then
  record ctest ctest_host
else
  echo 99 > /artifacts/ctest.exit
  echo 'ctest skipped: llvm-check gate did not pass' > /artifacts/ctest.log
fi
{
  echo 'upstream test stage excludes gpu|oot|parity; this run uses that exact regex'
  echo 'no TEST_CPU_BUDGET_SCALE and no TEST_EXCLUDE were supplied'
  echo 'gpu and oot suites are not run: this job attaches no GPU device and oot repeats the whole compile'
  echo 'llvm-check.sh is run verbatim from the pinned source before ctest'
} > /artifacts/test-exclusions.txt
exit 0
