# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/coding/opencode-coding/app/externalsecret.yaml`

Coding agent's own OpenCode server password. Same generator and lifecycle as
the admin agent's (ClusterGenerator `cnpg-pass-generator`, refreshPolicy
OnChange so the value is minted once and kept), but a SEPARATE Secret and a
separate 1Password item: recovering or rotating the coding credential must
never touch the admin agent's login.

File the generated password away in the vault so it survives a cluster
rebuild and so a human can log into the coding UI without reading a Secret.
updatePolicy Replace keeps the vault tracking the live value; deletionPolicy
None means removing this manifest never destroys the vault entry.

If this PushSecret reports an error rather than Synced, the 1Password Connect
account could not create the `opencode-coding` item in the kubernetes vault —
the password is still authoritative in the in-cluster Secret:
  kubectl -n coding get secret opencode-coding-server -o jsonpath='{.data.server-password}' | base64 -d


## `kubernetes/apps/coding/opencode-coding/app/gateway-auth.yaml`

Gateway authentication for the coding dashboard, following the internal
dashboard convention (Pocket ID usergroup -> OIDC client -> SecurityPolicy on
the route), as in ../llm/opencode/app/gateway-auth.yaml. Separate client and
separate minted Secret (`opencode-coding-oidc`) so a session cookie or a
client-credential leak on one UI does not open the other.

Same three-plain-resources shape as the admin app on purpose:
components/kustomize/pocket-id adds the operator-minted Secret to the
Kustomization's postBuild substituteFrom, and a first-time deploy cannot
resolve a Secret the operator has not created yet — the substitution runs
before anything is applied. The `opencode-coding-oidc` Secret below is minted
by the Pocket ID operator from the client CR (ownerRef) and consumed by the
SecurityPolicy at the gateway, never by postBuild.


## `kubernetes/apps/coding/opencode-coding/app/github-app.yaml`

Read-ONLY GitHub credentials for the coding agent. Same App and same
private-key source as the admin agent (kubernetes/apps/llm/opencode/app/
github-app.yaml: vault item matrix-github-app, App 4906005 / installation
160792836, repository cogito-ops), and the same External Secrets mechanism
(ESO's built-in GithubAccessToken generator — not an invented schema; the
admin file is the in-repo proof it exists). The difference is the token
permission scope: ESO asks GitHub for `permissions: {contents: read}` when
minting the installation token, so the projected credential can clone and
fetch cogito-ops and nothing else. GitHub downscopes installation tokens to
the requested subset, so even though the installation itself holds
contents:write/workflows:write (admin publishing needs those), a leaked
coding token can never push, and workflows is not even present on it.

Key placement per the isolation contract: the App PRIVATE KEY lands as
Secret `opencode-coding-github-app-auth` in THIS namespace for the ESO
generator to consume — ESO mints tokens from outside every pod, and the
coding HelmRelease mounts ONLY the resulting token Secret. The private key
is never mounted into the agent runtime, so the unattended shell cannot
sign its own tokens with broader permissions. (Contrast: no pod anywhere
mounts *-app-auth; this namespace mirrors how the llm one already works.)

The whole point of the file: read. No contents:write, no workflows at
all — services/opencode/test_coding_isolation.py pins this map exactly,
so widening it is a loud, deliberate edit and not a slip.

The helper rereads the projected file; rotation must not kill turns.


## `kubernetes/apps/coding/opencode-coding/app/helmrelease.yaml`

NO serviceAccount block: the pod runs on the namespace `default` SA,
and pod.automountServiceAccountToken below keeps even that identity
off the filesystem. There is deliberately no Role anywhere in this
namespace for a token to escalate through.

Same reasoning as the admin agent: LiteLLM keys re-issue and server
passwords regenerate without the Deployment template changing, and
secretKeyRef is resolved once at container start.

Shares the big host with the admin agent: model serving is remote,
and this is where the room to clone/build/test lives. The two pods
share only a node, never a claim, Secret, or network path.

The load-bearing line for "coding shell unattended, but not an
cluster principal": no token is projected, so no process in this
pod — including the unattended shell — holds any API identity.

Serve on all interfaces so the internal gateway can route it;
the ingress NetworkPolicy admits only envoy-internal proxies.

OpenCode always protects the server with HTTP basic auth; v2
reads OPENCODE_PASSWORD and honours the v1 name, so both come
from this app's own generated Secret.

