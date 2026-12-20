# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/opencode/app/cluster-access.yaml`

Admin-track identity. The operator approved separating the coding and admin
OpenCode+Paseo deployments; this deployment is the admin side and keeps its
home, session history, and gateway endpoint. It runs unattended cluster
administration (kubectl CLI via the mounted token-file kubeconfig, routine
shell, and the Flux MCP server), so its authority is explicit cluster-admin
rather than a scoped grant the agent would keep stalling on. The name stays
opencode-reader only for compatibility: renaming the ServiceAccount would
change the HelmRelease values and restart the pod mid-session. The pod
itself remains non-root (uid 1000, no privilege escalation) — Kubernetes
RBAC is the trust boundary here, not the container user.

Explicit, user-approved cluster-admin for the CLI identity. The scoped
opencode-investigator role below is retained (other manifests and tests
still reference it) and is fully subsumed by this binding.

Diagnostic tunnels are an intentional exception to read-only verbs.


## `kubernetes/apps/llm/opencode/app/externalsecret.yaml`

OpenCode never serves unauthenticated: with no password configured it
generates a fresh one at every start and prints it to the log, which is
useless for a long-lived pod. This mints one password, once, and keeps it.

Generated rather than hand-written because the credential has no other source
and the cluster already has this generator (ClusterGenerator
`cnpg-pass-generator`, cluster-infra/external-secrets): searxng and firecrawl
consume it the same way, so the shape is proven here rather than novel.
`refreshPolicy: OnChange` plus external-secrets' persisted GeneratorState is
what makes the value stable across reconciles — a plain refreshInterval would
re-render the template, and every change signs out all web sessions.

File the generated password away in the vault so it survives a cluster
rebuild and so a human can log into the UI without reading a Secret.
updatePolicy Replace keeps the vault tracking the live value; deletionPolicy
None means removing this manifest never destroys the vault entry.

If this PushSecret reports an error rather than Synced, the 1Password Connect
account could not create the `opencode` item in the kubernetes vault — the
password is still authoritative in the in-cluster Secret:
  kubectl -n llm get secret opencode-server -o jsonpath='{.data.server-password}' | base64 -d


## `kubernetes/apps/llm/opencode/app/gateway-auth.yaml`

Gateway authentication for the OpenCode dashboard, following the internal
dashboard convention (Pocket ID usergroup -> OIDC client -> SecurityPolicy on
the route), as in llmkube/resources/radiance-oidc.yaml.

This is written as three plain resources rather than via
components/kustomize/pocket-id on purpose: that component adds
`opencode-oidc-credentials` to the Kustomization's postBuild substituteFrom,
and a first-time deploy cannot resolve a Secret the operator has not created
yet — the substitution runs before anything is applied, so the very first
sync would fail on a reference to a Secret only this same sync would create.
The `opencode-oidc` Secret below is minted by the Pocket ID operator from the
client CR (ownerRef) and consumed by the SecurityPolicy at the gateway, never
by postBuild.


## `kubernetes/apps/llm/opencode/app/github-app.yaml`

The helper rereads the projected file; rotation must not kill turns.


## `kubernetes/apps/llm/opencode/app/helmrelease.yaml`

Startup-only credentials can change without the Deployment
template changing: LiteLLM keys are re-issued by the operator and
the server password is regenerated if its ExternalSecret is
recreated. A secretKeyRef is resolved once at container start, so
without Reloader the running pod keeps presenting the old value.
The file-read GitHub token Secret separately opts out of Reloader.

Pinned per the operator's request: kristeva is the ordinary
high-CPU/high-memory host (40 cores, ~123 GiB allocatable) and is
where the agent gets room to clone, build and test. It is also a
control-plane node, so the requests below stay modest and only the
memory ceiling is high.

OpenCode always protects the server with HTTP basic auth: with
no password configured it generates one at every start, which
is useless across restarts. v2 reads OPENCODE_PASSWORD and
still honours the v1 name, so both are set from one key and the
server cannot come up on a generated secret nobody knows.

Username is fixed to `opencode` by the server; spelled out so
the credential shape is obvious next to the password.

The LiteLLM virtual key issued for this app (scope: the local
chat aliases). The operator mints it and a PushSecret files it in
1Password.

Second credential, second transport: the ChatGPT subscription
aliases are `mode: responses` deployments on their own key, so
OpenCode's `cogito-sub` provider block needs this one and the
`cogito` block never sees it. Disjoint scopes are what keep an
alias from appearing in both provider blocks. See
litellm/app/virtualkeys/opencode-subscription.yaml.

/api/info answers 401 without credentials and every unauthenticated
path is the SPA catch-all, so an HTTP probe would either need the
password in the manifest or prove nothing. TCP is the honest gate:
the listener only exists once the server is up.

Room for the agent to compile and test inside the workspace on
the 128 GiB host. No CPU limit: the whole point of this node
selection is the core count.

Writable surfaces are the two PVCs plus /tmp; the binary and its
provider packages live under $HOME on the home claim.

