#!/usr/bin/env bash
# Shared offline rendering entrypoint for developers, CI, and Foreman.
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
# Flate 0.8.0 selective discovery misses this tree's component-generated owners.
# Scope complete renders instead, preserving cross-namespace dependencies.
if [[ "${1:-}" == diff ]]; then
    shift
    exec python3 "$root/scripts/flate-diff.py" "$@"
fi
if [[ "${1:-}" == build && "${2:-}" == hr ]]; then
    shift 2
    exec python3 "$root/scripts/flate-render-ks.py" --kind hr "$@"
fi
if [[ "${1:-}" == build && "${2:-}" == ks && -n "${3:-}" && "${3:-}" != -* ]]; then
    kind="$2"
    shift 2
    exec python3 "$root/scripts/flate-render-ks.py" --kind ks "$@"
fi
if [[ -n "${FLATE_BIN:-}" ]]; then
    flate="$FLATE_BIN"
elif command -v flate >/dev/null 2>&1; then
    flate="$(command -v flate)"
elif [[ -x "${HOME:-}/.local/bin/flate" ]]; then
    flate="$HOME/.local/bin/flate"
else
    echo 'Install Flate with mise install aqua:home-operations/flate, or set FLATE_BIN.' >&2
    exit 127
fi
if [[ "$("$flate" --version)" != 'flate version 0.8.0' ]]; then
    echo 'This repository requires Flate 0.8.0.' >&2
    exit 1
fi

scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
python3 "$root/scripts/flate-inputs.py" "$root" "$scratch/inputs.yaml" "$scratch/kube-version"

# Flate's explicit CLI flags override these environment defaults.
export FLATE_PATH="${FLATE_PATH:-$root/kubernetes/flux}"
export FLATE_KUBE_VERSION="${FLATE_KUBE_VERSION:-$(cat "$scratch/kube-version")}"
export FLATE_CONCURRENCY="${FLATE_CONCURRENCY:-4}"
export FLATE_STRICT_SUBSTITUTIONS="${FLATE_STRICT_SUBSTITUTIONS:-true}"
export FLATE_DISABLE_CHART_DIGEST_TRACKING="${FLATE_DISABLE_CHART_DIGEST_TRACKING:-true}"
export FLATE_LOG_LEVEL="${FLATE_LOG_LEVEL:-warn}"
export FLATE_NO_PROGRESS="${FLATE_NO_PROGRESS:-true}"
supply=(--supply "$scratch/inputs.yaml")
if [[ -n "${FLATE_SUPPLY:-}" ]]; then
    IFS=: read -r -a extra_supplies <<< "$FLATE_SUPPLY"
    for file in "${extra_supplies[@]}"; do
        supply+=(--supply "$file")
    done
fi
# The repository fixture is identical on both diff sides. Later explicit supplies win.
set +e
"$flate" "${supply[@]}" "$@" 2> "$scratch/diagnostics.log"
status=$?
set -e
cat "$scratch/diagnostics.log" >&2
# Flate can return success after omitting values from a cluster-produced Secret.
# A validation gate must distinguish that partial render from complete coverage.
if grep -Eq '\[(OmittedValues|UnresolvedSubstitution|DiffSuppressed|SourceCredentialsUnavailable|OfflineInputProvider|MissingCRD)\]' "$scratch/diagnostics.log"; then
    echo 'Incomplete offline render: supply the missing inputs instead of accepting omissions.' >&2
    exit 1
fi
exit "$status"
