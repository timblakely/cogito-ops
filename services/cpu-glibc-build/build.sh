#!/bin/sh
set -eu
context=/scratch/context
mkdir -p "$context" /scratch/buildkit /scratch/artifacts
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
status=0
buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --local context="$context" \
    --local dockerfile="$context" \
    --opt platform=linux/amd64 \
    --opt build-arg:JOBS=2 \
    --opt build-arg:REV=e3be3111cc8e89ad06dc19a06200b8a941b728c6 \
    --opt build-arg:UBUNTU_AMD64=sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486 \
    --opt target=export \
    --output type=local,dest=/scratch/artifacts \
    --metadata-file /scratch/metadata.json \
    --progress plain > /scratch/buildctl.log 2>&1 || status=$?
cat /scratch/buildctl.log
printf 'BUILDCTL_EXIT=%s\n' "$status"
exit "$status"