Username is fixed to `opencode` by the server; spelled out so
the credential shape is obvious next to the password.

The coding agent's OWN LiteLLM keys (scopes mirror the admin
agent's, credentials are disjoint — see the virtualkey files
and litellm-keys-externalsecret.yaml for the routing note).

/api/info answers 401 without credentials, so an HTTP probe
proves nothing without embedding the password. TCP is the honest
gate: the listener only exists once the server is up.

Lower ceiling than the admin agent's 16Gi: the coding track
starts modest on the same 123 GiB host and raises only with
demonstrated need. No CPU limit.

Writable surfaces are the two claims plus /tmp; the binary and
its provider packages live under $HOME on the home claim,
seeded from the image (no runtime downloads).

Vite-style Host allowlist (the daemon's hostnames.js): localhost,
*.localhost and IP literals are always in; this adds exactly the
coding UI's hostname. The admin app additionally whitelisted an
in-cluster svc name for the ToolHive fleet gateway to dial it —
the coding daemon has NO in-cluster driver by design, so no
second entry exists here.

No relay, no extra hosts: everything this catalog can start
lands in this pod. (Same control as the admin daemon; the
coding split means it also cannot inherit admin host state.)

Directory projection preserves kubelet's atomic rotation, and
this Secret opts out of Reloader (see github-app.yaml) so a
30-minute token refresh never restarts the agent. NOTE: this
is the ONLY GitHub object the pod sees — the App private key
Secret (opencode-coding-github-app-auth) stays ESO-side.

/etc/opencode is the managed system config directory, which
outranks user and project config — the project checkout in
/workspace cannot talk the agent out of these settings.


## `kubernetes/apps/coding/opencode-coding/app/kopiur.yaml`

Minted in-namespace by the shared volsync component (${APP}-volsync-
secret with APP=opencode-coding) from the `volsync-template` vault
item — the same wiring the admin agent uses, one Secret per app.

The physical repository already exists and is shared by every app pointed at
this backend - adopt it, never (re)initialize.

One physical repo, one maintenance owner: storage/shared's managed
Maintenance runs quick-6h / full-daily for every Repository CR on this
backend. Enabling it here too would fight over the lease.

One SnapshotPolicy + one SnapshotSchedule per claim, NOT one policy with two
sources: the measured two-source failure (a single Snapshot with no
sourceIndex, silently resolving to sources[0] while the larger claim is
skipped with the policy still reporting Ready) is documented in
../../../llm/opencode/app/kopiur.yaml. One recipe per claim is the pattern
every backed-up app here runs.

The claims are this app's OWN (opencode-coding-home/-workspace). Distinct
kopiur identity (username opencode-coding, hostname coding) so the coding
agent's history can never be restored into, or overwritten from, the admin
agent's snapshots.

Offset from both the fleet's :00 movers and the admin agent's :30: at
:15 the shared Kopia repository sees one mover at a time here.


## `kubernetes/apps/coding/opencode-coding/app/litellm-keys-externalsecret.yaml`

The coding agent's LiteLLM credentials, consumed across the namespace edge.

These are the keys declared as LiteLLMVirtualKeys in
../../../llm/litellm/app/virtualkeys/opencode-coding*.yaml. The operator
mints them in the llm namespace and that app's PushSecrets file each one at
the 1Password `litellm` item (LITELLM_OPENCODE_CODING_API_KEY,
LITELLM_OPENCODE_CODING_SUBSCRIPTION_API_KEY). A Secret cannot be consumed
from another namespace, and granting the coding stack any read on the llm
namespace would defeat the point of the split — so the credential travels
the same vault route a workstation client uses (cf. the LITELLM_HERMES_API_KEY
route in AGENTS.md), landing here as a coding-namespace Secret with the
admin key names kept disjoint (`litellm-key-opencode`/`-subscription` are
never referenced from this namespace).

refreshInterval 5m rather than the 1h used for slowly-rotating pull
credentials: after first deploy the keys exist in the vault within a minute
of the litellm KS going Ready (its PushSecrets react to Secret events); the
only remaining lag is this pull, and 5m keeps the coding KS's first health
check from parking on CreateContainerConfigError through a full sync
interval. The KS also declares dependsOn litellm|llm so this pull never
races key issuance.

These reads grant NO LiteLLM admin capability: they resolve exactly these
two properties of one item, and the keys themselves are ordinary virtual
keys with fixed model scopes.


## `kubernetes/apps/coding/opencode-coding/app/networkpolicy.yaml`

Egress boundary for the coding agent pod.

A NetworkPolicy only restricts pods it selects, and only this pod carries the
label pair below (app-template sets both), so the admin agent in llm and every
other workload are untouched. The coding agent exists to clone, build, and
test unattended, so it MUST reach public dependency hosts and GitHub over
HTTPS — a blanket deny would defeat the autonomy this track is for. The
boundary is therefore expressed as subtraction: the internet, minus every
private, cluster, and management path.

Seven rule groups (NetworkPolicy ORs them):

  1. DNS — CoreDNS only (kube-system, k8s-app=kube-dns, 53). Labels verified
     against live pods; upstream resolution leaves from the CoreDNS pod, not
     this one.
  2. The LiteLLM gateway — llm-namespace `app.kubernetes.io/name: litellm`
     pods on 4000 ONLY (labels verified live). This is the careful part of
     "no broad allow to llm": the podSelector excludes the admin agent's
     4096/6767, the anonymous ToolHive fleet gateway (4483), the flux-ops
     proxy (8080), camofox, open-webui, llmkube lanes — everything else that
     namespace hosts.
   3. Dedicated coding BuildKit pods on 1234 (mTLS), not a general container
      daemon or host socket.
   4. Only llm/opencode-handoff broker pods on 8080, authenticated with the
      coding submit/status token. No route to the privileged dispatcher or
      admin OpenCode API is granted.
   5. Only llm/embeddings-server pods on 8080 for the embeddings health/API
      endpoint.
   6. Only cluster-infra/registry pods on 8080 for direct Zot HTTP uploads. A
      broad internal Envoy:443 exception would expose unrelated admin routes;
      the Service exception deliberately trusts cluster transport instead.
   7. Public web — TCP 80/443 to 0.0.0.0/0 EXCEPT (in priority-free summary,
     the exclusion list below):
       ${CLUSTER_CIDR}   10.42.0.0/16  pod IPs       (talos podSubnets)
       10.43.0.0/16                    Service ClusterIPs (talos
                         serviceSubnets; also closes the pre-DNAT hole — see
                         the enforcement note)
       ${LAN_CIDR}       192.168.0.0/16  nodes + every on-LAN management
                         endpoint: kube-api LB 192.168.69.120:6443, both
                         gateway LBs (192.168.69.x), server/IoT/VPN/trusted
                         nets, UniFi, Synology backup target
       169.254.0.0/16                link-local + TB_RING 169.254.255.0/24
                                     + cloud-metadata-style addresses
       100.64.0.0/10                 CGNAT/tailnet: the Tailscale management
                                     plane (SSH into nodes etc. rides these
                                     addresses; keys live in tailscale/)
     Node addresses were read from the live cluster (read-only, 2026-11-29):
     all seven nodes publish ONLY a 192.168.42.x InternalIP (⊂ ${LAN_CIDR})
     and NO ExternalIP — no node has a public endpoint to route around the
     LAN exclusion. If a node ever gains a public interface, add its /32 to
     the except list here; services/opencode/test_coding_isolation.py pins
     every other concrete address in cluster-settings.yaml against this list.
     TCP 22 is deliberately NOT opened: the coding agent has no SSH
     credential (GitHub auth is the App token over HTTPS); enabling SSH clone
     later means a key AND a port, both explicit edits.

What still refuses, by construction: the Kubernetes API (Service ClusterIP
10.43.0.1:443 is in the excluded Service CIDR; the kube-api LoadBalancer
192.168.69.120:6443 is inside ${LAN_CIDR}; node IPs likewise), every
hostNetwork/nodePort surface (node IPs are LAN-only and excluded), the admin
agent + fleet gateways (llm pods outside the litellm selector), and the
1Password Connect endpoint / observability stack (LAN/pod IPs). Combined with
automountServiceAccountToken: false this is credential AND route absence.

Enforcement notes (why native NetworkPolicy ipBlock is sufficient on this
Cilium cluster, so no CiliumNetworkPolicy was invented here):
  - Cilium enforces ipBlock rules on the post-DNAT destination, so a dial of
    a ClusterIP is checked against the real backend pod's IP. The litellm
    allow still works through Service DNS via its podSelector rule; the
    10.43.0.0/16 except closes the alternative pre-DNAT evaluation shape so
    no Service IP (kube API included) can ride the internet rule either way.
   - Rules OR, so the podSelector allows are unaffected by the except
    list (their pods live inside excluded CIDRs by design).
  - Kubelet tcpSocket probes arrive from node addresses; they are INGRESS
    from LAN, and the ingress policy below does not use ipBlock at all.
    The proven precedent for node-sourced probes surviving these shapes is
    kubernetes/apps/llm/toolhive/flux-ops/networkpolicy.yaml; confirm probes
    on first deploy before blaming policy (CreateContainerConfigError from a
    not-yet-landed key Secret is the likelier first-sync stall, see
    litellm-keys-externalsecret.yaml).
  - Should a future Cilium version demonstrate ipBlock drift for this shape,
    the drop-in equivalent is a CiliumNetworkPolicy toCIDRSet (same 0/0 +
    except semantics, plus identity-aware toEndpoints). That would be a
    demonstrated-cause change, not a speculative one.

Response traffic needs no rules (stateful); loopback between the two
containers is outside NetworkPolicy reach entirely.

Web access is public-only, including private ranges not yet
represented in the current cluster inventory.

Service ClusterIPs — talos/machineconfig/base.yaml.j2
serviceSubnets; no variable exists for this in
cluster-settings, and the test derives it from that file.

Ingress boundary for the coding agent pod: the envoy-internal data plane and
nothing else. Both labels were verified against live pods (the external
gateway's proxies are distinguished by owning-gateway-name=envoy-external and
are excluded; the HTTPRoutes below only reference envoy-internal anyway).

Everything else default-denies: other pods cannot scrape or drive 4096/6767
directly — including anything else in llm, so a compromised in-cluster pod
cannot use the coding daemon as a second pair of hands. Remote Paseo/browser
clients always arrive through the gateway, which is also the only path that
carries the OIDC/password auth. Internet egress being open does NOT create
inbound paths: NetworkPolicy ingress still gates every connection, and the
pod has no hostPort/nodePort/LoadBalancer surface.


## `kubernetes/apps/coding/opencode-coding/app/opencode-config.yaml`

OpenCode's system configuration for the CODING track. /etc/opencode is
OpenCode's managed, machine-wide config directory and outranks user and
project config: what is set here is what the agent runs, and a checkout in
/workspace cannot override it.

The model catalogue MIRRORS the admin agent's
kubernetes/apps/llm/opencode/app/opencode-config.yaml on purpose — same
served aliases, same limits, same capabilities — but on DISJOINT
credentials (litellm-key-opencode-coding / -subscription). services/
opencode/test_coding_isolation.py fails if the two catalogues drift apart,
so a model change is an explicit two-file edit, never a surprise.

The same traps apply as documented at the admin file, in short: this value
is STRICT JSON with no `#` comments (a `#` between keys fails silently);
OpenCode v2 does not discover models for custom providers, so the `models`
maps ARE the picker; the matching LiteLLMVirtualKey scope must carry exactly
these aliases (scope too narrow = key_model_access_denied, too wide = picker
lies); and the two provider blocks must keep DISJOINT key scopes because the
subscription aliases are `mode: responses` deployments and one alias surfacing
on both transports silently drops reasoning items.

WHAT IS DELIBERATELY ABSENT versus the admin config, and why:
  - `mcp.servers` is empty. The admin agent's flux bridge (projected SA token
    + kubeconfig), camofox browser adapter (shared logged-in browser identity)
    and the anonymous ToolHive `agents` fleet gateway are admin capabilities.
    The coding agent gets none of them: no cluster read path, no shared
    browser session, and no route to a gateway that answers with no
    credential. The empty object is written out so a future edit must add a
    server deliberately.
  - no KUBECONFIG/cluster env and no kubectl rule at all: with
    automountServiceAccountToken: false and the egress policy excluding the
    API endpoints, kubectl is structurally inert here, and an explicit deny
    rule would only add shell-scanner friction for legitimate commands that
    merely mention kubectl (building or testing this very repo, for
    instance). `git push` keeps its deny: unlike kubectl it WOULD have a
    reachable target (the read-only token at github.com), so the rule is a
    real second layer against wasted publish attempts — and it does not
    catch `jj git push`, which stays the repo's publish path for tracks
     WITH GitHub write authority; coding has none and hands publication off.


