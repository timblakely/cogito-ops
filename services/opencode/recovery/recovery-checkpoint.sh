#!/bin/sh
set -eu

prog=${0##*/}
gate=0
if [ "${1:-}" = "--gate" ]; then
    gate=1
    shift
fi
if [ "$#" -ne 0 ]; then
    printf '%s: unexpected argument: %s\n' "$prog" "$1" >&2
    exit 2
fi

journal=${RECOVERY_JOURNAL:-$HOME/.local/state/opencode-recovery/recovery-journal.jsonl}
opencode_url=${OPENCODE_URL:-http://127.0.0.1:4096}
paseo_endpoint=${PASEO_DAEMON_ENDPOINT:-127.0.0.1:6767}
provision=$(mktemp)
trap 'rm -f "$provision"' EXIT
sections=

add() { # status name detail
    status=$1; name=$2; detail=$3
    printf '[%s] %s: %s\n' "$status" "$name" "$detail"
    sections="$sections$(printf '{"section":"%s","status":"%s","detail":"%s"},' \
        "$name" "$status" "$(printf '%s' "$detail" | tr -d '"\\\n')")"
}

missing_bins=
for tool in talosctl talhelper op op-headless kubectl jj; do
    command -v "$tool" >/dev/null 2>&1 || missing_bins="$missing_bins $tool"
done
if [ -z "$missing_bins" ]; then
    add PASS admin-binaries "talosctl $(talosctl version --client --short 2>/dev/null | tail -1); talhelper $(talhelper --version 2>/dev/null); op $(op --version 2>/dev/null)"
else
    add WARN admin-binaries "absent:${missing_bins}"
    printf '  PROVISION: rebuild/deploy the image with services/opencode/Dockerfile admin pins to provide:%s\n' "$missing_bins" >> "$provision"
fi

if command -v op-headless >/dev/null 2>&1; then
    op-headless whoami >/dev/null 2>&1 && rc=0 || rc=$?
    if [ "$rc" = 0 ]; then
        add PASS op-credentials "op-headless authenticated the configured service account"
    elif [ "$rc" = 3 ]; then
        add FAIL op-credentials "no service-account token source; headless 1Password is unavailable"
        {
            printf '  PROVISION: sync ExternalSecret/llm/opencode-1password (the dedicated admin\n'
            printf '    service account, op://kubernetes/opencode/COGITO-OPENCODE-ADMIN) so the\n'
            printf '    mounted Secret provides /var/run/secrets/opencode-1password/token\n'
            printf '    (or set OP_SERVICE_ACCOUNT_TOKEN_FILE); the laptop keyring entry exists.\n'
        } >> "$provision"
    else
        add FAIL op-credentials "op-headless present but the op binary or call failed (see op-headless stderr)"
    fi
else
    add FAIL op-credentials "op-headless not installed"
    printf '  PROVISION: deploy the image containing recovery/op-headless at /usr/local/bin/op-headless\n' >> "$provision"
fi

if code=$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$opencode_url/" 2>/dev/null) && \
   [ "$code" != 000 ]; then
    add PASS opencode-server "answered HTTP $code at $opencode_url"
else
    add FAIL opencode-server "no answer from $opencode_url"
    printf '  PROVISION: recover the OpenCode container in the pod before any handoff\n' >> "$provision"
fi

if command -v paseo >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1 && \
   hosts=$(timeout 15 paseo --host "$paseo_endpoint" host ls --json 2>/dev/null) && \
   summary=$(printf '%s' "$hosts" | python3 -c '
import json, sys
try:
    hosts = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
if not isinstance(hosts, list):
    raise SystemExit(1)
online = sum(1 for h in hosts if h.get("status") == "online")
sys.stdout.write("registered_hosts=%d online=%d" % (len(hosts), online))
' 2>/dev/null); then
    add INFO paseo-daemon "loopback $paseo_endpoint reachable; $summary (laptop recovery runs outside this daemon by design)"
else
    add WARN paseo-daemon "loopback daemon host list unavailable at $paseo_endpoint"
fi

kc=${KUBECONFIG:-}
for candidate in "$HOME/.kube/config" /etc/opencode/kube/config; do
    if [ -z "$kc" ] && [ -r "$candidate" ]; then
        kc=$candidate
    fi
done
if [ -n "$kc" ] && [ -r "$kc" ]; then
    add PASS kubeconfig "readable cluster identity at $kc"
else
    add WARN kubeconfig "no readable kubeconfig (KUBECONFIG, ~/.kube/config, or /etc/opencode/kube/config)"
fi
for path in "$HOME/.paseo" "${RECOVERY_WORKSPACE:-/workspace}"; do
    if mkdir -p "$path" 2>/dev/null && [ -w "$path" ]; then
        fstype=$(findmnt -no FSTYPE -T "$path" 2>/dev/null || echo unknown)
        case "$fstype" in
            tmpfs) add FAIL durable-storage "$path is tmpfs - contents die with the pod" ;;
            *) add PASS durable-storage "$path writable (fstype: $fstype)" ;;
        esac
    else
        add FAIL durable-storage "$path not writable"
    fi
done

overall=ok
case "$sections" in *'"status":"FAIL"'*) overall=blocked ;; esac
mkdir -p "${journal%/*}"
ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
actor=$(printf '%s@%s' "$(id -un)" "$(hostname)")
printf '{"ts":"%s","actor":"%s","mode":"record","overall":"%s","gate":%s,"sections":[%s]}\n' \
    "$ts" "$actor" "$overall" "$gate" "${sections%,}" >> "$journal"
printf 'JOURNAL %s\n' "$journal"

if [ -s "$provision" ]; then
    printf 'Missing inputs (provision before trusting recovery on this host):\n'
    cat "$provision"
fi
printf 'RECOVERY_CHECKPOINT %s\n' "$overall"
if [ "$gate" = 1 ] && [ "$overall" = blocked ]; then
    printf 'GATE: blocked - failing closed, do not proceed as if this host were recovery-ready\n' >&2
    exit 1
fi
exit 0
