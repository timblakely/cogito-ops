#!/bin/sh
set -eu
context=/scratch/context
mkdir -p "$context/scripts" "$context/patches" "$context/config" "$context/desktop"
cp /scripts/Dockerfile "$context/Dockerfile"
for file in fusion-install.sh fusion-init.sh fusion-launch.sh fusion-login.sh 50-fusion360.sh; do
    cp "/scripts/$file" "$context/scripts/$file"
done
cp /scripts/apply-wine-fusion.py "$context/patches/apply-wine-fusion.py"
cp /scripts/OpenGL.xml "$context/config/OpenGL.xml"
cp /scripts/fusion360.desktop "$context/desktop/fusion360.desktop"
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
docker_config=/root/.docker/config.json
cache_host=registry.cluster-infra.svc.cluster.local:8080
mkdir -p /scratch/docker
if grep -Fq "\"$cache_host\"" "$docker_config"; then
    cp "$docker_config" /scratch/docker/config.json
else
    awk -v host="$cache_host" '
    {
        if (match($0, /"registry\.timblakely\.com"[[:space:]]*:[[:space:]]*\{[^}]*\}/)) {
            entry = substr($0, RSTART, RLENGTH)
            alias = entry
            sub(/registry\.timblakely\.com/, host, alias)
            $0 = substr($0, 1, RSTART - 1) entry "," alias substr($0, RSTART + RLENGTH)
        }
        print
    }' "$docker_config" > /scratch/docker/config.json
fi
chmod 0600 /scratch/docker/config.json
export DOCKER_CONFIG=/scratch/docker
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
cache_registry=registry.cluster-infra.svc.cluster.local:8080/timblakely/gow-fusion360
wine_cache=$cache_registry:winecache
build_cache=$cache_registry:buildcache
push_image=$IMAGE
case "$push_image" in
    registry.timblakely.com/*) push_image="registry.cluster-infra.svc.cluster.local:8080/${push_image#registry.timblakely.com/}" ;;
esac
buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --opt target=wine-builder \
    --import-cache "type=registry,ref=$wine_cache,registry.insecure=true" \
    --export-cache "type=registry,ref=$wine_cache,mode=max,registry.insecure=true" \
    --local context="$context" \
    --local dockerfile="$context" \
    --opt platform=linux/amd64 \
    --opt build-arg:WINE_BUILD_JOBS=24 \
    --progress plain
buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --opt target=runtime \
    --import-cache "type=registry,ref=$wine_cache,registry.insecure=true" \
    --import-cache "type=registry,ref=$build_cache,registry.insecure=true" \
    --export-cache "type=registry,ref=$build_cache,mode=max,registry.insecure=true" \
    --local context="$context" \
    --local dockerfile="$context" \
    --opt platform=linux/amd64 \
    --opt build-arg:WINE_BUILD_JOBS=24 \
    --opt label:org.opencontainers.image.source=https://github.com/timblakely/cogito-ops \
    --output "type=image,name=$push_image,push=true" \
    --metadata-file /scratch/image-metadata.json \
    --progress plain
digest=$(sed -n 's/.*"containerimage.digest"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' /scratch/image-metadata.json | head -1)
[ -n "$digest" ] || { cat /scratch/image-metadata.json >&2; exit 1; }
printf 'PUBLISHED_IMAGE=%s\n' "$push_image"
printf 'BUILD_DIGEST=%s\n' "$digest"
printf 'PINNED_IMAGE=%s@%s\n' "$push_image" "$digest"
