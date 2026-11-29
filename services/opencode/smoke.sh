#!/bin/sh
set -eu
[ "$(id -u)" = 1000 ]
for tool in git jj bash rg curl jq yq yamlfmt yamllint shellcheck shfmt \
    kubectl helm kustomize flux flate gh sops age mise python3 pip3 uv node npm \
    ssh rsync tar unzip zstd just gcc g++ make patch diff find ps dig openssl \
    talosctl talhelper op op-headless; do
    command -v "$tool" >/dev/null
done
# Catch the BusyBox env -S failure before a Paseo rollout.
env -S true
opencode --version
paseo --version
# The managed Flux relay imports these transports from Paseo's dependency tree.
node -e 'const r=require("node:module").createRequire("/usr/local/lib/node_modules/@getpaseo/cli/package.json"); for(const p of ["client/streamableHttp.js", "client/stdio.js", "server/stdio.js"]) r.resolve("@modelcontextprotocol/sdk/"+p)'
mise --version
kubectl version --client -o json | jq -e '.clientVersion.gitVersion == "v1.34.2"'
helm version --short
flux --version
flate --version | grep -Fx 'flate version 0.8.0'
talosctl version --client --short | grep -F 'Talos v1.14.4'
talhelper --version | grep -Fx 'talhelper version 3.0.38'
op --version | grep -Fx '2.42.0'
# op-headless must fail closed with no token source (no prompts, no fallback),
# and pass a dummy test token through to op with the biometric gate disabled.
err=$(env -i PATH="$PATH" HOME="$HOME" \
      OP_SERVICE_ACCOUNT_TOKEN_FILE=/nonexistent-token-file \
      op-headless --version 2>&1 >/dev/null) && rc=0 || rc=$?
[ "$rc" = 3 ] || exit 1
printf '%s' "$err" | grep -q 'OP_SERVICE_ACCOUNT_TOKEN_FILE' || exit 1
printf '%s' "$err" | grep -q 'OP_SERVICE_ACCOUNT_TOKEN' || exit 1
env -i PATH="$PATH" HOME="$HOME" OP_SERVICE_ACCOUNT_TOKEN=ops_smoketest_not_a_real_token \
    op-headless --version | grep -Fx '2.42.0'
env -i PATH="$PATH" HOME="$HOME" OP_SERVICE_ACCOUNT_TOKEN=ops_smoketest_not_a_real_token \
    op-headless signin >/dev/null 2>&1 && rc=0 || rc=$?
[ "$rc" = 2 ] || exit 1
jj --version
yq --version
python3 -c 'import yaml; assert yaml.safe_load("ok: true")["ok"]'
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf 'kind: ConfigMap\napiVersion: v1\nmetadata: {name: smoke}\n' > "$tmp/fixture.yaml"
yamlfmt "$tmp/fixture.yaml"
yamllint -d relaxed "$tmp/fixture.yaml"
yq -o=json '.' "$tmp/fixture.yaml" | jq -e '.metadata.name == "smoke"'
printf '#!/bin/sh\nprintf "ok\\n"\n' > "$tmp/check.sh"
shellcheck "$tmp/check.sh"
shfmt "$tmp/check.sh" >/dev/null
jj git init "$tmp/repo"
jj -R "$tmp/repo" status
uv venv --python /usr/bin/python3 --no-project "$tmp/venv"
printf 'int main(void) { return 0; }\n' > "$tmp/check.c"
gcc "$tmp/check.c" -o "$tmp/check"
"$tmp/check"
[ -s /opt/paseo-bridge/server.js ]
python3 /opt/paseo-compat/patch-genui.py --check /opt/paseo-genui/node_modules/paseo-plugin-genui
[ ! -w /opt/paseo-genui/node_modules/paseo-plugin-genui/index.server.ts ]
[ -s /opt/opencode-apk-packages.txt ]
printf 'OPENCODE_HOMEOPS_SMOKE_OK\n'
