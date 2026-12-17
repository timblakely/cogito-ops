# LiteLLM model catalogue

One `LiteLLMModel` per client-facing alias, adopted by the `LiteLLMProxy` in
this app through `proxyRef`. These replace the inline `proxy_config.model_list`
that used to live in the HelmRelease.

## Why these are hand-written and not auto-registered

litellm-operator can mirror LLMKube `InferenceService` objects into
`LiteLLMModel` resources automatically (`llmkube.autoRegister`). It is off, and
must stay off: projected models are named after the InferenceService, so the
client-facing names become deployment names, and one projection per backend
cannot express this catalogue's shape — several aliases over one backend, each
with its own pinned effort, timeout and context budget. `modelName` here is an
arbitrary string, which is what lets the catalogue keep advertising the Hugging
Face-style identifier clients are already configured against.

## Current catalogue and key scopes

Read [kustomization.yaml](kustomization.yaml) for the models Flux
registers, the included model files for client-facing names, backends and
limits, and [virtualkeys/](../virtualkeys/) for declared key scopes. A YAML
file omitted from `kustomization.yaml` is not a served alias. For the actual
state, use `kubectl -n llm get litellmmodels` and
`kubectl -n llm get litellmvirtualkeys`; an existing key's scope in LiteLLM's
database can lag its edited resource (see the `cogito-litellm-key-scope-edit` skill).

**Local routes.** Local entries point directly at their serving backend's
Service (there is no router in between; with one always-on backend there is
nothing to dispatch across), and the string after `openai/` is the served model
name. On the vLLM/radiance-served aliases that string must stay byte-identical
to the backend's served model name or the request 404s at the backend (the
radiance fleet's entry names, e.g. `qwen3.8-flash-next`, fill that role). The
llama.cpp lanes (embedder, reranker) launch without a served-model name at all
and ignore the model field, so theirs is a label rather than a key.

**ChatGPT subscription routes.** The eight public subscription models in
`kustomization.yaml` use LiteLLM's `chatgpt/` provider and the writable OAuth token at
`CHATGPT_TOKEN_DIR`. They do not use OpenAI API credits; `litellm-secrets` carries
no `OPENAI_API_KEY` at all. Model IDs and product reasoning tiers come from the
authenticated `https://chatgpt.com/backend-api/codex/models` catalogue using the
tested `client_version=0.169.0` query. The `model-caps` publisher reads the shared
token **read-only**, fetches metadata every 15 minutes, and joins it to the
proxy's registered `chatgpt/` routes. It never logs credentials or response bodies,
refreshes OAuth, registers routes, or rewrites GitOps resources.

The sanitized `../model-caps/openai-models.json` is a cold-start fallback; a failed
fetch retains last-known-good metadata. `/caps/v1/models` publishes freshness and
visible-but-unregistered IDs under `openai_catalogue`, so new releases do not stay
invisible while registration/key scope remains an explicit GitOps change. The
November live catalogue contains eight public models plus two hidden/internal IDs;
only the eight public models are registered.

Product tiers are not identical to wire tiers: `ultra` orchestrates multi-agent
work in OpenAI's client and resolves to another wire effort. It is preserved as
product metadata but never advertised as a sendable `reasoning.effort`. The
product picker also omits Off on models with a working off switch, so separately
verified `none` overrides are preserved: six public models accept Off; Astra and
6.1 Sol reject it. Local-runtime controls
remain curated/probed; an OpenAI catalogue does not describe those backends.

Subscription models ride the dedicated `hermes-subscription` virtual key and are
deliberately absent from the shared `hermes` key: LiteLLM
filters `/v1/models` by key scope, so leaving them on `hermes` made a
chat-completions client discover them *and* its Responses provider list them again.
Paseo/OpenCode serve these models through the separate `cogito-sub` Responses block because
Astra and Sol require the Responses API for tool calls. The per-model effort
lists are published by `model-caps.yaml`; do not create one LiteLLM alias per
effort. Subscription usage is reported as zero-dollar spend by LiteLLM, so a
virtual key's dollar budget does not limit subscription requests.

