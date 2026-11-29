#!/usr/bin/env bash
# Talos admin-client renewal signer (admin track), one bounded run.
# CA arrives declaratively: ExternalSecret opencode-talos-signing-ca
# (ClusterSecretStore onepassword, remoteRefs talos/MACHINE_CA_CRT +
# MACHINE_CA_KEY, documented BASE64 fields) projects ca.crt.b64/ca.key.b64
# into the mounted dir. No vault CLI or REST access anywhere in this script.
# Steps: decode CA to 0600 scratch -> talosctl gen key/csr/crt (mod.just's
# exact commands; default subject carries O=os:admin) -> assert that role
# via `openssl x509 -subject` -> build the minimal talosconfig JSON with
# Python stdlib (valid YAML; context + contexts.<ctx> with bare-IP
# endpoints/nodes and base64 ca/crt/key — the talos API port defaults to
# 50000, so endpoints stay bare) -> SSA-apply Secret
# opencode-talos-admin key config -> read it back and validate with
# `talosctl config info` (its summary is nonsecret: roles, expiry,
# endpoints). Key/CA material never reaches argv or logs.
set -euo pipefail

CA_DIR="${TALOS_CA_DIR:-/etc/talos-ca}"
OUT_NS="${TALOS_OUTPUT_NAMESPACE:-llm}"
OUT_SECRET="${TALOS_OUTPUT_SECRET:-opencode-talos-admin}"
CTX="${TALOS_CLUSTER_CONTEXT:-cogito}"
HOURS="${TALOS_CERT_HOURS:-168}"

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
emit() {
  {
    printf '%s\n%s\n' "$1" "$(ts)"
    shift
    local arg
    for arg in "$@"; do printf '%s\n%s\n' "${arg%%=*}" "${arg#*=}"; done
  } | python3 -c '
import json, sys
a = sys.stdin.read().rstrip("\n").split("\n")
out = {"event": a[0], "ts": a[1]}
out.update({a[i]: a[i + 1] for i in range(2, len(a) - 1, 2)})
print(json.dumps(out))'
}
fail() { emit error stage="$1" detail="$2"; exit 1; }

umask 077
WORK="$(mktemp -d "${WORK_DIR:-/tmp}/talos-sign.XXXXXX")"
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT INT TERM

for bin in talosctl kubectl python3 openssl base64 timeout; do
  command -v "$bin" >/dev/null || fail preflight "image is missing required binary: $bin"
done
[ -s "$CA_DIR/ca.crt.b64" ] && [ -s "$CA_DIR/ca.key.b64" ] \
  || fail preflight "signing CA not projected at $CA_DIR (ExternalSecret opencode-talos-signing-ca not synced yet)"
base64 -d < "$CA_DIR/ca.crt.b64" > "$WORK/ca.crt" || fail ca_decode "ca.crt.b64"
base64 -d < "$CA_DIR/ca.key.b64" > "$WORK/ca.key" || fail ca_decode "ca.key.b64"
emit ca_loaded source="ExternalSecret opencode-talos-signing-ca" note="decoded in scratch only"

# DNS-free endpoints/nodes from live node InternalIPs; bare IPs so the
# talosctl default API port (50000) applies.
IPS="$(kubectl get nodes -o jsonpath='{range .items[*]}{.status.addresses[?(@.type=="InternalIP")].address}{"\n"}{end}' | sort -u | paste -sd, -)"
[ -n "$IPS" ] || fail endpoints "no InternalIPs from kubectl get nodes"

# Mint: exact commands from talos/mod.just gen-config.
cd "$WORK"
talosctl gen key --name admin --force >/dev/null 2>&1 || fail gen key
talosctl gen csr --key admin.key --ip 127.0.0.1 --force >/dev/null 2>&1 || fail gen csr
talosctl gen crt --ca ca --csr admin.csr --name admin --hours "$HOURS" --force >/dev/null 2>&1 || fail gen crt
SUBJECT="$(openssl x509 -noout -subject -in admin.crt)" || fail cert_read "cannot parse minted cert"
case "$SUBJECT" in
  *os:admin*) ;;
  *) fail cert_role "minted cert subject lacks the os:admin role: $SUBJECT" ;;
esac
emit cert_minted hours="$HOURS" subject="os:admin"

# Minimal talosconfig JSON (JSON is valid YAML) + Secret manifest, all
# inside scratch via Python stdlib.
python3 - "$CTX" "$IPS" "$OUT_SECRET" "$OUT_NS" <<'PY'
import base64, json, sys
ctx, ips, secret, ns = sys.argv[1], sys.argv[2].split(","), sys.argv[3], sys.argv[4]
r = lambda p: base64.b64encode(open(p, "rb").read()).decode()
cfg = {"context": ctx, "contexts": {ctx: {"endpoints": ips, "nodes": list(ips),
       "ca": r("ca.crt"), "crt": r("admin.crt"), "key": r("admin.key")}}}
config = json.dumps(cfg)
open("config.json", "w").write(config + "\n")
with open("secret.yaml", "w") as f:
    f.write("apiVersion: v1\nkind: Secret\nmetadata:\n"
            f"  name: {secret}\n  namespace: {ns}\ntype: Opaque\nstringData:\n  config: |\n")
    pretty = json.dumps(cfg, indent=2)
    f.write("\n".join("    " + line for line in pretty.split("\n")) + "\n")
PY
[ -s config.json ] && [ -s secret.yaml ] || fail config_build "python config build failed"

# Do not replace a working client with a syntactically valid but unusable one.
# Try each node so maintenance of one endpoint cannot stall renewal indefinitely.
VERIFIED_ENDPOINT=""
IFS=, read -r -a ENDPOINTS <<< "$IPS"
for endpoint in "${ENDPOINTS[@]}"; do
  if timeout 15 talosctl --talosconfig "$PWD/config.json" \
      --endpoints "$endpoint" --nodes "$endpoint" version --short >/dev/null 2>&1; then
    VERIFIED_ENDPOINT="$endpoint"
    break
  fi
done
[ -n "$VERIFIED_ENDPOINT" ] || fail authenticate "new client could not authenticate to any Talos endpoint; existing Secret preserved"
emit authenticated endpoint="$VERIFIED_ENDPOINT"

# SSA named-object apply (get+patch+create on the one named Secret).
kubectl -n "$OUT_NS" apply --server-side --force-conflicts \
  --field-manager talos-client-signer -f secret.yaml >/dev/null 2>&1 \
  || fail apply "server-side apply of Secret $OUT_SECRET in $OUT_NS failed"

# Read back and validate the REAL stored config with the pinned talosctl.
kubectl -n "$OUT_NS" get secret "$OUT_SECRET" -o jsonpath='{.data.config}' | base64 -d > readback.json
INFO="$(TALOSCONFIG="$PWD/readback.json" talosctl config info 2>&1)" || fail verify "talosctl config info rejected the stored config"
ROLES="$(printf '%s' "$INFO" | sed -n 's/.*Roles:[[:space:]]*//p')"
[ "$ROLES" = "os:admin" ] || fail verify "stored config roles=$ROLES, want os:admin"
emit pass secret="$OUT_SECRET" namespace="$OUT_NS" context="$CTX" roles="$ROLES" \
  endpoints="$(printf '%s' "$INFO" | sed -n 's/.*Endpoints:[[:space:]]*//p' | tr -d ' ')" \
  expiry="$(printf '%s' "$INFO" | sed -n 's/.*expires:[[:space:]]*//p' | tr ' ' '_' | cut -d'(' -f1,2)"
