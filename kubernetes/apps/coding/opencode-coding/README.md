# Coding agent (opencode-coding / paseo-coding)

A second OpenCode+Paseo pair with the **same served models** as the admin agent
but **no cluster-administration capability**, and with the **autonomy it needs
to work unattended**: it can clone dependencies, build, and test without
waiting for a human. The split is about what it can reach *inside* — not about
crippling ordinary development work.

```text
Browser/Paseo client -- HTTPS/WS --> opencode-coding.<domain>  (Pocket ID OIDC)
                                     paseo-coding.<domain>     (daemon password)
                                          |
                                    Paseo daemon :6767
                                          |
                                    OpenCode :4096 (loopback, same pod)
                                          |
                    opencode-coding-home / opencode-coding-workspace (own claims)
                          |                        |
              LiteLLM keys, net-allowed     public web 80/443 (deps, GitHub
                          v                  clone via read-only App token)
                  litellm.llm:4000
```

## Building and testing things

Ordinary builds and tests run natively in this sandbox with the installed
GCC/G++, CMake/CTest, Ninja and Python; the coder owns the source, build
directories, logs and processes. Start with `services/opencode/README.md`
(“Ordinary native builds start here”). A published copy is readable from the
coding checkout with `jj git fetch --remote origin` followed by
`jj file show -r main@origin services/opencode/README.md`; fetch updates refs,
not the working copy, and unrelated work must not be rebased or reset. BuildKit
and the handoff receipt flow are only for a user-requested image build or
rollout, not for source compilation.

## What separates it from the admin agent

| Surface | Admin (`llm/opencode`) | Coding (`coding/opencode-coding`) |
| --- | --- | --- |
| Namespace | llm | coding |
| Claims | opencode-home/-workspace | opencode-coding-home/-workspace |
| Server passwords | `opencode-server`, `paseo-server` → vault items `opencode`, `paseo` | `opencode-coding-server`, `paseo-coding-server` → vault items `opencode-coding`, `paseo-coding` |
| LiteLLM keys | `litellm-key-opencode{,-subscription}` (role-opencode*) | `litellm-key-opencode-coding{,-subscription}` (role-opencode-coding*), consumed via the 1Password copy because Secrets do not cross namespaces |
| Model scopes | five local + eight subscription aliases | identical lists, disjoint credentials (tests pin both sides) |
| Cluster identity | historically named `opencode-reader` SA, now explicitly cluster-admin; kubeconfig and flux MCP bridge | **none**: no SA/RBAC objects, `automountServiceAccountToken: false`, no kubeconfig, no token projection |
| MCP servers | flux bridge, camofox (shared browser login), ToolHive `agents` fleet gateway | **none** (`mcp.servers` is explicitly empty) |
| GitHub | GitHub App token, `contents: write` + `workflows: write` | **read-only**: same App/key source, ESO `GithubAccessToken` generator scoped to `contents: read`; private key Secret is generator-side only, never mounted; repository-scoped helper copied from the admin pattern |
| Image builds | trusted manual builder | dedicated rootless BuildKit over mTLS:1234; scoped coding Zot push identity, no `ci` credential |
| Rollout | trusted jj publication and Flux administration | authenticated receipt/status API only; separate trusted dispatcher and admin validate the policy-bound image edit |
| Network egress | unrestricted | CoreDNS + selected LiteLLM:4000, BuildKit:1234, handoff broker:8080, embeddings-server:8080 and Zot:8080 pods + **public web 80/443**, excluding private/management ranges |
| Network ingress | unrestricted | envoy-internal data-plane pods only, 4096/6767 |
| UI auth | Pocket ID client `opencode` | Pocket ID client `opencode-coding`, own minted Secret |
| Paseo catalog | lead-neon + worker profiles | the same Neon Lead + worker bundles, generated from the same shared source; role notes carry no gateway URLs |

## Shared Paseo profiles

Both OpenCode hosts run the same managed Paseo bundles. Kustomize generates the
`opencode-profiles` ConfigMap in `llm` and `coding` from one source --
`services/opencode/profiles/profiles.json` plus `lead-system-prompt.md` -- and
this namespace's `paseo-role-config.yaml` holds only the coding role overlay: the
`lead-neon` and `worker` `profileNotes` and a `removeProfiles` list. The
`configure-paseo` initContainer mounts the shared files read-only at
`/etc/opencode/profiles` and the overlay read-only at `/etc/paseo/role.json`, and
`configure-paseo.py` merges them into `/home/opencode/.paseo/config.json` before
the daemon starts. The `coding` profile an operator saved earlier is not managed
by the shared source, so it survives the merge untouched.