The proxy mounts `chatgpt-recovery/sitecustomize.py` through a ConfigMap. On
LiteLLM 1.105.5, a ChatGPT plan or security change can revoke an access token
before its stored expiry; LiteLLM otherwise keeps sending it until expiry. The
hook recognizes only the upstream `401 token_expired` response, locks the shared
token volume, refreshes once, and retries the request once. Other errors pass
through. If the refresh token is also rejected, an operator must complete the
ChatGPT device login again; `LiteLLMChatGPTAuthFailure` alerts on the unrecovered
401. Remove the hook when the pinned LiteLLM release handles early revocation.

Local models declare `input_cost_per_token: 0` / `output_cost_per_token: 0`.
Not cosmetic: LiteLLM raises "This model isn't mapped yet" inside spend
calculation for any `openai/<slug>` missing from its cost map, so the choice is
between an asserted zero and a per-request error with no ledger entry.

The former role-seat aliases were retired in October 2026. Their history is in
[the dated cleanup inventory](../../../../../../plans/docs-cleanup-2026-10-23.md).
Give a component that needs narrower access its own `LiteLLMVirtualKey`.

## Where the escape hatches are

The CRD types the common `model_info` and `litellm_params` fields, and passes
anything else through verbatim:

| Setting | Lands in | Why it is not typed |
| --- | --- | --- |
| `allowed_openai_params` | `params.additional` | LiteLLM-specific, not a provider param |
| `chat_template_kwargs` | `params.additional` | passthrough request kwarg |
| `supports_reasoning` | `info.extra` | the CRD types vision/tools/caching, not reasoning |
| `thinking_levels` | `info.extra` | non-standard; read by the pi `llm-proxy-refresh` extension |
| `supportsVision` | `info` (typed) | modalities come from the proxy, not from each client's config |
| `input_cost_per_token` | `info.extra` | cost keys are not typed |

## What `thinking_levels` means

It is not "what the chat template accepts". It is **what a client may choose**,
and the two differ whenever an alias pins `reasoning_effort` in
`params.additional`.

Measured 2026-08-28: a server-side `reasoning_effort` overwrites whatever the
client puts in `chat_template_kwargs`. The clean proof is the template-invalid
value `high` — sent to `worker` it returns 200, because the pin replaced it
before the template ever saw it; sent to `Qwen/Qwen3.8-27B-INT8-W8A16`, which pins
nothing, it 400s out of the Jinja. `enable_thinking` is *not* overwritten (the
pin does not set it), so a client can still turn thinking off on a pinned alias.

So the rule is:

- **Pins no effort** → publish only the levels the template accepts.
- **Pins an effort** → publish only that level. Anything else would advertise a
  control that silently does nothing.
- **Publishes no `thinking_levels`** → clients should not offer an effort picker.

Check the included model files for current values; the August 2026 measurement
above explains the rule, not the current catalogue.

## Adding or changing a model

A new local model is a `Model` + `InferenceService` in `llmkube/resources/`
and a file here. The catalogue is still declared twice — once as serving config, once as proxy
config — and `maxInputTokens` in particular must mirror the backend's
`maxModelLen` (vLLM) or `contextSize` (llama.cpp). Auto-registration is the only
thing that would collapse that duplication, and it is unusable here, so the
mirroring is a standing maintenance cost rather than a bug to fix.

The mirror is not strict equality in one direction. An alias may advertise
**less** than its backend serves, and `scripts/validate-llm-catalogue.py`
treats an unexplained difference as the accident it usually is. It only
compares when it can read the backend value, so a lane that carries its
context in a raw engine argument — the raw `--max-model-len`/`--ctx-size` of a
generic-runtime lane is invisible to it (the radiance fleet entries are all
hand-mirrored this way). When changing an engine's raw context flag, inspect
every included alias that points to that backend and update its
`maxInputTokens` deliberately. An alias holding a smaller window than its
backend on purpose carries the annotation:

