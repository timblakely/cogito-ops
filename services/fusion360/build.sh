#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ns=cluster-infra
name=fusion360-image-build
log=/tmp/opencode/fusion360-build.log
ref_file=/tmp/opencode/fusion360-image.txt
recipe=$(cd "$root" && sha256sum Dockerfile scripts/*.sh patches/*.py config/*.xml desktop/*.desktop build/builder.sh build/buildkitd.toml build/job.yaml build.sh | sha256sum | cut -c1-12)
image="registry.timblakely.com/timblakely/gow-fusion360:11.18-$recipe"
cleanup() {
    kubectl -n "$ns" delete job/"$name" --ignore-not-found=true --wait=true >/dev/null 2>&1 || true
    kubectl -n "$ns" delete configmap/"$name" --ignore-not-found=true >/dev/null 2>&1 || true
}
trap cleanup EXIT
kubectl -n "$ns" delete job/"$name" --ignore-not-found=true --wait=true >/dev/null 2>&1 || true
kubectl -n "$ns" create configmap "$name" \
    --from-file=Dockerfile="$root/Dockerfile" \
    --from-file=builder.sh="$root/build/builder.sh" \
    --from-file=buildkitd.toml="$root/build/buildkitd.toml" \
    --from-file=fusion-install.sh="$root/scripts/fusion-install.sh" \
    --from-file=fusion-init.sh="$root/scripts/fusion-init.sh" \
    --from-file=fusion-launch.sh="$root/scripts/fusion-launch.sh" \
    --from-file=fusion-login.sh="$root/scripts/fusion-login.sh" \
    --from-file=50-fusion360.sh="$root/scripts/50-fusion360.sh" \
    --from-file=apply-wine-fusion.py="$root/patches/apply-wine-fusion.py" \
    --from-file=OpenGL.xml="$root/config/OpenGL.xml" \
    --from-file=fusion360.desktop="$root/desktop/fusion360.desktop" \
    --dry-run=client -o yaml | kubectl apply -f -
sed "s|__IMAGE__|$image|" "$root/build/job.yaml" | kubectl apply -f -
start=$(date +%s)
attempt=0
until kubectl -n "$ns" logs job/"$name" >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    [ "$attempt" -lt 120 ] || exit 1
    sleep 2
done
kubectl -n "$ns" logs -f job/"$name" > "$log" 2>&1 || true
kubectl -n "$ns" wait --for=condition=complete job/"$name" --timeout=7200s >/dev/null || {
    kubectl -n "$ns" get job/"$name" -o yaml >&2 || true
    tail -n 200 "$log" >&2 || true
    exit 1
}
duration=$(( $(date +%s) - start ))
digest=$(grep '^PINNED_IMAGE=' "$log" | tail -1 | grep -o 'sha256:[0-9a-f]\{64\}' | head -1)
[ -n "$digest" ] || { tail -n 200 "$log" >&2; exit 1; }
pinned="$image@$digest"
printf '%s\n' "$pinned" > "$ref_file"
printf 'BUILD_DURATION_SECONDS=%s\n' "$duration"
printf 'PINNED_IMAGE=%s\n' "$pinned"
