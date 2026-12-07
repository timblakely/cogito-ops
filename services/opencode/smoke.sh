#!/bin/sh
set -eu
[ "$(id -u)" = 1000 ]
for tool in git jj bash rg curl jq yq yamlfmt yamllint shellcheck shfmt \
    kubectl helm kustomize flux flate gh sops age mise python3 pip3 uv node npm \
    ssh rsync tar unzip zstd just gcc g++ make patch diff find ps dig openssl \
    talosctl talhelper op op-headless agy cmake ctest ninja; do
    command -v "$tool" >/dev/null
done
env -S true
opencode --version
paseo --version
node -e 'const r=require("node:module").createRequire("/usr/local/lib/node_modules/@getpaseo/cli/package.json"); for(const p of ["client/streamableHttp.js", "client/stdio.js", "server/stdio.js"]) r.resolve("@modelcontextprotocol/sdk/"+p)'
mise --version
kubectl version --client -o json | jq -e '.clientVersion.gitVersion == "v1.34.2"'
helm version --short
flux --version
flate --version | grep -Fx 'flate version 0.8.0'
talosctl version --client --short | grep -F 'Talos v1.14.4'
talhelper --version | grep -Fx 'talhelper version 3.0.38'
op --version | grep -Fx '2.42.0'
agy --version | grep -Fx '1.5.25'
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
cmake --version | grep -Fx 'cmake version 4.2.3'
ctest --version | grep -Fx 'ctest version 4.2.3'
ninja --version | grep -Fx '1.13.2'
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
python3 -c 'import json,sys; m=json.load(open("/opt/paseo-lead-defaults/lead-defaults/paseo-plugin.json")); assert m["id"] == "lead-defaults", m'
[ -s /opt/paseo-lead-defaults/lead-defaults/index.server.ts ]
[ ! -w /opt/paseo-lead-defaults/lead-defaults/index.server.ts ]
python3 - <<'PY'
import importlib.util, json, tempfile
from pathlib import Path
spec = importlib.util.spec_from_file_location('cp', '/opt/paseo-compat/configure-paseo.py')
cp = importlib.util.module_from_spec(spec); spec.loader.exec_module(cp)
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    template = root / 'template.json'
    template.write_text(json.dumps({'version': 1, 'plugins': {'managed': {'enabled': True}}}))
    dest = root / 'legacy.json'
    dest.write_text(json.dumps({'version': 1, 'plugins': {'user': {'enabled': True}},
                                'daemon': {'agentProfiles': [{'id': 'p', 'name': 'P'}]}}))
    assert cp.main(['configure-paseo.py', str(template), str(dest)]) == 0
    config = json.loads(dest.read_text())
    assert config['plugins'] == {'user': {'enabled': True}, 'managed': {'enabled': True}}
    assert config['daemon']['agentProfiles'] == [{'id': 'p', 'name': 'P'}], config

    shared = root / 'profiles'; shared.mkdir()
    (shared / 'profiles.json').write_text(json.dumps({
        'version': 1, 'pluginsEnabled': True,
        'plugins': {'lead-defaults': {'source': 'directory',
                                      'path': '/opt/paseo-lead-defaults/lead-defaults',
                                      'enabled': True}},
        'daemon': {'mcp': {'enabled': True, 'injectIntoAgents': True},
                   'relay': {'enabled': False}},
        'providers': {'opencode': {'enabled': True, 'models': [
            {'id': 'cogito/flashnext-deleuze', 'label': 'flashnext-deleuze',
             'isDefault': True}]}},
        'agentProfiles': [{'id': 'lead', 'name': 'Lead', 'provider': 'opencode',
                           'model': 'cogito/flashnext-deleuze',
                           'systemPromptFile': 'lead-system-prompt.md'}],
        'managedProfiles': ['lead'], 'removeProfiles': []}))
    (shared / 'lead-system-prompt.md').write_text('Share what you learn.\n')
    overlay = root / 'overlay.json'
    overlay.write_text(json.dumps({'profileNotes': {'lead': 'Host notes.'},
                                   'removeProfiles': []}))
    merged = root / 'merged.json'
    merged.write_text(json.dumps({'version': 1, 'plugins': {'user': {'enabled': True}},
                                  'daemon': {'agentProfiles': [{'id': 'coding', 'name': 'C'}]}}))
    assert cp.main(['configure-paseo.py', str(shared), str(overlay), str(merged)]) == 0
    config = json.loads(merged.read_text())
    profiles = config['daemon']['agentProfiles']
    assert [profile['id'] for profile in profiles] == ['lead', 'coding'], profiles
    assert profiles[0]['systemPrompt'] == 'Share what you learn.', profiles[0]
    assert profiles[0]['notes'] == 'Host notes.', profiles[0]
    assert config['plugins']['user'] == {'enabled': True}, config['plugins']
    assert config['plugins']['lead-defaults']['path'] == \
        '/opt/paseo-lead-defaults/lead-defaults', config['plugins']
    assert config['daemon']['relay']['enabled'] is False
PY
[ -s /opt/opencode-apk-packages.txt ]
printf 'OPENCODE_HOMEOPS_SMOKE_OK\n'