## `kubernetes/apps/coding/opencode-coding/app/paseo-config.yaml` (frozen legacy seed)

DO NOT EDIT. Before the shared profile source existed this ConfigMap was the
coding track's whole Paseo daemon config and `configure-paseo` seeded
`$PASEO_HOME/config.json` from it. Since the coding host adopted merged assembly
it is generated but never mounted: the live config is assembled from
`services/opencode/profiles/profiles.json` (shared with the administration host)
plus this namespace's `paseo-role-config.yaml` overlay, so edits here change
nothing an agent runs. It stays in Git, byte-identical to its last legacy
content, so reverting the adoption change restores the previous seed exactly;
`services/opencode/test_paseo_seed_pins.py` pins its bytes by sha256 and asserts it
still seeds only the unmanaged `coding` profile. Delete it in a later change once
both hosts are verified.

What the host actually runs now, and the boundary decisions behind it:

  - The shared source enables `opencode`, `opencode-worker`, and `antigravity`, and
    supplies the managed `lead-neon` and `worker` launch bundles plus the Lead prompt.
    The worker provider exists so the Lead can launch routine work on a catalogue
    with no native Paseo tools; on this host it means native OpenCode tools
    against this pod only -- there is no gateway URL, no `agents.*` MCP route and
    no fleet endpoint anywhere in the shared source, this namespace's overlay or
    the assembled config.
  - Model catalogues come from `services/opencode/profiles/profiles.json`.
    `models` REPLACES the advertised catalogue (`additionalModels` is the additive
    one), so listing only the cogito aliases drops OpenCode's bundled free-tier
    ids, which exist nowhere in this repo; the list must stay equal to the local
    `cogito` provider block in `opencode-config.yaml`, ids as `<provider>/<alias>`,
    and thinkingOptions must mirror each model's real sendable efforts (`none` where
    listed is a minimum effort, not a hard off). `cogito-sub` remains in OpenCode
    only and is not a Paseo catalogue entry.
    `services/opencode/test_coding_isolation.py` asserts the projection, the
    no-drift mirror and the thinking ladders.
  - Every provider the daemon bundles is enumerated DISABLED: an unnamed provider
    comes up Enabled with its bundled catalogue (measured on the admin host:
    claude/codex/copilot/pi/muse all reported Enabled while listed
    nowhere).
  - `daemon.mcp` and `daemon.relay` come from the shared source and are spelled out
    there, not defaulted: relay off plus zero registered hosts is what keeps this
    catalogue on this pod.