```yaml
metadata:
  annotations:
    cogito.dev/context-budget: deliberate
```

Advertising **more** than a backend whose context the validator can read is
always an error and has no annotation: the client is told it may send a prompt
vLLM will refuse.

## `kubernetes/apps/llm/litellm/app/models/coder.yaml`

Mirrors the radiance fleet's `max-model-len: 262144` pin for the
qwen3.8-flash-next entry — the same hand-mirrored value as
flashnext-deleuze.yaml (llmkube's generic runtime carries no
contextSize/vllmConfig, so validate-llm-catalogue.py cannot check this
mirror). Retired 2026-11-20: this alias used to point at the
qwen3-8-awq-iggy vLLM lane on Iggy's 3090 with a 65536 fp8-KV ceiling;
that lane is parked and its weights are on NAS archive. Change this
number only together with the fleet pin, in the same commit.


## `kubernetes/apps/llm/litellm/app/models/embedder.yaml`

Retrieval-floor alias (Track B): served from kristeva's A380, published at
/v1/embeddings. Always-on by design - retrieval must never sit on
preemptible hardware. Zero costs keep the free tier legible.


## `kubernetes/apps/llm/litellm/app/models/flashnext-deleuze.yaml`

Backend: the `qwen3.8-flash-next` entry of the Radiance 2.x fleet on Deleuze -
the agent lane, one process with muse-glimmer, flux-3-klein and gemma4-heretic,
tp 2 on both Radeon AI PRO R9700s. This file carried no vision claim for a
reason: until 2026-11-25 the entry ran `mm-max-patches: 0` and refused every
image with 501 "image input requires a vision encoder; this model was loaded
without one", even though the container always shipped a complete Qwen4-Exp
tower. The lane now places it (`placement: encoder towers (856.68 MiB a rank)
vram`, measured by rad-info at 856.27 MiB across 333 `v.*` planes; encoders are
not sharded, so a whole tower lands on each card) with the media budget capped
at 4096 patches, and `media: images and video through 'vision'` in its report.

supportsVision: true, MEASURED through this proxy on 2026-11-25, not copied
from the container's vision_config. Solid-red PNGs, same text-only prompt as
control (63 prompt tokens):

  frame         image tokens   answer
  24x24 / 96x96 / 256x256   66    "Red" (finish_reason stop, 0.9 s)
  512x512                   258
  960x540                   512
  1920x1080                1010

patch 16 with spatial_merge_size 2 makes a token a 32x32 px block, so 512x512
is 256 tokens as the config predicts - but two things are NOT what the config
predicts, and both matter to a caller. Below a 64x64 grid every frame costs the
same 66-token floor, so small images are not cheap; and a frame past the
1048576-pixel pass cap is resized rather than refused, which is why a native
1080p costs 1010 tokens instead of 2040. Everything sub-second, because the
tower sits on the cards: unlike routing an image to `heretic-deleuze` (an
exclusive-group entry, so ~34 s of load plus a re-prefill of every live
conversation), vision here displaces nothing. Container restartCount stayed 0,
and the startup FINDINGS after the change are the same 1 warning / 5 notes as
before it - the cgroup-limit warning is about host-pinned bytes, not VRAM.

One budget note that applies to every request on this alias, vision or not:
thinking is mandatory. A one-word answer at max_tokens 16 returns
`content: ""` because the whole budget went to `reasoning_content`; at 400 it
spent 73 completion tokens to say "Red".

Resolved from the proxy's environment at startup, not stored here: the value
lives in 1Password (kubernetes/Radiance, field API_KEY) and reaches this pod as
RADIANCE_API_KEY through the radiance-api-key Secret - see
../../llmkube/resources/radiance-api-key.yaml and the env block of
../litellmproxy.yaml. Same os.environ/ indirection the proxy already uses for
PROXY_MASTER_KEY, so no key literal sits in git on either side of this hop.


