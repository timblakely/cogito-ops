# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/litellm/app/virtualkeys/coder.yaml`

Foreman still permits only one cogito-coder task at a time. LiteLLM 1.97's
limiter retained one stale in-flight slot across idle reset windows during
v4 acceptance, so 2 provides one recovery slot without increasing actual
coder concurrency. Re-test this workaround on the next LiteLLM upgrade.


## `kubernetes/apps/llm/litellm/app/virtualkeys/hermes-subscription.yaml`

The ChatGPT-subscription aliases on their own credential.

Why this exists separately: LiteLLM filters /v1/models by the key's scope, and
Hermes lists each provider's models from that endpoint. When the shared `hermes`
key carried gpt-6-astra / gpt-6.1-sol / gpt-6-luna, the workstation's
chat-completions provider discovered those three alongside the local lanes while
its Responses provider listed the same three again — one alias, two picker rows.
Narrowing `hermes` to local aliases and giving the subscription its own key makes
each alias appear exactly once, over the transport that is meant to serve it, and
a chat-completions caller asking for a subscription model now gets "model not
allowed" instead of a silently downgraded route over a transport that cannot carry
Responses reasoning items.

Subscription requests are reported by LiteLLM as zero-dollar spend, so the budget
below cannot throttle them (see models/README.md); it is declared for parity with
the other keys, not as a control on this route.

Public subscription models from the upstream catalogue (hidden/internal IDs excluded).
Anything added to the subscription
catalogue needs to be added here as well as under models/.


## `kubernetes/apps/llm/litellm/app/virtualkeys/hermes.yaml`

The `hermes` credential, kept after the in-cluster Hermes gateway was retired
in November 2026. Workstation Paseo and the laptop Hermes client consume the
generated Secret from 1Password; each keeps its provider entries in its own
client config.

Workstation Paseo and the laptop Hermes client share this key, and both
consume it over a chat-completions provider that lists models from this
key's scope. It therefore carries the LOCAL aliases only: the ChatGPT
subscription aliases live on `hermes-subscription` so the Responses provider
owns them and they do not show up twice in the picker (see
hermes-subscription.yaml).
Keep the list explicit so newly added models require a scope update.

Muse Glimmer on Deleuze's radiance fleet. It shares both R9700s with
flashnext-deleuze in an exclusive fleet group, so a session that picks it
displaces the agent lane until the entry's 15m ttl frees the cards.

Gemma 4 31B heretic-ara (i8g) on the same Deleuze radiance process, same
exclusive group and same displacement cost: tp 2 wants both R9700s.

Inkling 2 Mini (IQR-V4 + DFlash2) on that same process and in that same
group, so picking it displaces flashnext-deleuze until its 15m ttl frees
the cards. Cheapest reload of the three (14.43 GiB against heretic's
33.37 GiB), and it needs the fleet's 2.3.0 image to load at all. Text
only until an image probe says otherwise - see models/inkling-deleuze.yaml.

Retired 2026-11-20 with the Iggy lanes: Qwen/Qwen3.8-27B-INT8-W8A16,
Muse-Glimmer-30B and Maya-M are deregistered; their weights are on NAS
archive. Scope edits are NOT pushed to existing keys - push via
/key/update after this lands (see open-webui.yaml note).


## `kubernetes/apps/llm/litellm/app/virtualkeys/open-webui.yaml`

The operator asks the proxy's admin API for the key, writes it to
litellm-key-open-webui, and the PushSecret below files it back into 1Password
so a rebuild recovers the key rather than re-issuing it.

Aliases are globally unique in LiteLLM, and reusing one that already exists
makes /key/generate return 400 - the resource then never reconciles, which
takes this whole Kustomization unready with it.

Local model aliases must also appear in the active model catalogue.
Retired 2026-11-20 with the Iggy lanes: Qwen/Qwen3.8-27B-INT8-W8A16 and
Muse-Glimmer-30B are deregistered (weights on NAS archive). REMEMBER the
operator gap: scope changes are NOT pushed to existing keys - after this
lands, push via the admin API (/key/update); see bench-notes 2026-08-22.

RAG embeddings (Track B). REMEMBER the operator gap: scope changes are
NOT pushed to existing keys - after editing this list, push it manually
via the admin API (/key/update); see bench-notes 2026-08-22.

The proxy's database is the authority on whether a key is valid, so a stale
copy in 1Password is worthless - Replace keeps the vault tracking the key
the operator actually issued.

Deleting the PushSecret must not delete the vault entry; recovering the key
after a cluster rebuild is the entire point of pushing it there.


## `kubernetes/apps/llm/litellm/app/virtualkeys/opencode-coding-subscription.yaml`

ChatGPT-subscription credential for the CODING agent.