## `kubernetes/apps/coding/opencode-coding/app/paseo-role-config.yaml`

The coding host's only Paseo input of its own: `profileNotes` for the managed
`lead-neon` and `worker` profiles and a `removeProfiles` list. Mounted read-only into
`configure-paseo` at `/etc/paseo/role.json`. Notes are the whole of it -- prompts,
catalogues, plugins and daemon settings are shared, and the fleet-gateway guidance
that the administration overlay carries is deliberately absent here.


## `kubernetes/apps/coding/opencode-coding/app/paseo-externalsecret.yaml`

Coding Paseo daemon's host password. Generated in-cluster with the same
ClusterGenerator as every other generated credential here, pushed to its own
`paseo-coding` vault item so the admin daemon's `paseo` credential is a
disjoint secret (the two daemons are separate hosts in the Paseo client).


## `kubernetes/apps/coding/opencode-coding/app/paseo-gateway.yaml`

Paseo authenticates its API/WebSocket itself (dedicated `paseo-coding-server`
password). Browser OIDC redirects would prevent desktop clients from
connecting, so only the internal gateway serves this route — same shape as
the admin agent's paseo route, separate hostname and separate daemon, so the
laptop Paseo client sees two hosts with two credentials.


## `kubernetes/apps/coding/opencode-coding/app/pvc.yaml`