## `kubernetes/apps/llm/litellm/app/models/qwen4-35b-deleuze.yaml`

Backend: the `qwen4-35b-a3b` entry of the same Radiance 2.10.1 fleet on Deleuze,
serving `/models/radiance/qwen4/qwen4-35b-a3b-iq4r-v4-df2.rad` at tp 2 with int8
KV. Its 43,512,446,976-byte container is pinned at
`StillDeadcode/qwen4-35b-a3b-iqr-v4@d9d4be884da6da7b7b80cdc77fd3de6c38202bee`,
sha256 `22a77600f3848e6697bef8ca68754bc30a5f8e51a539c4a38ae07a61c35d2c43`.
`maxInputTokens` mirrors the fleet's hand-mirrored `max-model-len: 262144`;
llmkube's generic runtime carries no contextSize, so the validator cannot check
this pair.

The entry joins `one-at-a-time.exclusive` and is preloaded; `hy4-flash` is now
cold with `ttl: 15m`, so one displaces the other on the same card pair. The
19.07 GiB PLE table uses `ngram-placement: disk` rather than `ram`: the pod's
112Gi memory limit is enough, but the fleet already pins 32 Gi of host pools and
the lane's other entries reserve host RAM, and disk is what the existing
`hy4-flash` and `qwen3.8-flash-next` entries use. Vision is on and
`mm-max-patches: 4096`; `thinking_levels` and `model-caps.yaml` both publish
`none`, `low`, `high`, `xhigh` (the container's Qwen4 template levels, with
`none` as thinking off), and the alias pins no `reasoning_effort`, so a client
may choose among them.

## `kubernetes/apps/llm/litellm/app/models/gemma-4-12b.yaml`

The preemptible Amnesia lane's passthrough alias (HF-style name, like the
Qwen one). Best-effort by design: a Fenrir game launch on Amnesia preempts
this backend (gaming-interactive 20000 vs llmkube-low 1000), so the proxy
may see the backend vanish mid-session. Deliberately NO fallback: the
validator's preemptible rule keys off the cogito.dev/preemptible annotation
and this lane has no same-model peer to fall back to; consumers choose it
knowingly.

maxInputTokens mirrors contextSize in
llmkube/resources/gemma-4-12b-amnesia.yaml exactly (32768 = the measured
guaranteed fit of Q8_0 + q8 KV on the 16 GB card; the bench ladder up from
there is tracked in plans/llm/gemma-4-12b-amnesia-2026-10-07.md).

Vision gate closed 2026-10-22. The lane mounts its matched projector
(llmkube/resources/gemma-4-12b-amnesia.yaml: --mmproj mmproj-F16.gguf
--no-mmproj-offload) and llama-server logs "loaded multimodal model".
Round-trip through this alias with a generated PNG carrying a random
colour from an 8-colour palette: 320x240 green -> "Green", purple ->
"Purple" (1.6-3.3s each, prompt_tokens 113 with image vs 31 text-only,
+82). The text-only control on the same prompt answered "please provide
the image", so the correct colours are not guesses. The plan's
supportsVision-absent gate (plans/llm/gemma-4-12b-amnesia-2026-10-07.md)
required exactly this proof.


## `kubernetes/apps/llm/litellm/app/models/glimmer-deleuze.yaml`

Backend: the `muse-glimmer` entry of the Radiance 2.x fleet on Deleuze
(InferenceService/radiance, runtime generic, tp 2 on both Radeon AI PRO
R9700s) - Meta Muse Glimmer 30B IQ8R with its merged DFlash drafter,
/models/radiance/muse-glimmer-30b-iq8r-dflash.rad. This is NOT the retired
Iggy llama.cpp lane that served `Muse-Glimmer-30B` (deregistered 2026-11-20,
weights archived on the NAS); same model lineage, one card pair, one live
route - name the lane when talking about it.