One visible consequence of adopting the shared source: the shared plugin block
enables the `lead-defaults` plugin on both hosts, and this host's previous managed
template enabled only the GenUI plugin. After adoption, a fresh session on the
`antigravity` provider launches as Neon Lead -- the plugin fills `model`, `modeId`,
`thinkingOptionId`, `providerOptions` and prepends the Lead mandate, and the
carried-over `coding` profile keeps its id but no longer claims the default. That
is the intended shared-profile design: delegated fresh sessions start as Lead.
Sessions that explicitly pick `coding` or any other profile behave exactly as
before. The adoption acceptance check is a fresh session's launch log line
`[lead-defaults] provider=antigravity profile=lead-neon applied=…` whose `applied` list
joins the keys `model`, `modeId`, `thinkingOptionId`, `providerOptions` and
`systemPrompt` with `+`.

The older `paseo-config.yaml` in this directory is the frozen legacy seed --
historical and rollback material only, DO-NOT-EDIT. It keeps the full managed
template that images predating the shared source seeded from and is still
generated here so a revert restores the previous seed byte for byte (pinned by
sha256 in `services/opencode/test_paseo_seed_pins.py`, and it must keep seeding
exactly the unmanaged `coding` profile), but a migrated pod does not mount
it; the overlay is a separate object so that no ConfigMap a running pod is reading
ever changes meaning mid-rollout.

Sharing the bundles does not share authority. The catalogue here is the same set
of model rows the OpenCode config advertises, but `opencode` and `opencode-worker`
are the only enabled providers, `mcp.servers` stays empty, the relay stays
disabled, and no gateway, cluster or browser endpoint appears in the shared
source, the overlay or the role notes: the Lead notes tell workers to use the
native OpenCode tools on this pod, and the administration overlay is where the
fleet-gateway guidance lives. The `coding` profile an operator saved earlier is
not managed by the shared source, so the merge leaves it in place untouched;
retiring it is a `removeProfiles: ["coding"]` edit in this overlay, whose list
applies to this namespace only — the shared source's own top-level `removeProfiles`
would delete the same profile on both hosts and must stay empty.
`test_coding_isolation.py` asserts the shared source renders the expected catalog
with none of those strings, that both mounts reach `configure-paseo` only, and that
this namespace's overlay carries no administration guidance. Editing the shared
source or this overlay restarts the coding pod through the Reloader and ends its
Paseo sessions; rollout ordering against the administration host is documented in
`kubernetes/apps/llm/opencode/app/README.md`.

## Coding pod resources

The `main` container asks for 8 CPUs and 16Gi memory and has a 64Gi memory limit
but no CPU limit. Requests are the scheduler's floor; the memory limit is a hard
ceiling, while the absent CPU limit leaves CPU able to burst above 8 cores. The
`paseo` sidecar keeps its 100m/256Mi request and 2Gi limit. The pod therefore
requests 8.1 CPUs and 16.25Gi and can use up to 66Gi memory in total. Keep these
values in `services/opencode/test_coding_isolation.py` so request-versus-limit
semantics and the uncapped CPU boundary cannot drift silently.

## The egress boundary, concretely

Public-internet HTTP/HTTPS is required for the job — package registries,
archives, GitHub — so the rule is *subtraction*, not denial:

- **Allowed**: DNS from CoreDNS pods only; `litellm` pods on 4000 only (the
  podSelector, not the llm namespace — the admin agent's 4096/6767, the
  anonymous ToolHive fleet gateway, the flux-ops proxy, camofox are all
  outside it); dedicated `coding-buildkit` pods on 1234; only
  `llm/opencode-handoff` and `llm/embeddings-server` pods on 8080; only
  `cluster-infra/registry` pods on 8080; TCP 80/443 to `0.0.0.0/0` minus the except list. These are separate
  namespace/pod-selector exceptions, not general access to those namespaces.
- **Excepted from the internet rule** (verified against live topology
  2026-11-29): `${CLUSTER_CIDR}` (10.42/16 pods), `10.43.0.0/16` Service
  ClusterIPs (from `talos/machineconfig/base.yaml.j2` — this also closes the
  pre-DNAT hole so no Service IP, kube API included, can ride the web rule),
  `${LAN_CIDR}` (192.168/16: every node is 192.168.42.x with **no ExternalIP
  and no public node endpoint** — verified via read-only `kubectl get nodes`;
  kube-api LB `192.168.69.120:6443`, both gateway LBs, UniFi, backup NAS),
  `169.254.0.0/16` (TB_RING + link-local/metadata), `100.64.0.0/10`
  (Tailscale/CGNAT management plane).
