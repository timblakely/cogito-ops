#!/bin/sh
# shellcheck disable=SC3040
set -euo pipefail

context=/scratch/context
artifacts=/scratch/out
modules_out=/scratch/modules
rm -rf "$context" "$artifacts" "$modules_out"
mkdir -p "$context" "$artifacts" /scratch/buildkit
cp /scripts/Dockerfile /scripts/Dockerfile.build \
    /scripts/nvidia-595.91.07-p2p.patch /scripts/manifest.yaml "$context/"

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
printf 'BUILD_CONTAINER_LIMITS cpu=%s/%s memory=%s parent=%s\n' "$quota" "$period" "$memory" "$pod_cgroup"

buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --local context="$context" \
    --local dockerfile="$context" \
    --opt filename=Dockerfile.build \
    --opt target=modules \
    --opt platform=linux/amd64 \
    --import-cache "type=registry,ref=registry.timblakely.com/timblakely/iggy-p2p-cache:v1.14.4" \
    --export-cache "type=registry,ref=registry.timblakely.com/timblakely/iggy-p2p-cache:v1.14.4,mode=max" \
    --output "type=local,dest=$modules_out" \
    --progress plain

cp -R "$modules_out/rootfs" "$context/rootfs"
cp "$modules_out/manifest.yaml" "$context/manifest.yaml"
module_dir="$context/rootfs/usr/lib/modules/6.18.57-talos/kernel/drivers/video"
for module in nvidia nvidia-uvm nvidia-modeset nvidia-drm nvidia-peermem; do
    test -s "$module_dir/$module.ko"
done
rm -rf "$modules_out"

extension_image=${EXTENSION_IMAGE:?EXTENSION_IMAGE is required}
buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --local context="$context" \
    --local dockerfile="$context" \
    --opt filename=Dockerfile \
    --opt target=extension \
    --opt platform=linux/amd64 \
    --output "type=image,name=$extension_image,push=true" \
    --metadata-file /scratch/extension-metadata.json \
    --progress plain
printf 'PUBLISHED_EXTENSION=%s\n' "$extension_image"