Same split rationale as the admin pair (virtualkeys/opencode-subscription.yaml):
every subscription alias is a `mode: responses` deployment, so it must arrive
through a dedicated Responses-transport key with a scope DISJOINT from the
chat key's — shared scopes surface one alias on both transports and silently
drop reasoning items. And same departure knowingly taken: LiteLLM reports
subscription spend as zero dollars, so maxBudget here is NOT a real control;
the ceiling is maxParallelRequests plus the ChatGPT plan. This new key is
brand-new, so it provisions declaratively with no /key/update step.

Half the admin subscription key's 4: coding fans out subagents on the same
ChatGPT plan and queues behind administration, not in front of it.

Byte-for-byte the admin `role-opencode-subscription` scope: exactly the
eight REGISTERED public aliases (the live catalogue's gpt-6.2-* entries
are unregistered in models/ and would 400 — registering them is a
models/ + model-caps + both keys' edit, guarded by the catalogue
validator). Kept in lockstep with this track's cogito-sub picker by
services/opencode/test_coding_isolation.py.


## `kubernetes/apps/llm/litellm/app/virtualkeys/opencode-coding.yaml`

The admin `opencode` credential also serves frogtop. Its explicit workstation-only
Hy4 stock/CAST aliases are not granted to the coding key; the shared coding/admin
catalogue and subscription scopes otherwise remain identical. Scope changes to an
already-issued key require `/key/update` as noted above; the operator does not apply them.

Credential boundary for the CODING agent (kubernetes/apps/coding/opencode-coding).
Same coding catalogue as the admin agent, excluding the explicit frogtop-only
Hy4 aliases above. Issued as a brand-new key so it
provisions fully declaratively (CR → Secret → PushSecret into 1Password, no
/key/update DB fix; see the cogito-ops key-scope note: the operator gap only
bites edits to ALREADY-ISSUED keys).

Consumption route differs from the admin key on purpose: Secrets do not
cross namespaces, so the coding app pulls this key's 1Password copy via
kubernetes/apps/coding/opencode-coding/app/litellm-keys-externalsecret.yaml
rather than reading the llm-namespace Secret directly. Revoking this key
therefore cuts the coding agent only; `role-opencode` (admin) is untouched,
and vice versa.

Scope rule the coding tests enforce: this list must equal the `models` keys of
the `cogito` provider block in kubernetes/apps/coding/opencode-coding/app/
opencode-config.yaml, which itself mirrors the admin file. Declared-but-
unscoped aliases 403 with key_model_access_denied; scoped-but-undeclared ones
are invisible. The ChatGPT subscription aliases stay off this key — they are
`mode: responses` deployments living on opencode-coding-subscription, and
overlapping scopes across the two provider blocks would surface each alias
twice and drop reasoning items on the chat transport.

Aliases are globally unique in LiteLLM; reusing an existing one makes
/key/generate return 400 and the resource never reconciles.

Tripwire, not allowance: these local aliases cost 0, so a nonzero 30-day
budget means a runaway loop, same role as the admin key's cap.

Half the admin key's ceiling. The five aliases below sit on the exclusive
radiance fleet group; two agents driving one lane need a queue that fails
closed per key (clean 429s) rather than one that starves the other. The
admin agent keeps the higher 8 so administration never loses to coding
load.

The admin `role-opencode` scope minus the two workstation-only Hy4 aliases
(see virtualkeys/opencode.yaml for the displaced-model caveat).

embedder / reranker / worker stay out: not chat models, nothing for
OpenCode's picker to offer.

The proxy's database is the authority on whether a key is valid, so the
vault must track the key the operator actually issued. The coding app
reads THIS copy — a stale vault value would strand its first deploy.

Deleting the PushSecret must not delete the vault entry; recovering the key
after a cluster rebuild is the entire point of pushing it there.


## `kubernetes/apps/llm/litellm/app/virtualkeys/opencode-subscription.yaml`

ChatGPT-subscription credential for the cluster OpenCode agent.

Why a separate key rather than widening `role-opencode`: every subscription
alias is registered with `info.mode: responses`, so it is only servable over
LiteLLM's Responses endpoint. OpenCode therefore needs a second provider block
whose package speaks Responses, and two provider blocks over one gateway must
carry DISJOINT scopes — otherwise LiteLLM's scope-filtered /v1/models hands the
same alias to both transports, which is exactly how one alias ends up as two
picker rows and how reasoning items get silently dropped on a chat-completions
route (see hermes-subscription.yaml, which exists for the same reason).