Application state (sessions, SQLite db, provider packages, plugin cache) and
the working area the coding agent edits. Deliberately SEPARATE claims from
the admin agent's opencode-home/opencode-workspace in llm: the coding agent
must never mount the admin home (browser/session credentials, kubeconfig,
vault-cached state live there) and vice versa. Both are RBD like the admin
pair: the pod is pinned to kristeva anyway, and RBD survives a host rebuild.

Sizes start at the admin agent's proven values; nothing here is re-derivable
from an image, so the claims are what the kopiur policies back up.


## `kubernetes/apps/coding/opencode-coding/app/registry-pull-externalsecret.yaml`

Registry pull credentials for the coding namespace. The shared read-only
pull password (same `registry-template` vault item every app uses) carries
no admin capability — it can pull public images and nothing else — but the
Secret itself is a separate object so deleting or rotating the coding app
cannot disturb the admin agent's pull secret.

## `buildkit.yaml` and `build-access.yaml`

BuildKit runs separately from the agent, as uid 1000 with its own RootlessKit
user namespace. Do not add `hostUsers: false` to the daemon: nested user-ID
mapping failed preflight. The coding agent's own pod can still use that setting.
The pinned rootless BuildKit image uses the OverlayFS snapshotter,
`--oci-worker-no-process-sandbox`, and seccomp/AppArmor Unconfined, with no
privileged container. Builds therefore share the daemon's process sandbox; this
is a bounded dedicated builder, not a per-build hardened isolation guarantee.