apiBase is the SAME Service as `flashnext-deleuze`, because the fleet is one
radiance process serving three entries on one port. Consequence of the fleet's
`one-at-a-time` exclusive group, measured on this lane 2026-11-19: a request
here displaces qwen3.8-flash-next, the pinned-host budget cannot hold both, so
Muse re-reads 33.15 GiB in ~6.2 s and flashnext is unloaded (0.49 s, no host
copy) rather than parked - whoever comes back pays a full cold reload (~23 s)
plus a re-prefill of every live conversation. `ttl: 15m` on the Muse entry
hands the cards back when idle. This route is therefore a deliberate, visible
lane switch, not a free extra model.

maxInputTokens mirrors the engine's own startup report for this entry:
`--max-model-len 131072 [auto]` = the checkpoint's training context (52
layers, 131072 ctx). KV is not what caps it here: the cache grows to 3.63 GiB
a card = 1,068,416 tokens, ~8.2 concurrent full-window sessions. llmkube's
generic runtime carries no contextSize/vllmConfig, so
scripts/validate-llm-catalogue.py cannot see the backend value and cannot
check this mirror - it is hand-mirrored from the live `[muse-glimmer]`
STARTUP REPORT, same as `flashnext-deleuze` above it.

NO supportsVision, deliberately. The engine publishes `image: false` for this
entry and the fleet pins `mm-max-patches: 0`, because the first image ever
sent here segfaulted the ViT path on gfx1201 (exit 139, container restart) and
one shared process means that took `flashnext-deleuze` down mid-task with it.
The refusal is now a clean 4xx, but it fires only AFTER the planner has swapped
the model in - an image to this alias still evicts the agent lane to be told
no. Keep any client-side `auxiliary.vision` off this name.

Reasoning: the engine publishes `reasoning: true` with `reasoning_efforts:
null` - thinking is always on and NO named level exists, so the honest wire is
to omit reasoning fields entirely (mirrored in ../../model-caps.yaml). It is a
verbose reasoner: under ~600 max_tokens the answer stays in
`reasoning_content` and `content` comes back empty, which is why
`maxOutputTokens` is generous rather than tight.

`muse-glimmer` is the fleet entry name, which in radiance 2.x IS the
served model id (served-model-name is gone). `muse` is also registered as
a lane-side alias; use the canonical id here so LiteLLM's request names
exactly what /v1/models publishes.

Same os.environ/ indirection and the same bearer as `flashnext-deleuze`:
one radiance process, one key. The value lives in 1Password
(kubernetes/Radiance, field API_KEY), reaches the proxy as RADIANCE_API_KEY
from the radiance-api-key Secret, and no key literal sits in git.

Matches the sibling alias on the same lane: a displaced entry has to
reload inside the lane's `load-timeout: 600s`, and a reasoned essay at
~73 tok/s on one stream needs its own room on top of that.

The engine's own capability banner for this entry: chat, tools, reasoning,
grammar, logprobs true; image false. Upstream's container card lists tool
calls among "not checked", so this claim is the engine's, not a measured
round trip - re-verify with a tools array before trusting it blind.


## `kubernetes/apps/llm/litellm/app/models/heretic-deleuze.yaml`

Backend: the `gemma4-heretic` entry of the Radiance 2.x fleet on Deleuze
(InferenceService/radiance, runtime generic, tp 2 on both Radeon AI PRO
R9700s) - Gemma 4 31B it, heretic-ara abliteration, in the upstream-blessed
i8g container /models/radiance/gemma4-31b-heretic-ara-i8g.rad (33.37 GiB,
60 layers, 5376 embd, n_ctx_train 262144, converted from
src/gemma-4-31b-it-heretic-ara). Chosen over the same author's 20 GiB a4
build on its published numbers: mean KL 0.00249 vs 0.0529 and 98.7% vs 94.4%
top-token agreement against bf16.

