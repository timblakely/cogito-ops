# Offline Flux validation with Flate

Use Flate 0.8.0 through the shared wrapper from the repository root:

```sh
mise install aqua:home-operations/flate
scripts/flate.sh test
scripts/flate.sh build ks opencode -n llm
scripts/flate.sh build hr opencode -n llm
scripts/flate.sh diff ks --path-orig /path/to/baseline/kubernetes/flux
scripts/flate.sh diff hr --path-orig /path/to/baseline/kubernetes/flux
```

**Full test is required.** The full render/test over `kubernetes/flux` is
the only evidence the wrapper accepts as validation (232 checks passed at
testing time). Flate 0.8.0's native named/namespace selection (`test -n <NS>`,
`test ks <NAME>`, `test hr <NAME>`) and changed-only diff miss component-generated
owners and cross-namespace dependencies: this tree's `llm` parent build depends
on the shared `components/ks/...` patches and `components/namespace` rewrites
`spec.path` index 3 after rendering, so a filtered render is a silently
incomplete preview, not a check. Pure native scoped tests remain unsupported —
the wrapper does not intercept them. Do not document or rely on those
selective forms.

For a name-scoped view, use the owner-filtered full render instead:

```sh
scripts/flate.sh build ks opencode -n llm
scripts/flate.sh build hr opencode -n llm
```

The wrapper intercepts `build ks <NAME> -n <NS>` / `build hr <NAME> -n <NS>` —
name first — and `diff ks|hr --path-orig <dir>` into full-render helpers.
Ordering matters: `build ks -n <NS> <NAME>` or the namespace-only form falls
through to native Flate, which this repository does not accept as validation:

* `build ks <NAME> -n <NS>` → `scripts/flate-render-ks.py` renders the complete
  tree (including Secret/CRD kinds when `--skip-kinds ''` is passed), then
  filters docs by the `kustomize.toolkit.fluxcd.io/name` +
  `kustomize.toolkit.fluxcd.io/namespace` owner labels.
* `build hr <NAME> -n <NS>` → `scripts/flate-render-ks.py --kind hr` renders the
  complete tree (`build all`), keeps chart-produced objects (provenance via the
  `helm.toolkit.fluxcd.io/name`, `helm.sh/chart`, `chart` labels), and then
  filters by the `helm.toolkit.fluxcd.io/name` +
  `helm.toolkit.fluxcd.io/namespace` owner labels. This is the same
  full-render Helm path `diff hr` uses. Pure native `build hr` returns zero
  objects in this tree — Flate 0.8.0 discovers HelmReleases only through static
  forward references and misses the HelmReleases nested inside Kustomizations —
  so the unscoped `build hr` native form is not accepted either. A full-render
  filter for unscoped `build hr` is being finished and will be documented here
  once it lands; until then use the full test or the named form.
* `diff ks|hr --path-orig <dir>` → `scripts/flate-diff.py` renders both sides
  with the same current-tree offline inputs and diffs the normalized outputs.
  `diff ks` renders both sides as the complete Kustomization output; `diff hr`
  renders both sides as the complete tree but keeps chart-produced objects only.
  The wrapper rejects `--base`/`-n`/`--namespace` on this path.
* The full `test` and unscoped `build ks` keep native Flate full-tree rendering
  (that is what the CI gate and the 232-check gate exercise); they are not
  name-scoped renders — do not substitute them for `build ks <NAME> -n <NS>` as
  evidence of a name-scoped render.

The wrapper needs Bash, Python 3.11+ with PyYAML 6.0.3, and the pinned Flate
binary. It searches `FLATE_BIN`, PATH, then `~/.local/bin/flate`. The OpenCode
image and CI install the same checksum-pinned release. On Linux,
`python3 scripts/install-flate.py` can install the verified binary to the
writable user bin directory. No 1Password, Docker, or workstation keyring is
required — local rendering never touches 1Password or Kubernetes credentials.
The currently verified binary in this environment is `~/.local/bin/flate`
(0.8.0); `mise install aqua:home-operations/flate` is the workstation path.