The actual-image build exhausted the native snapshotter's 25Gi cache. A
dedicated live preflight on kristeva proved rootless OverlayFS with a real RUN
and image export, without privileged mode or changes to the Unconfined
seccomp/AppArmor settings. OverlayFS avoids per-layer full filesystem copies;
the configured cache remains bounded at 25Gi, without deleting or resizing it.
This validates the snapshotter choice, not a finished actual OpenCode image or
rollout. The end-to-end build still follows publication of this configuration.

The only daemon mounts are its config, its own mTLS server certificate and the
25Gi cache. No agent claims, administration secrets or API token are mounted.
Limits are 4 CPU/8Gi. cert-manager issues the dedicated CA/server/client
certificates; coding's client certificate authenticates `buildctl` on port 1234.
The daemon's egress permits DNS, the exact Zot pods on 8080 and public web,
excluding private/management ranges.

`build-access.yaml` projects `registry-template/CODING_PASSWORD` into a Docker
config for both the public registry name and direct Service upload address. It
is the `coding` identity, not `ci`: read/create/update under
`timblakely/coding/**`, no delete, and no cross-prefix writes. The registry's
current default authenticated read policy also permits reads under
`timblakely/**`. Direct HTTP upload does not provide end-to-end transport TLS;
network policy and the cluster transport are trusted for the credential/layers.
The handoff token comes from `opencode-handoff/CODING_TOKEN`, never the admin
token or admin API password. External Secrets, not a coding vault identity,
handles these projections.

## Build client and handoff mounts in `helmrelease.yaml`

An init container copies `buildctl` from the pinned BuildKit image to an
ephemeral tools volume. The main container sees that binary, client mTLS files,
scoped registry config, coding handoff token and ConfigMap-mounted
`/etc/opencode/coding/client.py`. No build daemon runs in the agent pod.

The client strips common secret/VCS paths from its copied build context;
Dockerfile frontend `.dockerignore` filtering still applies. These filters are
not secret scanning, and the receipt's source SHA/snapshot hash are assertions,
not independent attestation. The policy extension grants `opencode-coding`
(`opencode-coding-iteration`, repository
`registry.timblakely.com/timblakely/coding/opencode-cogito`) as well as the retained
`coding-preview` target. Both are standing narrow grants with no scheduled
expiry. Administrators revoke target authority through policy changes or
submitter access through handoff credential rotation; inspect active requests
separately. Optional expiry is supported for temporary grants and enforced
fail-closed when present. No admin OpenCode or broad production targets are
granted. The broker journals typed
requests, a separate trusted dispatcher holds the admin API password, and trusted
mounted admin code validates and publishes the same tree from a request-private jj
repository/store, then verifies Flux and the running digest. It does not move
a shared main bookmark or validate a separate overlay clone. The HTTP smoke
client is trusted admin `urllib` over `kubectl port-forward`, not a candidate
utility. The preview alone needs `/bin/busybox` and `/tmp/index.html` serving `/`
on 8080, not `wget`; the actual coding host must pass authenticated `/api/info`
on 4096.
Invalid queued grants fail; revoked/expired dispatching or dispatched requests
become sticky `needs-inspection` while unrelated targets can proceed. Explicit
admin resolution requires nonblank `result.inspection_evidence`; no automatic
resolution occurs. This is not a general admin shell or an admin-host rollout
grant. See
[the full handoff guide](../../../../../services/opencode/handoff/README.md)
for commands, exact preconditions, both targets' image requirements and sticky
`needs-inspection` handling. Implementation is not evidence of live acceptance;
preview success does not establish a completed coding OpenCode rollout.

### Actual coding-host image rollout