apiBase is the SAME Service as `flashnext-deleuze` and `glimmer-deleuze`: the
fleet is one radiance process serving four entries on one port, and all three
LLM entries sit in the fleet's `one-at-a-time` exclusive group. tp 2 means
this entry wants BOTH cards, so selecting it is a deliberate, visible lane
switch, not a free extra model. Measured on this lane 2026-11-20: Gemma loads
in 8.3-11.1 s holding 20.15 GiB a card, and flashnext is UNLOADED (0.21 s, no
host copy - the pinned-host budget cannot hold both) rather than parked, so
whoever comes back pays a full cold reload plus a re-prefill of every live
conversation. `ttl: 15m` here hands the cards back once it goes idle.

maxInputTokens mirrors the FLEET PIN `max-model-len: 65536`, NOT the
checkpoint's 262144 training context - the pin is what the engine accepts.
Length is not what KV starves here: the engine's own plan for this entry is a
cache that grows to 12.12 GiB a card = 527,552 tokens = 8.0 concurrent
sessions at the full 65536. llmkube's generic runtime exposes no contextSize,
so scripts/validate-llm-catalogue.py cannot see the backend value and cannot
check this mirror; like its siblings it is hand-mirrored from the lane's
STARTUP REPORT.

supportsVision: true, MEASURED rather than assumed. The engine loads this
checkpoint's bf16 encoder tower onto the cards (`placement: encoder towers
(1.03 GiB a rank) vram`) and reports `media: images and video through
'vision'`, an image becoming at most 280 soft tokens. Probed on 2026-11-20
with synthetic 96x96 PNGs: prompt tokens 291/289 (280 of them image tokens, so
the encoder really ran), answers "Red" and "1" - both correct - and container
restartCount stayed 0.

That probe is the whole reason this gate is not simply copied from the model
card: the first image ever sent to this shared process class segfaulted the ViT
path on gfx1201 (Muse, exit 139) and took the agent lane down with it, and a
boot warm-up would never have caught that, because warm-up loads weights and
sizes pools without ever running the encoder. One process, four entries, so an
image here is still an availability decision - it just happens to be a safe
one now.

Reasoning: the engine publishes `reasoning: true` with `reasoning_efforts:
null` - thinking is always on and no named level exists, so omit reasoning
fields on the wire (mirrored in ../../model-caps.yaml, as for
`glimmer-deleuze`) and add NO reasoning_override on the wire. It is a verbose
reasoner: a one-word answer spent 35 of 37 completion tokens in
`reasoning_content`, so `maxOutputTokens` stays generous or `content` arrives
empty.

The fleet entry name IS the served model id in radiance 2.x
(served-model-name is gone). `heretic` is registered lane-side as an
alias; name the canonical id so LiteLLM asks for exactly what /v1/models
publishes.

Same os.environ/ indirection and the same bearer as the two siblings on
this lane: one radiance process, one key. The value lives in 1Password
(kubernetes/Radiance, field API_KEY), reaches the proxy as
RADIANCE_API_KEY from the radiance-api-key Secret, and no literal sits in
git.

Matches the siblings on this lane: a displaced entry has to reload
inside the lane's `load-timeout: 600s`, and a reasoned answer at ~89
tok/s decode on one stream needs its own room on top of that.

Capability banner read off /v1/models while the entry was resident, then
corrected by traffic: chat, tools, reasoning, grammar, logprobs true.
Tools are MEASURED, not merely published: finish_reason tool_calls with
arguments {"city": "Denver"}. Vision is measured too (see the header).


## `kubernetes/apps/llm/litellm/app/models/inkling-deleuze.yaml`

Backend: the `inkling-2-mini` entry of the Radiance 2.x fleet on Deleuze
(InferenceService/radiance, runtime generic, one process serving five entries
on one port, tp 2 on both Radeon AI PRO R9700s) - Thinking Machines' Inkling 2
Mini in the only container that engine serves:
/models/radiance/inkling-2-mini-iq4r-v4.rad (14.43 GiB, IQR-V4 four-bit routed
experts, rotated int8 attention/head/embedding, incoai's DFlash2 drafter, bf16
vision tower; sha256
1522e6d7e0432cd8308ba0478a969d678648d0245983d05e964caecb4b03dcc9).
It needs radiance 2.3.0 or newer on the fleet: arch/inkling2 does not exist before it.

apiBase is the SAME Service as flashnext-, glimmer- and heretic-deleuze, and
the same consequence applies: this entry is in the fleet's `one-at-a-time`
exclusive group, so a request here displaces qwen3.8-flash-next - the agent
lane - and the next flashnext request pays a reload plus a re-prefill of every
live conversation. It is a deliberate, visible lane switch, not a free extra
model, and it takes no GPU that is not already claimed. It is the cheapest
switch of its kind on this lane (14.43 GiB to read, against heretic's 33.37),
and the only one whose published throughput was measured on this exact card
pair: 190 / 427 / 658 tok/s at 1 / 4 / 8 streams on essays, 240 / 550 / 790 on
code, 358 / 811 / 1116 on step-by-step arithmetic, with `draft-window:
adaptive` and int8 KV. `ttl: 15m` on the entry hands the cards back when idle.

maxInputTokens mirrors the fleet's 262144-token context, raised from the
container card's 200000-token serve preset. The fleet reserves KV for all
eight full contexts. scripts/test_inkling_kv_config.py guards this mirror and
the OpenCode limit because the generic runtime exposes no contextSize.

WHAT IS AND IS NOT MEASURED HERE, because this lane has been taken down by an
assumed capability before (Muse's first image, 2026-11-19: exit 139 in the ViT
path, and one shared process meant flashnext went with it):
  - supportsVision is FALSE although the container ships the tower. The engine
    loads it (`vision-tower-placement: vram`, whole tower per rank because
    encoders are not sharded) but warm-up only loads weights and sizes pools -
    it never runs the encoder - so no image has ever been through this arch on
    gfx1201 from this fleet. Flip it to true only after a probe on this entry
    answers correctly from image soft tokens with restartCount 0, as
    heretic-deleuze's 2026-11-20 probe did.
  - supportsFunctionCalling is the container card's claim (its own words: "The
    server speaks the OpenAI API ..., with tool calls, reasoning and image_url
    parts"), NOT a measured round trip through this proxy. Prove it with one
    tool-call round trip before agents rely on it. The effort channel is
    corroborated through both consumer keys: all seven named levels and the
    omitted default returned the expected numeric conditioning value. Evidence:
    plans/llm/artifacts/2026-11-27-inkling-effort/probe-results.json.
    Self-reports corroborate rendering, not runtime code. `none` still produced
    reasoning_content, so it is minimum effort rather than guaranteed off.
  - model-caps IS curated for this name now, from the upstream Mini chat
    template (huggingface.co/thinkingmachines/Inkling-2-Mini, chat_template.jinja):
    none=0, minimal=0.1, low=0.2, medium=0.7, high=0.9 (the omitted default),
    xhigh=0.99, max=0.99 (an alias of xhigh, not a separate tier). `none` is
    minimum conditioning, NOT an off switch - the template injects
    "Thinking effort level: 0" and the model still reasons. The template ships
    no enable_thinking switch, so no off-switch level exists to advertise;
    mandatory stays true and levels stay optional (unpinned here on purpose,
    so clients choose). See ../model-caps.yaml for the caps ledger.

The fleet entry name IS the served model id in radiance 2.x
(served-model-name is gone), so this must match `inkling-2-mini` in
radiance-fleet-config byte for byte or the backend 404s. `inkling` is also
registered lane-side as an alias; ask for the canonical id, as the other
three routes on this lane do.

Same bearer, same os.environ/ indirection as the other three entries on
this process: one radiance fleet, one key. The value lives in 1Password
(kubernetes/Radiance, field API_KEY) and reaches the proxy as
RADIANCE_API_KEY from the radiance-api-key Secret; nothing here stores it.

Matches the siblings on this lane. A cold load has to finish inside the
fleet's `load-timeout: 600s`, and this request is the one that triggers
it: the entry is cold until someone asks, and it displaces the agent
lane on the way in.

Client-chosen reasoning_effort is forwarded (unpinned here on purpose:
the alias publishes the full template ladder, so a server-side pin would
silently override the client's choice - see the thinking_levels comment
below). Same stanza form as the coder alias.

Generous, not tight: Inkling has a thinking channel, and a small budget
buys `content: ""` with the answer left in reasoning_content (the same trap
both siblings document for their models).

What a client may choose: the levels the upstream Mini chat template
accepts (none=0, minimal=0.1, low=0.2, medium=0.7, high=0.9 [the omitted
default], xhigh=0.99, max=0.99 [an alias of xhigh]). None is minimum
conditioning, NOT an off switch - the template always injects a
"Thinking effort level: N" system message, without a hard-off control (see
../model-caps.yaml, curated from the template, with live corroboration
recorded at plans/llm/artifacts/2026-11-27-inkling-effort/). Reads by the
pi llm-proxy-refresh extension; clients should clamp to this list and
never send anything else.


## `kubernetes/apps/llm/litellm/app/models/kustomization.yaml`

Retired 2026-11-20: qwen3-8-27b, muse-glimmer-30b and maya-m (the Iggy
lanes) are deregistered here so Flux prunes their LiteLLMModels; their
weights stay archived on the NAS.


## `kubernetes/apps/llm/litellm/app/models/reranker.yaml`

Retrieval-floor alias (Track B). NOT the openai/ provider on purpose:
LiteLLM rejects rerank through it ("Unsupported provider") - the same
finding that made Jory keep his rerank entry explicit. The infinity
provider speaks the Jina-style /rerank API that llama-server's --rerank
mode exposes; apiBase deliberately has no /v1 (the provider appends the
path itself).


## `kubernetes/apps/llm/litellm/app/models/worker.yaml`

Role alias (routing teardown S11 / plan.md T1.2): the mechanical delegate -
yaml edits, bash, file work, limited coding. Points at the Deleuze radiance
fleet's qwen3.8-flash-next entry (same Service as `flashnext-deleuze`; the
Iggy vLLM lane it used to target is retired, weights on NAS archive).
Thinking defaults low: worker
turns are many and mechanical, and thinking tokens are latency multiplied by
turn count. Zero costs keep the free/paid split legible in the dashboard.

Deliberate under-declaration: the backend serves 262144, this alias
advertises less on purpose, so the validator's context mirror accepts
the gap instead of failing it. Without this annotation any mismatch
against the backend is an error.

Held at 65536 against a 262144-serving backend on purpose: fan-out
stays cheap and the delegate role never needs the full window.
Retired 2026-11-20: this alias used to point at the qwen3-8-awq-iggy
vLLM lane, whose real ceiling WAS 65536 (fp8 KV on one 3090); that lane
is parked and its weights are on NAS archive, so the number below now
tracks a deliberate budget, not a backend limit. Raise it in the same
change if the role ever needs more.

Advisory, not a guard rail - verified 2026-08-28: a 257,600-token prompt
sent to this alias was ACCEPTED and answered. LiteLLM publishes
max_input_tokens as capability metadata for clients to plan against and
enforces only the backend's real ceiling. A client that ignores it gets
a four-minute prefill, not a 400.

ONE level, and it is the one pinned in params.additional above - not
the levels the chat template knows. thinking_levels answers "what can a
CLIENT actually choose here", and on this alias the answer is nothing:
verified 2026-08-28 that LiteLLM's server-side reasoning_effort
overwrites whatever a client puts in chat_template_kwargs.

Listing the pinned level alone leaves a client offering
exactly the two outcomes that are real: this effort, or thinking off -
`enable_thinking: false` is NOT overwritten, since the pin does not set
it, and does zero the reasoning output (verified same day).

Raising the level for a whole role is a change to this alias's reasoning_effort, not a client
setting. A caller who wants to choose per-request should use
flashnext-deleuze directly, which advertises the full ladder.

