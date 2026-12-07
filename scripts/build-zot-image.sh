#!/usr/bin/env bash
set -euo pipefail

IMAGE_NAME="${1:?usage: build-zot-image.sh <repo-name> <tag> <context-dir> [extra buildctl args...]}"
TAG="${2:?usage: build-zot-image.sh <repo-name> <tag> <context-dir> [extra buildctl args...]}"
CONTEXT_DIR="${3:?usage: build-zot-image.sh <repo-name> <tag> <context-dir> [extra buildctl args...]}"
shift 3

REGISTRY="${ZOT_REGISTRY:-registry.timblakely.com}"
NAMESPACE="${BUILDKIT_NAMESPACE:-cluster-infra}"
BUILD_NODE="${BUILDKIT_NODE:-kristeva}"
BUILDKIT_IMAGE="${BUILDKIT_IMAGE:-docker.io/moby/buildkit:v0.26.2@sha256:2be0a5be7ae3cd9268f6836782e9690cce7bc4124142f7700f1641af5ccca8de}"
FULL_IMAGE="${REGISTRY}/timblakely/${IMAGE_NAME}:${TAG}"
POD_NAME="zot-build-$(echo "${IMAGE_NAME}" | tr '[:upper:]_/' '[:lower:]--' | cut -c1-24)-$(date -u +%H%M%S)"
TMP_TAR="$(mktemp /tmp/zot-ctx-XXXXXX.tar.gz)"

cleanup() {
  rm -f "${TMP_TAR}"
  kubectl -n "${NAMESPACE}" delete pod "${POD_NAME}" --ignore-not-found --wait=false >/dev/null 2>&1 || true
}
trap cleanup EXIT

tar -C "${CONTEXT_DIR}" -czf "${TMP_TAR}" .

kubectl -n "${NAMESPACE}" apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: ${POD_NAME}
  namespace: ${NAMESPACE}
  labels:
    app.kubernetes.io/name: zot-image-build
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  priorityClassName: llmkube-batch
  preemptionPolicy: Never
  nodeSelector:
    kubernetes.io/hostname: ${BUILD_NODE}
    kubernetes.io/arch: amd64
  containers:
    - name: buildkit
      image: ${BUILDKIT_IMAGE}
      imagePullPolicy: IfNotPresent
      command: ["/bin/sh", "-c", "sleep 3600"]
      env:
        - name: DOCKER_CONFIG
          value: /root/.docker
      securityContext:
        privileged: true
        runAsUser: 0
        runAsGroup: 0
      resources:
        requests:
          cpu: "1"
          memory: 2Gi
          ephemeral-storage: 2Gi
        limits:
          cpu: "4"
          memory: 8Gi
          ephemeral-storage: 16Gi
      volumeMounts:
        - name: scratch
          mountPath: /scratch
        - name: registry-auth
          mountPath: /root/.docker/config.json
          subPath: .dockerconfigjson
          readOnly: true
  volumes:
    - name: scratch
      emptyDir: {}
    - name: registry-auth
      secret:
        secretName: registry-build-auth
        defaultMode: 0400
EOF

kubectl -n "${NAMESPACE}" wait --for=condition=Ready "pod/${POD_NAME}" --timeout=120s >/dev/null
kubectl -n "${NAMESPACE}" cp "${TMP_TAR}" "${POD_NAME}:/scratch/context.tar.gz"

kubectl -n "${NAMESPACE}" exec "${POD_NAME}" -- /bin/sh -eu -c '
  full_image="$1"
  registry="$2"
  shift 2
  mkdir -p /scratch/context /scratch/buildkit
  tar -C /scratch/context -xzf /scratch/context.tar.gz
  container_cgroup=
  while IFS=: read -r hierarchy _ location; do
    if [ "$hierarchy" = 0 ]; then container_cgroup=$location; fi
  done < /proc/self/cgroup
  case "$container_cgroup" in
    /kubepods/pod*/*|/kubepods/burstable/pod*/*) pod_cgroup=${container_cgroup%/*} ;;
    *) echo "Expected Talos cgroup-v2 Pod container" >&2; exit 1 ;;
  esac
  cat > /scratch/buildkitd.toml <<TOML
[worker.oci]
  enabled = true
  defaultCgroupParent = "${pod_cgroup}"
  snapshotter = "overlayfs"
  max-parallelism = 2
  gc = true

[worker.containerd]
  enabled = false

[registry."${registry}"]
  http = false
  insecure = false
TOML
  addr=unix:///scratch/buildkit.sock
  buildkitd --root /scratch/buildkit --config /scratch/buildkitd.toml --addr="$addr" > /scratch/buildkitd.log 2>&1 &
  daemon=$!
  trap "kill \$daemon 2>/dev/null || true; wait \$daemon 2>/dev/null || true" EXIT
  attempt=0
  until buildctl --addr="$addr" debug workers >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ]; then cat /scratch/buildkitd.log >&2; exit 1; fi
    sleep 1
  done
  printf "%s\n" "$daemon" > "/sys/fs/cgroup${container_cgroup}/cgroup.procs"
  buildctl --addr="$addr" build \
    --frontend dockerfile.v0 \
    --local context=/scratch/context \
    --local dockerfile=/scratch/context \
    --opt platform=linux/amd64 \
    --opt label:org.opencontainers.image.source=https://github.com/timblakely/cogito-ops \
    "$@" \
    --output "type=image,name=${full_image},push=true" \
    --metadata-file /scratch/image-metadata.json \
    --progress plain
  printf "PUBLISHED_IMAGE=%s\n" "${full_image}"
  cat /scratch/image-metadata.json
' -- "${FULL_IMAGE}" "${REGISTRY}" "$@"
