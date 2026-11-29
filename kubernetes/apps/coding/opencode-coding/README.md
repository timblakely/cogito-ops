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

## What separates it from the admin agent

| Surface | Admin (`llm/opencode`) | Coding (`coding/opencode-coding`) |
| --- | --- | --- |
| Namespace | llm | coding |
| Claims | opencode-home/-workspace | opencode-coding-home/-workspace |
| Server passwords | `opencode-server`, `paseo-server` → vault items `opencode`, `paseo` | `opencode-coding-server`, `paseo-coding-server` → vault items `opencode-coding`, `paseo-coding` |
| LiteLLM keys | `litellm-key-opencode{,-subscription}` (role-opencode*) | `litellm-key-opencode-coding{,-subscription}` (role-opencode-coding*), consumed via the 1Password copy because Secrets do not cross namespaces |
| Model scopes | five local + eight subscription aliases | identical lists, disjoint credentials (tests pin both sides) |
| Cluster identity | `opencode-reader` SA, investigator ClusterRole, kubeconfig, flux MCP bridge | **none**: no SA/RBAC objects, `automountServiceAccountToken: false`, no kubeconfig, no token projection |
| MCP servers | flux bridge, camofox (shared browser login), ToolHive `agents` fleet gateway | **none** (`mcp.servers` is explicitly empty) |
| GitHub | GitHub App token, `contents: write` + `workflows: write` | **read-only**: same App/key source, ESO `GithubAccessToken` generator scoped to `contents: read`; private key Secret is generator-side only, never mounted; repository-scoped helper copied from the admin pattern |
| Network egress | unrestricted | CoreDNS + litellm:4000 (pod-selector-scoped) + **public web 80/443**, with every cluster/LAN/link-local/tailnet range explicitly excepted |
| Network ingress | unrestricted | envoy-internal data-plane pods only, 4096/6767 |
| UI auth | Pocket ID client `opencode` | Pocket ID client `opencode-coding`, own minted Secret |
| Paseo catalog | lead + worker profiles | single profile; no `opencode-worker`, no gateway URLs |

## The egress boundary, concretely

Public-internet HTTP/HTTPS is required for the job — package registries,
archives, GitHub — so the rule is *subtraction*, not denial:

- **Allowed**: DNS from CoreDNS pods only; `litellm` pods on 4000 only (the
  podSelector, not the llm namespace — the admin agent's 4096/6767, the
  anonymous ToolHive fleet gateway, the flux-ops proxy, camofox are all
  outside it); TCP 80/443 to `0.0.0.0/0` minus the except list.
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

- **No publishing authority.** Coding clones and builds; it cannot push
  (read-only token, `git push` denied, and `jj git push` would fail at GitHub
  anyway). Publication stays with the admin track / a human until repo-scoped
  branch permissions can be enforced — documented, not faked.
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

## Verification

Static guards: `services/opencode/test_coding_isolation.py` (runs in the
opencode-image CI job's unittest discovery). Render gate:
`scripts/flate.sh test` plus `scripts/flate.sh build ks opencode-coding -n coding`
(known substitution vars render; strict substitutions pin `${CLUSTER_CIDR}` /
`${LAN_CIDR}` usage).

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