Vite-style Host allowlist (see the daemon's hostnames.js): always
localhost, *.localhost and every IP literal, plus these names.
The second entry exists so the ToolHive gateway can dial the
Service instead of hairpinning through envoy-internal; it is the
other half of the pair described in
../toolhive/paseo/mcpserverentry.yaml, and applying it is a pod
restart (env on the paseo container) that ends every live agent
session. Widening this list admits any client that can spoof that
Host header, which in practice means anything inside the cluster
that can reach 6767 -- the same clients the Service already
routes, so this adds no new caller, only a new hostname.

/etc/opencode is the managed system config directory, which
outranks user and project config.


## `kubernetes/apps/llm/opencode/app/kopiur.yaml`

The physical repository already exists and is shared by every app pointed at
this backend - adopt it, never (re)initialize.

One physical repo, one maintenance owner: storage/shared's managed
Maintenance runs quick-6h / full-daily for every Repository CR on this
backend. Enabling it here too would fight over the lease.

One SnapshotPolicy + one SnapshotSchedule per claim, NOT one policy with two
sources. Measured 2026-11-23: the two-source policy fired on schedule and minted
exactly one Snapshot (opencode-20261123210000) with no `sourceIndex` stamped,
which resolved to spec.sources[0] = opencode-home. The 50 Gi workspace claim was
silently skipped, while the policy reported Ready with retention enforced - the
failure is invisible from status alone. `spec.source.sourceIndex` exists for
`pvcSelector` expansion; it is not evidence that explicit multi-source lists fan
out. One recipe per claim is also what every other backed-up app here runs.

The two claims stay distinct inside the shared repository via the default
per-source path `/pvc/<name>`, so neither policy sets sourcePathOverride
(single-claim apps pin /data, which would collide here).

What each claim holds:
  opencode-home      - OpenCode config/history plus the cluster Paseo daemon's
                       .paseo state, host identity, projects and session index.
                       The bridge plugin/config are regenerated by pod init.
  opencode-workspace - shared /workspace for both containers. All repository
                       checkouts and tool execution stay in the cluster.

Offset from the top of the hour: thirteen other apps here fire their movers
at :00 against the same Kopia repository, and this is the larger volume.


## `kubernetes/apps/llm/opencode/app/onepassword-identity-externalsecret.yaml`

The administration host's own 1Password service-account token.

The existing optional mount is /var/run/secrets/opencode-1password/token.
The helper rereads it per invocation; no value is committed to this repo.
The operator-provided source is exactly:
  op://kubernetes/opencode/COGITO-OPENCODE-ADMIN
The `onepassword` ClusterSecretStore serves the `Kubernetes` vault, so
`key: opencode` is the item and `property: COGITO-OPENCODE-ADMIN` the field.

Admin-only: the coding deployment receives neither this token nor its mount.
This is a service-account credential, not the Connect token used by ESO.

Reloader must ignore file-read credentials so refresh does not restart agents.

ESO Ready proves source delivery, not that the token authenticates. Verify
the service account and its vault access separately through op-headless.

Retain the last credential if the upstream field disappears. Owner still
means deleting this ExternalSecret can garbage-collect its target Secret.


## `kubernetes/apps/llm/opencode/app/opencode-config.yaml`

OpenCode's system configuration. /etc/opencode is OpenCode's managed,
machine-wide config directory (Linux), and upstream ranks it ABOVE user and
project config: what is set here is what the agent actually runs, and a
project checkout cannot override it. That is the right lever for a cluster
service — see opencode.ai/docs/config ("Locations" / precedence order).

Flux postBuild substitution runs over this file. It deliberately contains no
`${...}` token: OpenCode's own variable syntax is `{env:VAR}` (no dollar), and
the LiteLLM endpoint is a literal cluster DNS name rather than a template.

The `opencode.json` value below is STRICT JSON, with no `#` comments, even
though upstream documents examples as .jsonc. OpenCode's own docs call a `#`
between two keys a syntax error whose failure is silent in exactly this shape
of config (the same trap that made cogito's `model-caps` ConfigMap answer 503
while /health kept returning 200). Rationale for the model lists therefore
lives here, in YAML comments, not inside the parsed document.

WHY EVERY MODEL IS LISTED BY HAND: OpenCode v2 does NOT discover models for a
custom openai-compatible provider — discovery exists only for Ollama, LM
Studio and vLLM (upstream anomalyco/opencode issue #63330). A provider whose
`models` map is empty is dropped outright. So these maps, not LiteLLM's
/v1/models, are what the picker shows.

THREE LISTS MUST STAY IN STEP, per provider block:
  1. the `models` map of the matching block below — what OpenCode OFFERS,
  2. the matching LiteLLMVirtualKey `models` scope — what LiteLLM PERMITS
     (litellm/app/virtualkeys/opencode.yaml and .../opencode-subscription.yaml),
  3. the alias's own LiteLLMModel file — what the backend actually is.
Declared but unscoped 403s with key_model_access_denied; scoped but undeclared
is simply invisible. A new subscription alias also needs a file under models/
plus that directory's kustomization plus model-caps.yaml, and a /key/update on
the already-issued key. That mirrors the workstation Hermes layout, where the
key's scope and Paseo's replacement catalogue (skill
paseo-litellm-catalog-sync) are likewise separate layers over one gateway.

TWO PROVIDER BLOCKS, ONE GATEWAY, DISJOINT KEYS: the ChatGPT subscription
aliases are registered with `info.mode: responses`, so they are servable only
over LiteLLM's Responses endpoint — hence `cogito-sub` carries the
openai-compatible/responses package while `cogito` stays on the chat package.
Each block reads its own credential, so the two keys' scopes must not overlap:
a shared scope would surface one alias in both blocks and quietly route
Responses-only traffic, with its reasoning items, over chat completions.

Per model: `modelID` is what goes on the wire and must equal the LiteLLM alias
byte-for-byte; `limit` mirrors that alias's maxInputTokens / maxOutputTokens in
kubernetes/apps/llm/litellm/app/models/; `capabilities` mirrors the
supportsFunctionCalling / supportsVision claims recorded in those files. The
failure mode to avoid is advertising a wider window or a capability the backend
refuses — a context limit above the engine's pin gets the prompt refused
mid-session, and a reasoning `effort` the template rejects is a control that
silently does nothing (see litellm/app/models/README.md).

Where the numbers came from:
  - The five local aliases mirror their LiteLLMModel files. FlashNext's reasoning
    ladder is MEASURED on the wire, not copied: none/minimal/low/medium/xhigh
    return 200 while `high` and `max` 400 out of the chat template ("It takes
    'low', 'medium' and 'xhigh'; 'none' and 'minimal' turn thinking off").
    `glimmer-1.5-deleuze` gets `reasoning.supported` with six explicit variants -
    none/minimal/low/medium/high/xhigh - matching its caps `supported_efforts`;
    wire `none` was verified to produce 0 reasoning tokens. `heretic-deleuze`
    has no named level and no toggle (empty caps), so an effort there would be
    a control that does nothing. `google/gemma-4-12b-it` gets only the Off
    toggle, its one verified level.
  - Inkling's seven explicit variants send the upstream named reasoning_effort
    values unchanged. `none` is minimum effort, not a guaranteed off switch;
    `max` aliases `xhigh`, and omitting effort retains the runtime's high default.
    Both consumer keys passed the effort-conditioning probes recorded under
    plans/llm/artifacts/2026-11-27-inkling-effort/. Those model self-reports
    corroborate rendering, not a runtime-code trace. Tool calls remain a
    container-card claim; vision stays unproven/text-only. The 262144-token
    context mirrors the fleet pin. No reasoning toggle is advertised.
  - The eight subscription limits (922000 in / 128000 out) and their vision and
    tool support are read from the proxy's own router metadata, not invented.
    Their ladders come from the caps publisher, which reflects the live ChatGPT
    catalogue: Astra and 6.1 Sol mark reasoning mandatory, so they get no Off
    toggle; the other six list `none` and do. `max` is the top level that
    catalogue publishes and is sent as-is; cogito documents `ultra` as
    multi-agent orchestration rather than a sendable effort, so it is not here.
  - `flashnext-deleuze` gained `input: image` on 2026-11-25, and only after the
    fleet entry was given its encoder tower (`mm-max-patches: 4096`,
    `vision-tower-placement: vram`, tower placed at 856.68 MiB a rank — see
    ../../llmkube/resources/radiance-deleuze.yaml and the LiteLLMModel file,
    which carry the same numbers). Before that the entry refused every image
    with 501 "image input requires a vision encoder; this model was loaded
    without one", and advertising image here would have been the exact failure
    mode this header warns about. Measured through this proxy on solid-red
    PNGs: it answers "Red", `finish_reason: stop`, and the prompt-token delta
    over the same text-only prompt (63) was 66 at 24x24 / 96x96 / 256x256, 258
    at 512x512, 512 at 960x540 and 1010 at 1920x1080, every one sub-second,
    container restartCount 0. Two surprises in that table: frames smaller than
    a 64x64 grid still cost the 66-token floor, so a thumbnail is not cheap,
    and anything past the 1048576-pixel pass cap is RESIZED rather than refused
    (a native 1080p arrives as 1010 image tokens, not 2040). Third, and it
    bites any caller: thinking is mandatory on this entry, so a small
    `max_tokens` comes back `content: ""` with the entire budget spent in
    `reasoning_content`.

`coder` is gone at the operator's request — same served model as
`flashnext-deleuze`, so it only doubled a picker row — and `gemma-4-12b` is
reachable but preemptible by a game launch on Amnesia. Changing anything in
this ConfigMap restarts the pod (Reloader) and drops in-flight agent sessions.

`agents` in mcp.servers is the ToolHive search gateway (VirtualMCPServer
`agents`, kubernetes/apps/llm/toolhive/vmcp/): it answers with exactly two
meta-tools, `find_tool` and `call_tool`, which is the whole point — the 42
Paseo tools and the UniFi tools behind them are never loaded into context; a
search returns a shortlist of at most 8 instead (measured: 2 meta-tools,
protocol 2025-03-26, and a Mcp-Session-Id is required). `oauth: false` because
the gateway is anonymous in-cluster and OpenCode must not go probing for an
authorization server there. It is deliberately NOT named `paseo`: the daemon
injects its own internal MCP server under that name and strips a saved server
of the same name off the agent config. Read
kubernetes/apps/llm/toolhive/README.md before exposing this beyond the
namespace: the gateway carries no caller identity, so everything it can reach
is reachable by everything that can reach it.
ADMIN-TRACK PERMISSIONS (see cluster-access.yaml for the RBAC side): this
deployment is the operator-approved admin side of the coding/admin split.
It runs unattended: routine shell is allowed outright rather than parking on
`ask` prompts, and each configured MCP server gets an explicit per-server
allow — V2 MCP permission actions are `<server>_<tool>` with resource `*`,
not an `mcp` action, so a bare `mcp` rule would be inert. The two keepsakes
are policy, not containment: `git push` stays denied because this repo is
jj-only (AGENTS.md), and the *.env/*.pem read denies are accidental-
disclosure hygiene for the read tool only. With unrestricted shell and
cluster-admin, the fully trusted admin can reach those bytes by other
means; these rules stop casual read-tool exposure, not exfiltration.


## `kubernetes/apps/llm/opencode/app/paseo-role-config.yaml`

This ConfigMap is the administration host's role overlay, nothing more:
`profileNotes` for the managed `lead` and `worker` profiles and an optional
`removeProfiles` list. The provider catalogue, plugin entries, daemon settings and
the two managed launch bundles live in `services/opencode/profiles/profiles.json`,
which Kustomize generates as the `opencode-profiles` ConfigMap in this namespace
and in `coding` from the same files; the Lead prompt is
`services/opencode/profiles/lead-system-prompt.md`. `configure-paseo.py` merges
source and overlay into `$PASEO_HOME/config.json` at pod startup and rebuilds the
managed profiles every boot, so this host's Lead and Worker bundles are the
versioned ones and the hand-tuned operator profile is no longer the source of
truth. Ownership is explicit: the assembled config takes `daemon` and `agents`
wholly from the shared source, and carries over from the previous config only the
unmanaged profiles and unmanaged plugin entries — a hand-edited daemon key that
exists only in the live file (`appendSystemPrompt`, a relay host, a log level) is
reset at every restart, so anything durable belongs in the shared source.
`removeProfiles` exists twice with different scope: the overlay's list removes
that namespace's operator profiles, and the shared source's top-level list —
deliberately empty — would remove the same profile on both hosts. Editing the
overlay or the shared source restarts the pod through the Reloader and takes every
Paseo session with it; the mounted source directory is a projected volume that
kubelet updates in place under a running pod, but nothing re-reads it before that
restart, so the assembled config only changes when the pod starts (the overlay
mounts via `subPath` and is static for the lifetime of the pod).
`services/opencode/README.md`
covers the assembler and `kubernetes/apps/coding/opencode-coding/README.md` the
coding-side half of the same split.

`paseo-config.yaml` in the same directory is the frozen legacy seed: the full
managed template that images predating the shared source seeded from, DO-NOT-EDIT,
kept generated in both namespaces byte-for-byte (pinned by sha256 in
`services/opencode/test_paseo_seed_pins.py`) so rollback re-mounts exactly what the
adoption replaced. A migrated host does not mount it; the overlay is a separate
object precisely so that no ConfigMap any pod is reading changes meaning
underneath it during the migration. Once both hosts are verified
on the shared source, deleting the unmounted `paseo-config.yaml` plus the legacy
mode in the assembler is a separate change.

Paseo treats `enabled` as optional, so a provider the ConfigMap does not
name comes up Enabled with its bundled catalogue. Measured here: claude,
codex, copilot, antigravity, pi and muse all reported `Enabled` while
listed nowhere. Enumerate every provider explicitly -- the only thing this
host should offer is OpenCode.

That alone is not enough. OpenCode ships its own free tier, and the Paseo
bridge advertises it alongside the cogito aliases: ten extra rows named
`opencode/tidepool-alpha-free`, `opencode/iceman-free`,
`opencode/big-pickle` and so on. None of those names exist in this repo.
Declaring `models` REPLACES the advertised set -- `additionalModels` is
the additive one -- so listing only the cogito aliases drops the free
tier: the original probe measured 22 advertised -> 12, and a session bound to
cogito/flashnext-deleuze still round-trips a Read tool call. Keep this
list equal to the union of the two OpenCode provider blocks in
opencode-config.yaml; ids are `<provider>/<alias>` exactly as OpenCode
reports them.

Replacement models also replace thinking metadata; they do not inherit
OpenCode's discovered variants. Mirror each model's reasoning variants -
the explicit `variants` array (inkling) or the capabilities.reasoning
effort list (every other model) - as thinkingOptions so the picker
exposes real, sendable variant ids. OpenCode v2 does not generate
variants from reasoning.toggle, so do not invent Off/none options;
`none` is a real effort level here (minimum, not a hard off), so it is
listed like the others, not hidden as a toggle. Keep models without named
variants empty. services/opencode/test_paseo_catalog.py guards this projection.

`daemon.mcp` is spelled out instead of omitted: config.js resolves it as
`persisted.daemon?.mcp?.injectIntoAgents ?? false` at boot while the store
default is `!== false`, so the two layers only agree by accident unless the
keys are written down. Pinning them means a code-default change in a Paseo
upgrade cannot silently start or stop injecting the catalog.

SHARED-SERVICE WORKER SPLIT, VERIFIED on 26 Nov after fixing GenUI. The
original worker launches failed under both policy shapes with:
`create_agent` failed before a session started -- "Custom
OpenCode MCP servers or process environment require an isolated server and
cannot be used with a shared OpenCode service." The gate is
agent/providers/opencode/v2/configuration.js requiresDedicatedV2Server(),
which requires isolation for custom `mcpServers` or launch env beyond the
three session keys (PASEO_AGENT_ID/PASEO_AGENT_CWD/PASEO_WORKSPACE_ID).
The check that
follows it throws rather than downgrading. Both failing shapes were live:
daemon and gateway healthy, same error verbatim: `enabled: false`, and
`enabled: true` with all 43 tool names in `disabledTools` (43b8700c, live
17:51-20:12Z, reverted at 5a7444e7). Profiles
cannot carry the switch instead -- agent profiles have no paseoTools field.

The concrete trigger was OUR GenUI patch, not provider inheritance: its old
literal provider === "opencode" check injected storage env for the worker.
BB_THREAD_STORAGE/PASEO_THREAD_STORAGE require isolation. The inherited runtime
PASEO_OPENCODE_SERVER_URL is explicitly allowed by assertSharedConfiguration.
The corrected patch follows provider ancestry. Image homeops-2eafd55c73fbcc97
passed real worker gateway and lead native list_hosts/render_ui calls. An
isolated OpenCode context hook captured 54 native Paseo/plugin tools for the
lead and zero for the worker on the SAME shared service; this is not an
inference from a provider's config or an agent's self-reported inventory.
See kubernetes/apps/llm/toolhive/README.md, "Shared-service worker split".

The policy is read per provider id (agent/paseo-tool-policy.js ->
providerSettings[providerId].paseoTools), so it is inert for every other
provider. `enabled: false` also suppresses the fallback internal MCP server,
so the worker requests neither a native catalog nor a custom MCP server.

`extends` inherits command, env and disallowedTools (mergeRuntimeSettings)
but NOT the model list and NOT paseoTools -- provider-registry.js gives a
derived provider `profileModels: override.models ?? []`. MEASURED, and it is
the reason the aliases are repeated verbatim below rather than
inherited: an empty models list means "no replacement catalogue", so OpenCode
would advertise its own free tier (tidepool-alpha-free, iceman-free,
big-pickle...) and those ids exist nowhere in this repo. Both entries are
therefore asserted by services/opencode/test_paseo_catalog.py.

`daemon.agentProfiles` (NOT agents.agentProfiles -- the key lives under
daemon in the config schema) holds the two launch bundles. Shape is an ARRAY
of {id, name, provider, model, modeId, thinkingOptionId, options, notes,
systemPrompt}; there is no `extends` on a profile and the schema is
passthrough, so an `extends` key would be dropped silently. `systemPrompt` is
creation-only: a client that selects a profile writes it into the new agent's
config at creation, and applying the profile to a running agent cannot change
it. The Lead bundle therefore carries the orchestration mandate, read from
services/opencode/profiles/lead-system-prompt.md through `systemPromptFile`, and
the Worker bundle carries no prompt at all. configure-paseo.py rebuilds both
managed bundles from the shared source on every boot, so this repo -- not the
operator's hand-edited `$PASEO_HOME/config.json` -- is the source of truth for
them; profiles the shared source does not name stay user-owned. An edit to a
managed profile inside the saved config is corrected at the next restart, and the
pre-switch saved profile is kept in `$PASEO_HOME/config-backups/`.

PROFILE AS DEFAULT (`plugins.lead-defaults`, image path
/opt/paseo-lead-defaults/lead-defaults). A profile is read only by the client
that selects it, so before this plugin a session opened with no selection --
and every `create_agent` launch -- took the daemon defaults instead of the
Lead bundle. The plugin registers `agent.create.before`, reads the saved profiles
through `paseo.config.get()` at each creation -- that RPC answers with the daemon's
flat view, top-level `agentProfiles` and `providers`, not the `daemon` and `agents`
nesting this file uses -- and fills only what the launch left unset: model,
modeId, options and systemPrompt, plus the thinking option only when the model
that will run is the profile's own model. A request that names a different model
keeps its own default reasoning effort, because 4 of the 13 catalogued models have
no `high` option at all (cogito/flashnext-deleuze, cogito/glimmer-1.5-deleuze,
cogito/heretic-deleuze, cogito/gemma-4-12b) and the daemon's configuration
validator rejects a thinking option the selected model does not offer. Explicit
selection, a caller-supplied prompt and explicit controls still win, and nothing is
applied twice on reopen because the stored config already carries the prompt. The
plugin directory holds no prompt text.

Hook order is not this plugin's choice: the daemon runs `agent.create.before` one plugin
at a time in plugin-id order, so `genui` -- which joins the inline-UI reference onto
whatever prompt the client sent -- reshapes the request before `lead-defaults` sees it.
Filling only an empty `systemPrompt` therefore applied nothing, and the first deployed
version did exactly that: a live opencode session came out with the Lead model, `high`
and `auto_accept`, and a stored prompt that was the GenUI block alone (17452 characters,
no mandate). The prompt is now read as one of four cases -- empty, so filled; already
carrying the profile prompt, so left alone; starting with a known appended-context marker
(`[paseo-plugin-genui]`), so the profile prompt goes in front of it byte-identical to a
selected profile; anything else, the caller's own words, kept exactly as written. Each
lead launch logs `[lead-defaults] provider=… profile=… applied=… prompt=<case>
promptLength=N` on the paseo container (lengths only, never prompt text), so a prompt the
plugin declines to touch is visible instead of silent.

Workers stay clean by provider targeting, not by profile name: the bundle applies
only on the built-in opencode root provider, so opencode-worker (which extends
opencode), a fork of it, and a `lead`-id profile pointed at either receive
nothing, and a sole profile on an unrelated root provider is never a default
source. Renaming the profile keeps working on that root; renaming the root
provider turns the plugin off rather than letting it guess.
`daemon.appendSystemPrompt` remains absent on purpose -- it is host-wide with no
provider condition, so any wording there is handed to workers too.

`opencode` marks cogito-sub/gpt-6.1-sol `isDefault` and marks its `high`
thinking option default, so a client with no stored preferences, and a request
with no model, resolve through the daemon's catalogue default and
defaultThinkingOptionId to the same launch the Lead profile describes.
`opencode-worker` marks cogito/mistral-5-nano-deleuze `isDefault` with no default
thinking option, so the catalogue alone would launch a worker at the runtime's
own effort; the managed Worker bundle is what pins `high`, matching what this
host has actually been running. opencode-config.yaml's own `model` is unchanged:
it applies to direct OpenCode use, while Paseo always sends a model once one is
resolved.

Verification: services/opencode/test_paseo_catalog.py asserts these pins and
that the plugin directory contains no mandate wording; the image build compiles
the plugin with the daemon's own plugin compiler and drives the compiled bundle
through the creation hook, and also runs it beside the installed GenUI create
hook inside the daemon's own PluginHookHandlers, so prompt composition is tested
in the order the daemon actually uses, in both directions, through the stored
record and a reopened lane; smoke.sh asserts it ships readable and not writable
by uid 1000. After a rollout confirm with one session that started with no
profile selected -- its stored $PASEO_HOME/agents/*/*.json config carries the
Lead prompt once, in front of the appended instructions, and the Lead model --
plus one `create_agent` worker whose config carries neither, and
`kubectl logs <pod> -c paseo | grep lead-defaults` for the decision line.
Profiles are advisory for agents: `create_agent` has no `profile` parameter,
so an orchestrator copies provider/model/modeId/options out of
`list_profiles`. MEASURED: `create_agent` does accept the combined form
`provider: "opencode-worker/cogito/mistral-5-nano-deleuze"` -- it splits on the
FIRST slash (agent/tools/paseo-tools.js resolveProviderModel), leaving the
model id its own slash. Real launches now pass as well, after the GenUI fix;
a successful parse alone would not establish provider usability.

WHAT KEEPS THIS CATALOG ON THIS MACHINE: `relay.enabled: false` plus zero
destination hosts registered (`list_hosts` -> hosts_count: 0, self only).
The MCP endpoint drives the same daemon the UI drives, so anything that can
reach it can create agents and workspaces -- but with the relay off and no
hosts, every one of them lands in THIS pod. Enabling the relay or running
`paseo host add` would let a catalog call start work on another machine; do
not do either without re-reading this block and kubernetes/apps/llm/toolhive/README.md.

Keep this JSON strict -- no comments inside it.


## Publishing managed Lead and Worker profile changes

Three gates come before any of this is applied. The first is review acceptance of
all three changes. The second is a verified image **per host**: the administration
and coding initContainer images still on this cluster carry a `configure-paseo.py`
that predates merged mode, and the adoption changes as committed still name those
old tags. An old assembler reads the shared directory as a template, fails in the
initContainer and writes nothing — the rollout fails rather than booting a partial
catalogue, but it fails, so each adoption change must be **edited to carry its own
verified image digest before it is applied**, not applied as committed. The third
gate is ordering: `reloader.stakater.com/auto: "true"` is set on both OpenCode
controllers, so a mounted ConfigMap change rolls that pod and ends every Paseo
session on it, and one Flux apply is not atomic — which is why the overlay lives in
its own ConfigMap and change 1 is inert.

The two hosts pull from two different repositories with two different pipelines, so
they need two digests, built and recorded separately. Never assume one digest
serves both.

  - administration: `registry.timblakely.com/timblakely/opencode-cogito`, published
    by the manual trusted builder in `cluster-infra` (see "Trusted host image
    builds" in `services/opencode/README.md`) and verified with
    `services/opencode/build/verify.py`.
    Verified digest for the merged-mode assembler:
    `homeops-0753b0fdfcae3e38@sha256:94905d9b49b992977c02c77f6ea1df2b37b87c4030fd96451c2ca85992ca75f1`
    (recipe hash identical for the share/adopt commits; in-build gates: GenUI
    compat, GenUI bootstrap, lead-defaults chain, `opencode-image-check`).
  - coding: `registry.timblakely.com/timblakely/coding/opencode-cogito`, built only
    through the handoff pipeline (published source + the coding host's own
    `/etc/opencode/coding/client.py`). The administration builder cannot and must
    not push there; its pull credentials do not reach that repository.

Publication routes differ too: an adoption change edits mounts and init arguments,
which the handoff broker's executor refuses (it permits only image-path changes),
so adoption changes reach `main` through an authorized `jj` publish of the
reviewed change — never through the broker. The broker stays the path for later
image-only rolls.

1. Apply change 1 (`share one managed Lead and Worker profile source`). Both
   namespaces gain `opencode-profiles` and `paseo-role-config`, and nothing mounts
   either object; `paseo-config.yaml` keeps its full managed content and stays
   mounted. No pod spec changes, so neither host restarts and both keep running
   their previous configs. Confirm the two new ConfigMaps exist in `llm` and
   `coding` and that both pods are unchanged.
2. Build and verify the coding candidate from the published share change through
   the handoff pipeline, and record its digest from the build receipt. The coding
   host needs this image for more than the assembler: the shared plugin block
   enables `lead-defaults` for both hosts, and the coding host's previous managed
   template enabled only the GenUI plugin, so the candidate must carry the bundle.
   Until this step passes, stop here.
3. Before applying the coding adoption change (`run the coding host from the shared
   Lead and Worker profiles`), edit its image anchor to the coding digest recorded
   in step 2 — as committed it names `candidate-6029a824f530…`, the tag this cluster
   runs today, whose assembler cannot read an overlay. Then publish the adoption
   change through the normal `main` path (authorized `jj` publish; the broker
   cannot publish pod-spec edits). That one pod-spec edit swaps the seed:
   `opencode-profiles` read-only at `/etc/opencode/profiles`,
   `paseo-role-config` read-only at `/etc/paseo/role.json`, no `paseo-config`
   mount, three-argument init arguments. The administration host is untouched.
4. Verify the coding host: `lead` and `worker` in
   `/home/opencode/.paseo/config.json` match the shared bundles, the unmanaged
   `coding` profile is still carried over, `mcp.servers` is still empty in
   `/home/opencode/.config/opencode/opencode.json`, no administration mount or
   credential is present, a Lead session renders GenUI, and a
   `opencode-worker/cogito/mistral-5-nano-deleuze` `create_agent` launch completes
   native file, search and shell work. Accept the changed default explicitly:
   `lead-defaults` is now active on this host, so a fresh `opencode`-provider
   session must log `lead-defaults: profile=lead applied=modeId,model,providerOptions,systemPrompt,thinkingOptionId`
   and launch as Lead on the Lead pin — that is the approved shared-profile
   behaviour, intended so delegated fresh sessions start as Lead. Sessions that
   pick `coding` or another profile explicitly are unchanged. The launch proof is
   a fresh session's log line
   `[lead-defaults] provider=opencode profile=lead applied=…` joining `model`,
   `modeId`, `thinkingOptionId`, `providerOptions` and `systemPrompt` with `+`.
   The pre-switch config is in that host's `config-backups/`.
5. Take a durable checkpoint of the administration host, wait for a moment with no
   lead session mid-turn, then apply the administration adoption change
   (`run the administration host from the shared Lead and Worker profiles`) with the
   same shape: the two new mounts in place of `paseo-config`, three-argument init
   arguments, and the `configure-paseo` init image tag edited to the verified
   administration digest above — as committed it still names `homeops-8cfe0836…`,
   the tag this cluster runs today, which cannot read an overlay. Leave the `main`
   and `paseo` container pins as they are: those images carry the interactive
   daemon and CLI, and merged assembly does not require changing them. This
   restarts the administration pod, which is the pod this session runs in, so
   arrange the post-restart one-shot and a way to read its logs before applying it.
6. Verify the administration host: the assembled config matches the previous
   operator profile field by field except for the prompt source, the stale
   GenUI-only Worker `systemPrompt` is gone (GenUI re-appends its reference at
   creation), and a fresh Lead launch logs
   `applied=… prompt=prepended-to-appended-context` with the expected length.

Rolling a host back is a revert of that host's adoption change and a redeploy of
its HelmRelease: the `paseo-config` mount and the two-argument invocation come
back byte for byte because that ConfigMap was never rewritten, the image pin
returns with the change, and the config written before the switch stays in that
host's `config-backups/`. Once both hosts are verified, a later change can delete
the two unmounted `paseo-config.yaml` objects and the assembler's legacy mode.

## `kubernetes/apps/llm/opencode/app/paseo-gateway.yaml`

Paseo authenticates its API/WebSocket itself. Browser OIDC redirects would
prevent desktop clients from connecting. Only the internal gateway serves it.


## `kubernetes/apps/llm/opencode/app/pvc.yaml`

Application state (sessions, SQLite db, provider packages, plugin cache) and
the working area the agent edits. Both are RBD (the default StorageClass):
the pod is pinned to kristeva anyway, so nothing is gained by coupling the
data to that node's local disk, and RBD survives a kristeva rebuild that a
hostpath PV would not.

`opencode debug paths` puts the database under $XDG_DATA_HOME (below HOME), so
the home claim is the one that holds session history; losing it loses chat
history but no repository content, which lives in the workspace claim.


## `kubernetes/apps/llm/opencode/app/talos-client-cronjob.yaml`

Unattended Talos admin-client renewal (admin track, CronJob-first).

CA source is declarative standard ESO, no CLI/REST vault calls: the
documented BASE64 fields MACHINE_CA_CRT and MACHINE_CA_KEY of vault
kubernetes item talos (same fields talos/mod.just gen-config consumes)
are projected verbatim by the existing ClusterSecretStore `onepassword`
into Secret opencode-talos-signing-ca keys ca.crt.b64 / ca.key.b64. That
Secret is mounted ONLY into the signer job — never the admin main
container. The runner base64-decodes to 0600 scratch, mints a ~7d admin
client with talos/mod.just's proven talosctl gen key/csr/crt commands
(whose default subject carries the required os:admin role — verified:
subject=O=os:admin), emits the minimal talosconfig JSON (context +
contexts.<context> with bare-IP endpoints/nodes and base64 ca/crt/key,
validated against talosctl v1.14.4 `config info`), and server-side
applies it to Secret opencode-talos-admin key `config`, which the
coordinator mounts at ~/.talos. Initial population after deployment:
  kubectl -n llm create job talos-client-init --from=cronjob/talos-client
(coordinator one-liner; CronJob-first, no standing Job object).

Output writer: one named Secret. SSA named-object apply needs get+patch
(existing object) and create (a missing named object is authorized as
Verb create with Name set — semantics documented for the same pattern in
../../toolhive/flux-ops/rbac.yaml). resourceNames constrains every check
to exactly opencode-talos-admin; no list/watch, no other Secret.

The runner lists node InternalIPs to build DNS-free endpoints/nodes.
Read-only, cluster-scoped by necessity; nothing else.

Daily renewal of a 168h cert: the Secret is rewritten long before
expiry, so one missed run still leaves >6 days of validity.

Verified admin-track image (build + registry readback +
fresh-pull uid1000/RO-root smoke passed); ships talosctl
v1.14.4 pinned in services/opencode/Dockerfile alongside
bash, python3, openssl, kubectl.

ESO-projected signing CA, signer-only. Optional so the
CronJob can land before the ExternalSecret syncs; the
runner then fails fast with a clean evidence line.


## `kubernetes/apps/llm/opencode/app/talos-client-sign.sh`

Talos admin-client renewal signer (admin track), one bounded run.
CA arrives declaratively: ExternalSecret opencode-talos-signing-ca
(ClusterSecretStore onepassword, remoteRefs talos/MACHINE_CA_CRT +
MACHINE_CA_KEY, documented BASE64 fields) projects ca.crt.b64/ca.key.b64
into the mounted dir. No vault CLI or REST access anywhere in this script.
Steps: decode CA to 0600 scratch -> talosctl gen key/csr/crt (mod.just's
exact commands; default subject carries O=os:admin) -> assert that role
via `openssl x509 -subject` -> build the minimal talosconfig JSON with
Python stdlib (valid YAML; context + contexts.<ctx> with bare-IP
endpoints/nodes and base64 ca/crt/key — the talos API port defaults to
50000, so endpoints stay bare) -> SSA-apply Secret
opencode-talos-admin key config -> read it back and validate with
`talosctl config info` (its summary is nonsecret: roles, expiry,
endpoints). Key/CA material never reaches argv or logs.

DNS-free endpoints/nodes from live node InternalIPs; bare IPs so the
talosctl default API port (50000) applies.

Minimal talosconfig JSON (JSON is valid YAML) + Secret manifest, all
inside scratch via Python stdlib.

Do not replace a working client with a syntactically valid but unusable one.
Try each node so maintenance of one endpoint cannot stall renewal indefinitely.

Read back and validate the REAL stored config with the pinned talosctl.