From the repository root, build the ordinary `services/opencode` context with
the mounted client, `--recipe opencode --repository opencode-cogito`, a full
source commit SHA and a receipt outside the context on persistent storage.
The recipe adapter flattens `recovery/op-headless` to root `op-headless` in the
frozen snapshot before hashing, just as the manual builder does, without a
Dockerfile or checkout change. It refuses a missing, symlinked or escaping
helper or a preexisting root helper. Keep the lead-defaults inputs in the
context; frontend `.dockerignore` handling and client-side VCS/common-secret
exclusions still apply. Generic builds without `--recipe` are unchanged.
Submit with target `opencode-coding` and authorization
`opencode-coding-iteration`. The usage/checkpoint examples are in the handoff
guide.

The executor permits only semantic image `repository`/`tag` changes under
`spec.values.controllers.opencode-coding`. The shared image anchor covers
`initContainers.configure-paseo`, `containers.main` and `containers.paseo`;
`install-buildctl` and all non-image settings stay unchanged. `install-jq`
therefore repeats the same pinned `repository`/`tag` as its own literal rather
than aliasing that anchor: an alias would place a fourth path inside the
authorized semantic-change set and every rollout would abort with
"manifest has semantic changes outside authorized image paths". The installer's
image is a delivery vehicle only (its `curl`, `sha256sum` and `install`), so it
intentionally keeps its own tag across candidate rollouts. The expected image
must be the exact current raw `repository:tag@digest` string, including any
tag, matching the repository manifest, live HelmRelease and Deployment. The
receipt is canonical `repository@digest`; a generated candidate tag can differ
from the build tag without changing the digest. Do not derive the next raw
precondition by stripping the tag from a receipt.

Admin verification runs outside the restarting coding pod. It checks the exact
Flux revision, current-generation HelmRelease Ready, the Deployment and every
selected init/runtime container digest. The authenticated `/api/info` probe
uses only the exact `coding/opencode-coding-server` Secret's `server-password`
in admin memory, never in arguments, logs or receipts.

Checkpoint the receipt, full payload and deterministic request ID before
submission: this rollout replaces the pod hosting the coding OpenCode/Paseo
session. Broker state survives that restart. Track the saved ID from a new
coding session or the trusted admin; a lost session is not a failed write and
must not trigger a blind resubmission. Actual build-and-roll acceptance remains
a separate observed test, not a consequence of adding the policy grant.

## Cataloged tool install in `helmrelease.yaml`

`install-jq` delivers the tool-request inbox catalog entry `jq` into the coding
sandbox exactly as cataloged: id `jq`, version `1.7.1`, method
`static-binary-fetch`, target `$HOME/.local/bin/jq` (`$HOME` is
`/home/opencode`), digest
`5942c9b0934e510ee61eb3e30273f1b3fe2590df93933a93d7c58b81d19c8ff5` from
`https://github.com/jqlang/jq/releases/download/jq-1.7.1/jq-linux-amd64`
(`services/inbox/catalog/approved-sources.json`, owner-verified upstream
release digests). `services/opencode/test_coding_tool_delivery.py` fails if the
manifest and the catalog entry ever disagree, and exercises the installer body
against a scratch HOME with a stubbed `curl`.

The init container skips the fetch when the target already exists, is
executable and hashes to the pinned digest; otherwise it stages a file under
`$TMPDIR` (`TMPDIR=/tmp`, its own `emptyDir` subPath), verifies `sha256sum`
before installing, and re-verifies the installed file. A digest mismatch, a failed transfer or an unwritable home
fails the init container closed, so the pod never starts with an unverified
binary, and the staging file is removed on every exit path. It mounts exactly
the home claim and its own scratch directory; no profiles, credentials,
tokens or other mounts reach it, and it keeps the pod's non-root, drop-all and
read-only-root filesystem settings. Pod-start egress to the catalog host needs
no policy change because `opencode-coding-egress` already allows public TCP 443.

This delivers the artifact at the catalog target; it does not change name
resolution. `PATH` in the image does not include `$HOME/.local/bin` and the
image still ships `/usr/bin/jq` 1.8.2, and `.mise.toml` pins `aqua:jqlang/jq`
1.8.1, so `"$HOME/.local/bin/jq"` is the cataloged 1.7.1 while a bare `jq`
still resolves elsewhere. Making the catalog target win on `PATH` is a separate
image or project-tooling decision, not part of an install request.
