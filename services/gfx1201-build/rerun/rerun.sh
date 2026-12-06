#!/bin/sh
set -eu
context=/scratch/context
scripts="$context/scripts"
mkdir -p "$scripts" "$context/src" "$context/test-scripts" /scratch/buildkit /scratch/artifacts
cp /scripts/*.sh /scripts/Dockerfile /scripts/Dockerfile.upstream "$scripts/"
cp /scripts/Dockerfile "$context/Dockerfile"

container_cgroup=
while IFS=: read -r hierarchy controllers location; do
    if [ "$hierarchy" = 0 ]; then container_cgroup=$location; fi
done < /proc/self/cgroup
case "$container_cgroup" in
    /kubepods/pod*/*|/kubepods/burstable/pod*/*) pod_cgroup=${container_cgroup%/*} ;;
    *) echo 'Expected a Talos cgroup-v2 Pod container; refusing unbounded build' >&2; exit 1 ;;
esac
read -r quota period < "/sys/fs/cgroup$pod_cgroup/cpu.max"
read -r memory < "/sys/fs/cgroup$pod_cgroup/memory.max"
[ "$quota" != max ] && [ "$memory" != max ]
[ "$quota" = 800000 ]
[ "$memory" = 34359738368 ]
while IFS= read -r line; do
    printf '%s\n' "$line"
    if [ "$line" = '[worker.oci]' ]; then
        printf '  defaultCgroupParent = "%s"\n' "$pod_cgroup"
    fi
done < /scripts/buildkitd.toml > /scratch/buildkitd.toml
addr=unix:///scratch/buildkit.sock
buildkitd --root /scratch/buildkit --config /scratch/buildkitd.toml --addr="$addr" \
    > /scratch/buildkitd.log 2>&1 &
daemon=$!
trap 'kill "$daemon" 2>/dev/null || true; wait "$daemon" 2>/dev/null || true' EXIT
attempt=0
until buildctl --addr="$addr" debug workers >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ]; then cat /scratch/buildkitd.log >&2; exit 1; fi
    sleep 1
done
printf '%s\n' "$daemon" > "/sys/fs/cgroup$container_cgroup/cgroup.procs"
grep -Fx "0::$container_cgroup" "/proc/$daemon/cgroup"
printf 'BUILD_POD_LIMITS cpu=%s/%s memory=%s parent=%s\n' "$quota" "$period" "$memory" "$pod_cgroup"

export GIT_TERMINAL_PROMPT=0
rm -rf "$context/src"
mkdir -p "$context/src"
git init -q "$context/src"
git -C "$context/src" remote add origin https://github.com/Code000-211/RadianceHy4Flash.git
git -C "$context/src" fetch -q --depth 1 origin e3be3111cc8e89ad06dc19a06200b8a941b728c6
git -C "$context/src" checkout -q FETCH_HEAD
head=$(git -C "$context/src" rev-parse HEAD)
[ "$head" = e3be3111cc8e89ad06dc19a06200b8a941b728c6 ]
[ -z "$(git -C "$context/src" status --porcelain)" ]
reference_sha=$(sha256sum "$context/src/Dockerfile" | cut -d' ' -f1)
[ "$reference_sha" = 6f9ef3b285145ae27df98c7d2b1b8ce4c4479e297b5e49d735f246ab820c4d57 ]
vendored_sha=$(sha256sum "/scripts/Dockerfile.upstream" | cut -d' ' -f1)
[ "$vendored_sha" = "$reference_sha" ]
cp /rerun/step-test.sh "$context/test-scripts/step-test.sh"
cp /rerun/finalize.sh "$context/test-scripts/finalize.sh"
cp /rerun/Dockerfile "$context/Dockerfile"
printf 'SOURCE_HEAD=%s\nREFERENCE_DOCKERFILE_SHA256=%s\nPATCH_SHA256=%s\nLLVM_CHECK_SHA256=%s\n' \
    "$head" "$reference_sha" \
    "$(sha256sum "$context/src/docker/llvm-vopd-pairing.patch" | cut -d' ' -f1)" \
    "$(sha256sum "$context/src/docker/llvm-check.sh" | cut -d' ' -f1)" \
    > /scratch/artifacts/source-provenance.txt

cat > /scratch/artifacts/command-manifest.json <<'EOF'
{
  "source": "https://github.com/Code000-211/RadianceHy4Flash.git at e3be3111cc8e89ad06dc19a06200b8a941b728c6, shallow, clean, no patches",
  "rocm_base": "rocm/dev-ubuntu-24.04:10.1.0-full@sha256:5ed1362ea542a928651e4c710b44024ebe98870f74159cb70f0265aec8ef0abe",
  "ubuntu_base": "ubuntu@sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486",
  "configure": "cmake -S . -B /build -G Ninja -DCMAKE_INSTALL_PREFIX=/opt/radiance -DRAD_WITH_HIP=ON -DRAD_WITH_FFMPEG=ON -DRAD_GPU_TARGETS=gfx1201 -DCMAKE_HIP_COMPILER=/opt/rocm-repeatable/lib/llvm/bin/clang++ -DCMAKE_HIP_COMPILER_ROCM_ROOT=/opt/rocm -DCMAKE_HIP_FLAGS=--rocm-path=/opt/rocm -DRAD_HIP_VOPD_REPEATABLE=ON",
  "build": "cmake --build /build -j2 (LLVM and FFmpeg stages also use -j2)",
  "llvm_gate": "bash /src/docker/llvm-check.sh /build (verbatim pinned reference script)",
  "ctest": "ctest --test-dir /build -LE 'gpu|oot|parity' -j2 --output-on-failure --output-junit /artifacts/ctest-junit.xml; RAD_TEST_CPU_BUDGET_SCALE absent unless explicitly supplied",
  "test_exclusions": "upstream reference stage's exact gpu|oot|parity regex; no TEST_EXCLUDE, no CPU budget scale",
  "cache_preserving_rerun": "only the test/export stages changed; scripts/ and src/ context digests unchanged",
  "prohibited": ["model downloads", "GPU devices or runtime tests", "serving", "SSH", "remote host build", "target deployment", "host sockets or mounts", "source edits", "registry push", "SA token"]
}
EOF

status=0
buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --local context="$context" \
    --local dockerfile="$context" \
    --opt platform=linux/amd64 \
    --opt build-arg:JOBS=2 \
    --opt build-arg:GPU_TARGETS=gfx1201 \
    --opt build-arg:UBUNTU_AMD64=sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486 \
    --opt build-arg:ROCM_AMD64=sha256:5ed1362ea542a928651e4c710b44024ebe98870f74159cb70f0265aec8ef0abe \
    --opt build-arg:REV=e3be3111cc8e89ad06dc19a06200b8a941b728c6 \
    --opt target=export \
    --output type=local,dest=/scratch/artifacts \
    --metadata-file /scratch/metadata.json \
    --progress plain > /scratch/buildctl.log 2>&1 || status=$?
printf 'BUILDCTL_EXIT=%s\n' "$status" >> /scratch/artifacts/source-provenance.txt
if [ "$status" != 0 ]; then
    printf 'buildctl failed; see buildctl.log\n' > /scratch/artifacts/buildctl-failure.txt
fi
cat /scratch/buildctl.log
printf 'BUILDCTL_EXIT=%s\n' "$status"
exit 0
