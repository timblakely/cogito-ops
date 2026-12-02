#!/bin/sh
set -eu
context=/scratch/context
mkdir -p "$context" /scratch/buildkit
for file in Dockerfile packages.txt materialize-bridge.mjs smoke.sh op-headless \
    genui-package.json genui-package-lock.json patch-genui.py configure-paseo.py \
    test_genui_compat.mjs test_genui_bootstrap.py \
    test_lead_defaults.mjs test_lead_default_plugin.mjs; do
    cp "/scripts/$file" "$context/$file"
done
for entry in \
    "lead-defaults.paseo-plugin.json:paseo-plugin.json" \
    "lead-defaults.package.json:package.json" \
    "lead-defaults.index.server.ts:index.server.ts" \
    "lead-defaults.shared.lead-defaults.js:shared/lead-defaults.js"; do
    key=${entry%%:*}
    dest=$context/lead-defaults/${entry#*:}
    mkdir -p "$(dirname "$dest")"
    cp "/scripts/$key" "$dest"
done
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
recipe=$(cd /scripts && sha256sum Dockerfile packages.txt materialize-bridge.mjs smoke.sh op-headless \
    genui-package.json genui-package-lock.json patch-genui.py configure-paseo.py \
    test_genui_compat.mjs test_genui_bootstrap.py \
    test_lead_defaults.mjs test_lead_default_plugin.mjs \
    lead-defaults.paseo-plugin.json lead-defaults.package.json lead-defaults.index.server.ts \
    lead-defaults.shared.lead-defaults.js build.sh buildkitd.toml job.yaml | sha256sum | cut -d " " -f1)
short_recipe=$(printf '%s' "$recipe" | cut -c1-16)
image="registry.timblakely.com/timblakely/opencode-cogito:homeops-$short_recipe"
printf '%s\n' "$image" > /scratch/image-ref.txt
buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --local context="$context" \
    --local dockerfile="$context" \
    --opt platform=linux/amd64 \
    --opt label:org.opencontainers.image.source=https://github.com/timblakely/cogito-ops \
    --opt "label:io.cogito.recipe.sha256=$recipe" \
    --output "type=image,name=$image,push=true" \
    --metadata-file /scratch/image-metadata.json \
    --progress plain
printf 'PUBLISHED_IMAGE=%s\n' "$image"
cat /scratch/image-metadata.json