## Inputs and coverage

`scripts/flate-inputs.py` constructs reference-only `cluster-settings` Secrets
for every namespace declared by `kubernetes/flux/cluster`. Public topology comes
from `kubernetes/flux/meta/cluster-settings.yaml`; the small `flate-inputs.yaml`
file supplies synthetic domain, email, username, and tunnel values. Namespace
aliases are resolved as YAML, so adding a namespace requires no copied fixture.
The generated files live in a temporary directory removed after the command.
This directory is outside the deployed Flux resource graph.

There are no real credentials in these inputs and no calls to 1Password or the
Kubernetes API. Referenced chart and Git sources still require network access;
private sources may need their own registry/source credentials. SOPS ciphertext
is not decrypted. These outputs are previews, not production manifests to apply.

Strict substitutions reject undefined variables without defaults. The wrapper
also rejects diagnostics for omitted Helm values, unresolved substitutions,
suppressed diffs, missing CRDs, unavailable source credentials, and offline
input providers. `StaleValues` warnings remain visible and are not missing-input
failures. Both previously excluded releases, `pocket-id-operator` and
`cloudflare-ddns`, are included rather than deselected.

Flate normally omits Secret and CRD objects from output. For a complete object
inventory use `--skip-kinds ''`; this does not obtain production secret values.
Supplied objects do not appear as standalone render targets, but referenced
values can appear inside rendered workloads. Output filtering is not redaction.

The wrapper aligns Helm with the public Kubernetes version, disables OCI chart
digest tracking as the cluster does, and limits concurrency to four. Flate CLI
flags override environment defaults. Additional `--supply` files are supported
for reviewed dummy inputs; do not replace missing values with blanket skips.

## Diffs and CI

`--path-orig` accepts a baseline directory **that is a git-colocated checkout**
(a GitHub checkout, or `jj git clone --colocate`). Flate resolves the Flux
manifest paths relative to the repository history it can discover, so a
plain jj workspace (no `.git`) fails with a path-resolution error such as
`kustomization path is not a directory ... stat kubernetes: file does not
exist`. A plain `jj workspace add` directory is not a valid baseline. No
native `--base` support exists in the full-render diff helper; the helper
rejects `--base` (and `-n`/`--namespace`) — use `--path-orig` with a
colocated baseline checkout.

Both diff sides receive the **same** synthetic/reference-only inputs, derived
from the **current** tree by `scripts/flate-inputs.py` plus the small
`kubernetes/validation/flate-inputs.yaml` file. The baseline contributes its
`kubernetes/flux` manifests only; the current repo supplies the helper script,
the inputs, and the diff logic. This isolates manifest changes, but it does not
simulate changes to production secrets or the rollout effects of changed
topology values, and a baseline-side topology change that alters the inputs
(for example a new namespace) is not represented — review the public topology
manifest diff itself. Helm renders a fresh install, not live release history;
admission, drift, and rollout checks remain separate.

The Flate binary search order and behavior are identical on both sides; the
two renders only differ in the flux manifests at their two paths.

The gate lives in `.github/workflows/flate.yaml` with summary job id
`flate-status` and check name `Flate Success`. The legacy `flux-local`
filename, job id, and `Flux Local Success` check name were retired on
2026-11-28; any ruleset must require `Flate Success` instead.
Full diffs and diagnostics are retained as artifacts; PR comments are limited
to 10,000 bytes with a truncation notice. Render failures and partial-render
diagnostics fail validation, regardless of whether the diff has output.

Run helper regression checks with:

```sh
python3 -m unittest discover -s scripts -p 'test_flate*.py' -v
```

## `kubernetes/validation/flate-inputs.yaml`

Synthetic render inputs only. Never apply generated fixture Secrets to a cluster.
Public topology and Kubernetes version come from flux/meta/cluster-settings.yaml.
These fill the fields that production obtains from outside the repository.

