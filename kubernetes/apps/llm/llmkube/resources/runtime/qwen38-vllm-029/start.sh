#!/usr/bin/env bash
set -euo pipefail

artifact_id="$${FA2_ARTIFACT_ID:?FA2_ARTIFACT_ID is required}"
artifact_manifest="/opt/club3090/fa2-artifacts/$${artifact_id}/manifest.json"

for _ in $(seq 1 450); do
  test -f "$${artifact_manifest}" && break
  sleep 2
done
test -f "$${artifact_manifest}" || {
  echo "[fa2] artifact export did not complete: $${artifact_manifest}" >&2
  exit 1
}

python3 /runtime/patch_mamba_drop_eagle_block.py
python3 /runtime/patch_gdn_mtp_async_spec_order.py
python3 /runtime/patch_dflash_dense_kv.py
python3 /runtime/patch_gdn_spec_state_bounds.py
mkdir -p /etc/club3090
python3 /runtime/install_artifact.py --tp 2
source /etc/club3090/fa2-runtime.env

if nvidia-smi topo -p2p r 2>/dev/null | awk '
  $1 ~ /^GPU[0-9]+$/ {
    has_x = 0
    for (i = 2; i <= NF; i++) if ($i == "X") has_x = 1
    if (!has_x) next
    rows++
    for (i = 2; i <= NF; i++) if ($i != "X" && $i != "OK") bad = 1
  }
  END { exit (rows > 0 && !bad) ? 0 : 1 }
'; then
  export NCCL_P2P_DISABLE=0
  export NCCL_P2P_LEVEL="$${NCCL_P2P_LEVEL:-PHB}"
  echo "[p2p] driver confirms PCIe peer access; NCCL P2P enabled at $${NCCL_P2P_LEVEL}"
else
  export NCCL_P2P_DISABLE=1
  unset NCCL_P2P_LEVEL || true
  echo "[p2p] peer access unavailable; NCCL P2P disabled"
fi

exec vllm serve --disable-custom-all-reduce "$@"