- **Still refused**: the Kubernetes API (ClusterIP + LB paths), every
  node/hostNetwork management surface, the admin agent and fleet gateways,
  1Password Connect, observability. TCP 22 stays closed: coding holds no SSH
  credential; GitHub auth is the App token over HTTPS.

Native `NetworkPolicy` ipBlock+except enforces this on Cilium (post-DNAT
evaluation; the Service-CIDR except covers the other evaluation order). If a
future Cilium version shows ipBlock drift for this shape, the drop-in is a
CiliumNetworkPolicy `toCIDRSet` — a demonstrated-cause change.
`services/opencode/test_coding_isolation.py` does not trust the YAML's shape:
it substitutes the real `${CLUSTER_CIDR}`/`${LAN_CIDR}` values and requires
**every IPv4/CIDR published in `cluster-settings.yaml`** plus the Talos
Service CIDR to fall inside the except set, while GitHub's public range stays
reachable.

## GitHub: read-only, key never on the pod

`github-app.yaml` reuses the admin App (`matrix-github-app` vault key, App
4906005 / installation 160792836) through ESO's `GithubAccessToken` generator
— the same in-repo-proven schema — but with `permissions: {contents: read}`
and nothing else. GitHub downscopes installation tokens to the requested
subset, so the projected credential cannot push even though the installation
can, and `workflows` is absent from it entirely. The App **private key
Secret exists only for the generator; no container mounts it** (asserted
structurally). The pod gets the rotated token file plus the admin pattern's
repository-scoped credential helper (`cogito-ops` over https only), and the
agent's permission rules deny `git push` on top. `kubectl` has no deny rule:
with no token and no route it is structurally inert, and a rule would only
add scanner friction to legitimate build/test commands.

## Known limits (deliberate, not oversold)

- **No GitHub publishing authority.** Coding clones and builds; it cannot push
  (read-only token, `git push` denied, and `jj git push` would fail at GitHub
  anyway). It can publish candidate images under `timblakely/coding/**` and
  request only explicitly authorized image rollouts. Repository publication
  remains an admin action, not a branch-scoped coding token.
- **Not a sandbox inside the pod.** The unattended shell runs as the same uid
  as the agent with the read-only token and model keys mounted; the walls are
  the absent credentials plus the policies, not OpenCode's permission rules.
- **Same fate-sharing as admin**: same node (kristeva), same Kopia backend
  (distinct identity/paths), same LiteLLM backends (parallel caps halved).
- **First-deploy ordering**: keys land in 1Password via the litellm KS, then
  this namespace's ExternalSecrets pull them (5m refresh); the KS's
  `dependsOn litellm|llm` gates the start. `CreateContainerConfigError` on
  the first sync is self-healing — do not pre-seed Secrets by hand.
- **Node public endpoints**: none exist today; if a node ever gains a public
  interface, add its /32 to the egress except list (tests will not catch
  cluster drift, only file drift).
- **Pocket ID usergroup** is `tim` — same human, separate client/cookies; the
  boundary is credential-shaped, not person-shaped.

## Builds and bounded rollout requests

See [the handoff implementation and usage guide](../../../../services/opencode/handoff/README.md)
for the mounted client commands, provisioning, receipts, failure inspection and
acceptance checklist. `buildctl` is installed from a digest-pinned image. The
dedicated daemon uses its own rootless user namespace, not `hostUsers: false`
(nested mappings failed preflight), and has 4 CPU/8Gi limits and a 25Gi cache.
`--oci-worker-no-process-sandbox` and Unconfined seccomp/AppArmor weaken build
isolation intentionally inside that dedicated pod; it is not privileged and
mounts no agent workspace, API identity or administration secrets.

Uploads use the exact Zot Service over HTTP:8080 rather than opening internal
Envoy:443 and its unrelated admin routes. This trusts cluster transport for the
scoped registry credential and layers. The coding identity has no delete grant
or writes outside `timblakely/coding/**`; Zot currently permits authenticated
default reads under `timblakely/**`. The receipt's source SHA and snapshot hash
are provenance assertions, not independent build attestation.