Spend note for the operator: subscription requests are reported by LiteLLM as
zero-dollar spend (models/README.md), so `maxBudget` below is NOT a control on
this route. The real ceiling on an unattended agent here is
`maxParallelRequests`, plus whatever the ChatGPT plan allows. This key is a
deliberate departure from the standing note in opencode.yaml ("a coding agent
that can reach a paid alias can spend money unattended") — taken knowingly at
the operator's request.

Aliases are globally unique in LiteLLM; a collision makes /key/generate
return 400 and the resource never reconciles.

Same ceiling as the agent's local key: a fan-out of subagents queues at the
proxy with clean per-key 429s instead of stacking timeouts upstream.

Exactly the eight registered public subscription aliases. The live
catalogue also shows gpt-6.2-sol and gpt-6.2-astra, but they are
UNREGISTERED here (see the `unregistered_models` field of /caps/v1/models),
so scoping them would advertise models the proxy 400s on. Register them
under models/ first, then add them here and to model-caps.yaml.

The proxy's database decides whether a key works, so the vault must track
the key the operator actually issued.

Deleting this manifest must not destroy the archived key.


## `kubernetes/apps/llm/litellm/app/virtualkeys/opencode.yaml`

Credential boundary for the OpenCode coding agent (kubernetes/apps/llm/opencode).
The litellm-operator asks the proxy's admin API for the key, writes it to
litellm-key-opencode, and the PushSecret below files it into 1Password so a
rebuild recovers the same key instead of re-issuing it.

Aliases are globally unique in LiteLLM; reusing an existing one makes
/key/generate return 400 and the resource never reconciles, which takes the
whole litellm Kustomization unready with it.

The scope is a free local alias (cost 0), so this budget is a tripwire for
a runaway agent loop, not an allowance.

Match the local Radiance fleet's eight active-sequence slots so a coordinator
and its subagents can use the backend capacity. This per-key ceiling does not
reserve those slots: the workstation `hermes` key and other clients share the
same runtime.

Chat-capable local aliases, mirroring the workstation Hermes `hermes` key
so the cluster OpenCode picker offers the same models as the laptop. All
five assert zero cost and all five support tool calls, so OpenCode can
drive them.

`coder` was dropped at the operator's request: it is the same served model
as `flashnext-deleuze` (qwen3.8-flash-next on the radiance fleet), so it
only added a second picker row for one backend. The `coder` alias itself
stays registered and stays on the `hermes` key.

The ChatGPT subscription aliases are deliberately NOT here. They are
`mode: responses` deployments and live on `opencode-subscription`, because
OpenCode reaches them through a second provider block and overlapping
scopes would surface each alias twice and drop reasoning items on the
wrong transport.

Scope edits are NOT pushed to an already-issued key: after this lands, the
live `role-opencode` key must be reconciled with the admin API /key/update.
See the operator gap note in litellm/app/models/README.md.

glimmer- and heretic-deleuze are entries on the same exclusive radiance
fleet group as the agent lane; picking one displaces it until the entry ttl
frees both R9700s, exactly as it does for the workstation `hermes` key.

inkling-deleuze is the fifth entry on that same process and in the same
exclusive group: selecting it displaces flashnext-deleuze (the model this
very agent runs on) until its ttl or the next flashnext request swaps it
back. It is the cheapest such switch on the lane, and it only exists once
the fleet is on radiance 2.3.0 or newer - arch/inkling2 is new there.

embedder / reranker / worker stay out: they are not chat models, so
OpenCode's picker could offer nothing useful with them.

The proxy's database is the authority on whether a key is valid, so a stale
copy in the vault is worthless — Replace keeps the vault tracking the key
the operator actually issued.

Deleting the PushSecret must not delete the vault entry; recovering the key
after a cluster rebuild is the entire point of pushing it there.


## `kubernetes/apps/llm/litellm/app/virtualkeys/pi.yaml`

For the workstation harnesses - the pi llm-proxy-refresh extension and Claude
Code - which reach litellm from outside the cluster. Nothing in the cluster
consumes this Secret; it exists so those clients stop sharing PROXY_MASTER_KEY,
whose compromise would grant unrestricted admin access rather than a bounded,
revocable, individually attributable budget.

No models scope, deliberately: this consumer chooses the frontier tier
explicitly and needs it. The budget is what bounds the damage instead - an
unscoped key can reach planner-gpt-pro, which is the most expensive thing
this proxy fronts.


## `kubernetes/apps/llm/litellm/app/virtualkeys/toolhive-optimizer.yaml`

Credential for ToolHive's vMCP optimizer
(kubernetes/apps/llm/toolhive/vmcp). The gateway calls the shared `embedder`
alias for hybrid tool search, so agent-side tool discovery rides the same
retrieval floor as RAG instead of getting a dedicated model workload. Scope is
`embedder` only: find_tool/call_tool need no chat capacity, so a leaked key can
neither spend money nor run inference. The bge-m3 lane prices at zero, so the
budget is a tripwire over the scope, not an allowance.

No PushSecret here, unlike the keys above: nothing outside the cluster uses
this credential (the pod reads litellm-key-toolhive-optimizer in-cluster), so
there is no workstation recovery case to protect.


## `kubernetes/apps/llm/litellm/app/virtualkeys/worker.yaml`

Per-role key (plan.md T1.2): the free lane. Scope [worker] plus no
cross-model fallbacks (locked decision) means this key literally cannot
spend money; the budget is a tripwire, not an allowance. maxParallelRequests
matches the backend's eight seats (A1-pinned) so a runaway coordinator queues
at the proxy with clean per-key 429s instead of stacking silent timeouts in
vLLM's scheduler.
