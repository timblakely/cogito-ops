#!/bin/sh
# shellcheck disable=SC3040
set -euo pipefail

context=/scratch/context
image=registry.timblakely.com/timblakely/merlin-engine:merlin-v3.0.3.2
cache=registry.timblakely.com/timblakely/merlin-engine-cache:merlin-v3.0.3.2
wheel='https://github.com/halt95/merlin-engine/releases/download/merlin-v3.0.3.2/vllm-0.35.0+merlin3.0.3.2.89ebf9e7a9-cp313-cp313-linux_x86_64.whl'

rm -rf "$context" /scratch/buildkit
mkdir -p "$context" /scratch/buildkit
git clone --depth 1 --branch merlin-v3.0.3.2 https://github.com/halt95/merlin-engine.git "$context"
source_commit=$(git -C "$context" rev-parse HEAD)
printf 'SOURCE_COMMIT=%s\n' "$source_commit"
rm -rf "$context/.git"

container_cgroup=
while IFS=: read -r hierarchy _ location; do
    if [ "$hierarchy" = 0 ]; then container_cgroup=$location; fi
done < /proc/self/cgroup
case "$container_cgroup" in
    /kubepods/pod*/*|/kubepods/burstable/pod*/*) pod_cgroup=${container_cgroup%/*} ;;
    *) echo 'Expected a Talos cgroup-v2 Pod container; refusing unbounded build' >&2; exit 1 ;;
esac
read -r quota period < "/sys/fs/cgroup$container_cgroup/cpu.max"
read -r memory < "/sys/fs/cgroup$container_cgroup/memory.max"
[ "$quota" != max ] || { echo 'Expected a container CPU quota' >&2; exit 1; }
[ "$memory" != max ] || { echo 'Expected a container memory limit' >&2; exit 1; }

cat > /scratch/buildkitd.toml <<EOF
[worker.oci]
  enabled = true
  snapshotter = "overlayfs"
  max-parallelism = 1
  gc = true
  reservedSpace = "2GB"
  maxUsedSpace = "80GB"
  minFreeSpace = "10GB"
  defaultCgroupParent = "$pod_cgroup"

[worker.containerd]
  enabled = false

[registry."registry.timblakely.com"]
  http = false
  insecure = false
EOF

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
printf 'BUILD_CONTAINER_LIMITS cpu=%s/%s memory=%s parent=%s\n' "$quota" "$period" "$memory" "$pod_cgroup"

status=0
buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --local context="$context" \
    --local dockerfile="$context/container" \
    --opt filename=Dockerfile \
    --opt platform=linux/amd64 \
    --opt build-arg:SOURCE_REF=merlin-v3.0.3.2 \
    --opt "build-arg:MERLIN_WHEEL_URL=$wheel" \
    --opt 'build-arg:TORCH_CUDA_ARCH_LIST=8.0;8.6;8.9' \
    --import-cache "type=registry,ref=$cache" \
    --export-cache "type=registry,ref=$cache,mode=max" \
    --output "type=image,name=$image,push=true" \
    --metadata-file /scratch/image-metadata.json \
    --progress plain > /scratch/buildctl.log 2>&1 || status=$?
cat /scratch/buildctl.log
printf 'BUILDCTL_EXIT=%s\n' "$status"
cat /scratch/image-metadata.json 2>/dev/null || true
exit "$status"