The trusted policy extension permits the actual coding host's `opencode-coding`
HelmRelease image rollout (`opencode-coding-iteration`, candidate repository
`registry.timblakely.com/timblakely/coding/opencode-cogito`) alongside
`coding-preview` (`coding-preview-iteration`). Both are standing narrow grants
with no scheduled expiry. Administrators revoke target authority through policy
changes or submitter access through handoff credential rotation; active request
outcomes still require inspection. Temporary grants may supply an optional
expiry, enforced fail-closed when present. The preview pod alone has no mounted secrets or API token,
nonroot/read-only execution and default-deny ingress/egress; the coding host
keeps its existing coding-scoped credentials and networking unchanged.
A separate dispatcher holds the admin API password;
coding can only submit and inspect typed requests through the durable broker.
The trusted admin helper checks current desired/live images, registry digest,
full Flate validation and publication of exactly the same tree from a
request-private jj repository/store (no shared main bookmark or overlay
validation clone), exact Flux revision, running pod digest and HTTP smoke. The
smoke client is trusted admin `urllib` through `kubectl port-forward`, not a
candidate utility. Actual coding-host rollout validates the shared image for
`configure-paseo`, `main` and `paseo`, leaving `install-buildctl` unchanged. It
requires exact live HelmRelease/Deployment preconditions, current-generation
HelmRelease Ready, every selected init/runtime digest and authenticated
`/api/info` on 4096 using the coding Secret only in admin memory. Preview
candidates retain `/bin/busybox` and provide `/tmp/index.html` serving `/` on
8080; no candidate `wget` is required.
Failed/ambiguous writes require inspection, not automatic retry. Only an
explicit broker admin resolution with nonblank inspection evidence clears
`needs-inspection`; unrelated targets can still progress. No admin OpenCode or
arbitrary production rollout grant is implied. Checkpoint receipt, full payload
and deterministic request ID before coding-host submission: the submitting pod
will restart. Track status from a new coding session or admin, with decisive
verification outside that pod. Preview success is not evidence that an actual
coding OpenCode rollout passed; the real build-and-roll test needs its own
observed evidence.

## Verification

Static guards: `services/opencode/test_coding_isolation.py` (runs in the
opencode-image CI job's unittest discovery). Render gate:
`scripts/flate.sh test` plus `scripts/flate.sh build ks opencode-coding -n coding`
(known substitution vars render; strict substitutions pin `${CLUSTER_CIDR}` /
`${LAN_CIDR}` usage).

These are validation commands, not a claim that the new build/handoff path has
passed live acceptance. Record actual network denials, authenticated builds,
policy checks and exact rollout evidence separately.

## `kubernetes/apps/coding/opencode-coding/kustomization.yaml`

Both claims hold state that cannot be re-derived: the coding agent's HOME
(model config, session history, the Paseo tool-bridge plugin) and the
workspace its sessions edit. Multi-claim variant, so no phantom
${APP}-named claim is generated alongside the two real ones. Same backup
backend as the admin agent, but a distinct kopiur identity (see app/kopiur.yaml).

Cross-namespace ordering. The admin agent reads litellm-key-opencode as an
in-namespace Secret; the coding agent instead pulls its own keys from the
1Password copy the litellm Kustomization's PushSecrets file, because
Secrets cannot be shared across namespaces and the coding boundary must
not gain any access to llm-namespace objects. That vault hop only resolves
once the LiteLLMVirtualKeys have been issued AND their PushSecrets synced,
which is exactly what the litellm Kustomization gates with wait: true.
Without this dependsOn, a first deploy starts the coding pod against
Secrets that cannot exist yet.

Tool-request inbox. Sessions here may submit `{catalog_id, version, purpose}`
to `http://inbox.inbox.svc.cluster.local:8443/v1/requests` using the
audience-bound identity token projected at `/var/run/secrets/inbox/token`,
and poll `GET /v1/requests/<id>` with the same token; nothing else about the
inbox is reachable, and enforcement lives entirely server-side.

That route was until now discoverable only from this file: a session found the
projected token with nothing naming its purpose, so `/etc/opencode/inbox/` now
carries the same `client.py` and `README.md` the sandbox needs — the submit and
status commands, the three-field schema, the closed catalog location, the
status vocabulary (`submitted`, `eligible`, `released`, `dispatched`, `done`,
`policy-deny`, `evaluator-deny`, `operator-held`, `expired-hold`), and the
dedupe rule (`principal` + canonical request hash, so an identical resubmission
returns the same `request_id`). The client re-reads the projected file per call
and never echoes it. Discovery is also in the coding lead's profile notes,
because `configure-paseo.py` bakes notes at container start: both halves land
together, and this Deployment carries `reloader.stakater.com/auto: "true"`, so
the ConfigMap change rolls the pod. Sequence it against in-flight coding turns.
