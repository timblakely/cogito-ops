# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/litellm/app/chatgpt-token-pvc-rwx.yaml`

RWX successor for the chatgpt token store (Phor's documented evolution):
RWO ceph-block deadlocked every rolling update when the surge pod landed on
another node (multi-attach refused). CephFS RWX mounts anywhere; the single
auth.json is tiny and nearly idle.


## `kubernetes/apps/llm/litellm/app/kustomization.yaml`

The GrafanaDashboard above references this ConfigMap by name, so the
content hash kustomize would otherwise append has to go - a rolling name
would break that reference on every dashboard edit.

Load-bearing. Grafana dashboards are full of ${datasource}, ${__range}
and $__rate_interval tokens, and this app's Flux Kustomization runs
postBuild envsubst over everything it renders. Without this annotation
Flux would try to resolve those as cluster variables and substitute them
away, producing a dashboard whose every query is malformed.


## `kubernetes/apps/llm/litellm/app/litellmproxy.yaml`

Renders the whole catalogue into config.yaml and rolls the Deployment when
its hash changes. The alternative, `api`, pushes the model_list to the admin
API without a restart, but then the live catalogue is database state that
Git only mostly describes. `file` keeps Git authoritative, which is the
reason for moving off a hand-written model_list in the first place.

The -database variant is REQUIRED rather than cosmetic: it runs `prisma
migrate deploy` at boot, and LiteLLMProxy has no migrationJob equivalent -
there is no database or migration field on the CRD at all, so migrations
have to come from the image or they stop happening.

Unchanged from the chart. One replica is the deliberate position: every
local model lives on iggy's two GPUs, so that node is the availability
ceiling and a second proxy replica cannot raise it. If this ever does scale,
the coordination story is the cluster's existing Dragonfly with an unused DB
index (immich=2, searxng=4, firecrawl=5), not a new Redis.

2Gi was OOMKilling the proxy: container litellm-867c96cc7b-qmxlb was
OOMKilled at 2026-10-23T06:05:05Z (exit 137) while steady-state usage is
~813Mi. An OOMKill here is not a harmless restart - it drops every
in-flight request, and a vision call that is retried pays its image encode
twice. Base64 image bodies plus the in-memory spend-update queue are what
push it past 2Gi. nuc-1 has ~94Gi of RAM with ~22Gi in use, so 4Gi costs
nothing; the request is raised to 1Gi to match observed reality so the
scheduler sees it.

Needed even under applyMode: file. The virtual-key controller authenticates
to the proxy's own admin API with this to create and delete keys, which is
what the LiteLLMVirtualKey resources depend on.

LiteLLM reads the provider keys below out of the environment once, at
startup. ExternalSecrets picks up a rotated 1Password value on its own,
but the running proxy never sees it - the standing caveat on this app's
ExternalSecret was that a rotation needs the pod rolled by hand. Reloader
watches the Secrets this pod references and does that automatically.

PROXY_MASTER_KEY and other provider keys come from the 1Password `litellm`
item. The ChatGPT subscription routes use the mounted OAuth token below.

The chatgpt/ provider reads and rotates its OAuth tokens (auth.json)
here - seeded once from `codex login`, refreshed in place thereafter.

Python imports sitecustomize.py from this ConfigMap on startup. It retries
once when ChatGPT revokes a token before the expiry stored in auth.json.

CNPG publishes a ready-made connection string on this key, already
pointing at litellm-pooler-rw rather than a bare instance, so a
failover repoints it without a config change. The chart assembled
the same URL from host/username/password; this is one field instead
of three.

The radiance lane's bearer key, presented on every call to
models/flashnext-deleuze.yaml (apiKey: os.environ/RA...EY). Comes from
1Password kubernetes/Radiance via ExternalSecret
../../llmkube/resources/radiance-api-key.yaml, which lives in the llmkube app but
lands in this same namespace - the Secret is verified to exist before this
reference ships, because a missing one leaves this pod at
CreateContainerConfigError instead of degrading softly.
reloader.stakater.com/auto below means a 1Password rotation rolls this pod on
its own; the engine side has to be rolled by hand.

--- Admin UI SSO via Pocket ID (generic OIDC) --------------------------
Ported verbatim from the chart's envVars/extraEnvVars. Without this the UI
authenticates with PROXY_MASTER_KEY, the same credential that grants
unrestricted API access.

LiteLLM gates SSO above five users: _raise_if_sso_exceeds_free_user_limit
403s when the billable-user count exceeds 5 without a LITELLM_LICENSE, and
that check runs per login against the users table. Virtual keys are not
users, so the key work in the next stage does not move that number.

Read as a string and compared lowercased against "true", so it must be
quoted rather than a YAML boolean. Note this removes the in-UI path to the
master-key login: if Pocket ID is unreachable, recovery is to unset this
and roll the pod.

Parsed with ast.literal_eval into {role: [group, ...]}, so this must be a
Python literal, not JSON.

Client credentials and endpoints come from the Secret the pocket-id
operator publishes for the OIDCClient, so no Pocket ID URL is duplicated
into this file.

The default probes cannot survive this image's boot. Because migrations now
run in the proxy rather than a separate Job, startup is `prisma migrate
deploy` over 146 migrations before the HTTP server binds - about 60-70s
here. The operator defaults liveness to initialDelay 10 + 3x10s, so it kills
the container at 40s, every time, and the restart begins the same migration
run again: a permanent crash loop that briefly reports 1/1 in between.

LiteLLMProxy has no startupProbe field, so the grace has to come from
liveness itself. 30s + 24x15s is ~6.5 minutes before a genuinely hung proxy
is restarted, which is the right trade when the alternative is never
starting at all. Upstream solves it the same way, with failureThreshold 30.

Readiness never kills the container, it only withholds traffic, so a long
threshold here just means the Service waits for migrations instead of
publishing an endpoint that refuses connections.

The catalogue is config.yaml, not database rows. Keeping this off is what
makes applyMode: file honest - with it on, models added through the UI
would survive in the database and Git would stop being the whole picture.

Emits the litellm_* families the ServiceMonitor scrapes. Both hooks are
needed: failures are what the alert rules key on, and they do not appear
on the success path.

Two retries against a transient backend blip (rollout, brief 5xx). The
count predates the swap pool but survives it for a different reason:
there is no swap wait to approximate any more, just ordinary retry
hygiene against a single always-on backend.

A real inference ceiling for a resident model. The old 1900 existed to
outlast the swap pool's 1800s budget; with nothing to swap, a hung
backend should fail the client in minutes, not tie it up for 32.
Per-role alias timeouts (worker 300 / escalation 900 / coordinator 1800)
override this where they are set.


## `kubernetes/apps/llm/litellm/app/model-caps.yaml`

Reasoning-capability annotator for the LiteLLM catalogue.

Why this exists: LiteLLM's /v1/models publishes only ids and token limits and
will not surface custom model_info to virtual-key holders (upstream issue
BerriAI/litellm#21855), while the backends disagree wildly about per-request
reasoning controls (llama.cpp accepts and IGNORES reasoning_effort and any
per-request budget; vLLM here is binary thinking with a working "none").
Capability consumers (the workstation agent's provider plugin) therefore get an
honest OpenRouter-schema document from this server instead. OpenAI metadata is
refreshed read-only from the subscription catalogue; local caps stay curated:

  {"id": ..., "supported_parameters": [..., "reasoning"],
   "reasoning": {"supported_efforts": [...], "mandatory": bool}}

The LiteLLMProxy CRD has no sidecar field, so this is a sibling Deployment
next to the proxy rather than an actual sidecar container.

Local-model entries are derived from live probes of each backing runtime (see
the notes beside each entry; reproducers in the plans/llm probe artifacts).
OpenAI tiers come from the live Codex catalogue, with a sanitized GitOps
snapshot as the cold-start fallback. Verified Off overrides stay separate from
the product picker (which omits Off). Unknown local capabilities stay unknown.

Probe evidence for the remaining values (Oct 2026, fixed prompt/temperature,
reasoning_content length compared per variant). Retired 2026-11-20 with the
Iggy lanes (records kept in git history): Muse-Glimmer-30B (llama.cpp
server-cuda, always-on thinking, no named ladder) and Maya-M (Nov 16, pinned
Maya 1.1.64: Off/Low/High/Max canonical choices, medium/xhigh aliases; probe
passed Off chat, High reasoning/SSE, streamed tool calls, a tool-result round
trip and image ingestion (+393 prompt tokens)).

flashnext-deleuze (Radiance 1.10.0 on Deleuze, Oct 21 2026): /server_info
advertises none/minimal/low/medium/xhigh. Live /apply-template probes verify
none and minimal close the thinking block; low adds the brief-thinking
instruction, medium leaves it open without an effort instruction, and xhigh
adds the careful-thinking instruction. Omitting effort renders exactly the
xhigh prompt. These are template controls, not measured token-budget tiers.

NOTHING above this line is a comment: the block is one JSON scalar, so a "#"
here would land inside caps.json, and model-caps answers 503 on every route
until it parses. That is exactly how 2026-11-20 took the capability service
down for one minute - a `#` between two model keys. Evidence for the entries
above belongs in this comment block, below the JSON, where it is inert.

heretic-deleuze (Gemma 4 31B heretic-ara i8g, same radiance 2.2.0 fleet, read
live 2026-11-20): reasoning true with reasoning_efforts null, so the ladder is
empty and thinking is mandatory. A one-word answer put 35 of 37 completion
tokens into reasoning_content - same omission rule as glimmer-deleuze below it.

glimmer-deleuze (Muse Glimmer 30B IQ8R + DFlash, radiance 2.2.0 fleet entry on
Deleuze, read live 2026-11-19): the engine itself publishes `reasoning: true`
with `reasoning_efforts: null` for that entry on both /v1/models and
/admin/fleet, and `image: false` (the fleet pins mm-max-patches: 0 after the
gfx1201 ViT segfault). null means no named level exists, so the ladder is empty
and thinking is mandatory - omit reasoning fields, same honest wire as the
other always-on reasoners. Do NOT give it a reasoning_override from any client:
there is
no level to select, and a request that names one is the kind of thing a
template then ignores silently.

google/gemma-4-12b-it: same shape - none -> 0 chars, xhigh ~ omitted. ->
["none"].

Inkling 2 Mini (radiance 2.3.0): upstream chat_template.jinja maps none=0,
minimal=0.1, low=0.2, medium=0.7, high=0.9 (default), xhigh/max=0.99.
Both consumer keys returned the matching conditioning value for every level;
see plans/llm/artifacts/2026-11-27-inkling-effort/probe-results.json.
These self-reports corroborate rendering, not a runtime-code trace. `none`
still produced reasoning_content: minimum conditioning is not a guaranteed
off switch, so mandatory stays true. No effort is pinned in the proxy.

A brand-new alias also needs the model-caps pod restarted AFTER the proxy is
serving it (see the caps publisher's held snapshot): it merges this file into a
cached copy of /v1/models and stays short one model if it restarted first.

ChatGPT subscription aliases (Oct 26 2026, POST to the Codex /responses backend
with the subscription token, which is authoritative because LiteLLM gates
reasoning_effort against its own built-in map): a bogus effort returns the
generic list `none, minimal, low, medium, high, xhigh, max`, and the per-model
rejections below are what actually holds. `ultra` appears in /models metadata
as a multi-agent mode and is never a wire effort. gpt-6-astra, gpt-6.1-sol ->
`none` 400s ("not supported with the ... model. Supported values are: low,
medium, high, xhigh, max") and `minimal` 400s, so thinking is mandatory and the
ladder starts at low. gpt-6-luna, gpt-6.1-terra -> `none` 200s with 0 reasoning
tokens and `minimal` 400s, so the off switch is real and the ladder starts at
none. `max` measured 24 reasoning tokens on a one-word prompt vs 0 at low.

Nov 15 subscription-key Responses probes (message-array input, streaming): max
completed on all eight public models. none completed with 0 reasoning tokens on
Luna/Terra, gpt-6-sol, and all three gpt-5.6 models; Astra and gpt-6.1-sol
explicitly rejected none. This verifies wire acceptance/off, not graded
reasoning behavior on the trivial one-word probe.

Retired 2026-11-20: Qwen/Qwen3.8-27B-INT8-W8A16 (and the muse-glimmer-30b /
maya-m backends) left the catalogue with the Iggy lanes, so their caps entries
are gone too (Qwen had never been probed: unknown stayed unknown).

subPath mounts do not hot-reload; restart the pod when caps/server change.
(The *_reloader.stakater.com/auto form only tracks env-referenced
ConfigMaps; volume-mounted ones need the name form.)

PROXY_MASTER_KEY only (not envFrom on litellm-secrets): this pod
reads the admin-scoped model list server-side and publishes
id+caps; the provider keys in the same Secret stay out of it.

The caps document is capability metadata only (ids + effort vocabulary), no
credentials and no per-key scoping, so it rides the same internal hostname as
the proxy on a distinct path. More-specific prefix match wins over the proxy
route's "/" for /caps/v1 traffic.


## `kubernetes/apps/llm/litellm/app/oidc-client.yaml`

Pocket ID client for the LiteLLM admin UI.

The UI lives on the same hostname as the API (the HTTPRoute matches
PathPrefix "/"), so the callback is on litellm rather than a dedicated
subdomain - hence the URLs here are written out rather than using ${APP_URL},
which would resolve to litellm.${DOMAIN_NAME}.

The operator publishes client_id/client_secret plus the provider endpoint
URLs into a `litellm-oidc-credentials` Secret, which the HelmRelease reads;
no Pocket ID endpoint is hardcoded anywhere.

LiteLLM's SSO callback route, confirmed against the running image
(@router.get("/sso/callback") in ui_sso.py).


## `kubernetes/apps/llm/litellm/app/prometheusrule.yaml`

The whole local fleet and the paid tier are behind this one pod, and
it runs at replicaCount 1, so "the proxy is gone" is the outage that
matters most and the one nothing else would report.

Distinct from the above: the scrape target vanishing entirely, which
`up == 0` cannot see because the series stops existing rather than
going to zero.

From Jory's rules, including his comment: deployment_state latches at
2 via the cooldown callback's pool label and never resets, because
success callbacks label by requested model instead. The `and on` join
against ongoing failures is what stops a recovered deployment from
alerting forever.

403/429 from an upstream is the shape a spent quota or a rotated key
takes. The expression filters on status only, not on model, so it
covers every seat that authenticates upstream: the metered keys
(planner-*'s OpenAI key, reviewer-escalated's Moonshot key) and the
subscription seats on the chatgpt/ provider (coordinator, planner,
coordinator-heavy compatibility, worker-escalated), whose OAuth token refreshes
roughly every nine days and whose credit window can be exhausted.
Only the local backend cannot produce it, since it does not
authenticate.

The failure-response counter did not record the ChatGPT 401s seen
during a Plus -> Pro upgrade. The router cooldown counter did record
them, so alert on that signal if the one-time refresh cannot recover.

A few 503s are normal during a backend rollout (a config change
reloads the model for ~2-4 min); a sustained rate means the one
always-on backend is down or stuck, not merely slow.


## `kubernetes/apps/llm/litellm/app/servicemonitor.yaml`

Trailing slash is required - LiteLLM serves the Prometheus exposition at
/metrics/ and 307s /metrics, which the scraper does not follow.


## `kubernetes/apps/llm/litellm/app/usergroup.yaml`

Membership of this group maps to LiteLLM's proxy_admin role via
GENERIC_ROLE_MAPPINGS_ROLES on the HelmRelease. Anyone authenticating through
Pocket ID who is NOT in it gets GENERIC_ROLE_MAPPINGS_DEFAULT_ROLE
(internal_user) instead, which can use the proxy but not administer it.

