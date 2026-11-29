# Retired serving modes

> Historical only (retired 2026-09-12). Qwen and Muse now own fixed GPU UUIDs
> through the NVIDIA runtime. The mutating `llm-split`, `llm-dark`, and
> `llm-normal` recipes were removed; `just kube llm-mode` is read-only. These
> files remain as experiment records and are excluded from every Kustomization.
>
> **Two facts in that banner have since aged out (checked 2026-10-23):**
> the qwen-3-8-fp8 lane these recipes describe is gone (`resources/disabled/`,
> no deployment in `llm`), and lanes no longer pin fixed GPU UUIDs —
> `qwen38-awq-iggy.yaml` schedules through the NVIDIA device plugin with no UUID
> override. The 262144/131072 context numbers and the reviewer-role wording
> below are era-specific and are not what the live catalogue advertises.

These are archived alternate specs for the former shared Qwen service and CUDA
development pod. They are retained as experiment records only.

**These files are not part of any Kustomization and Flux never applies them.**
Flux's generated root scan adds a directory as a resource and stops descending
as soon as it finds a kustomization file, so `llmkube/` is pulled in through
its own `kustomization.yaml` and this directory is never read. Git is always
NORMAL. The mode recipes no longer exist and these manifests must not be
applied manually.

| Mode | GPU 0 | GPU 1 | Local serving |
| --- | --- | --- | --- |
| NORMAL | Qwen 3.8 FP8, TP=2 | ← same | full, 8 seats, MTP, 262k |
| SPLIT | single-card 4-bit Qwen | dev pod | degraded, 1-2 seats |
| DARK | dev pod | dev pod | none |

## How the switch works, and why it reverts cleanly

Each target suspends the affected Flux Kustomizations, then server-side applies
a **complete replacement** object *using Flux's own field manager*
(`kustomize-controller`). Because the manager is the same, apply semantics do
the bookkeeping: fields the manager owned and no longer sets are removed, so
`llm-normal` - which is nothing but `flux resume` plus a reconcile - restores
git exactly, including dropping the fields only a mode file sets.

Three rules follow from that and must not be broken:

- **Every mode file pins `metadata.namespace: llm`, and every apply passes
  `-n llm`.** Flux injects the namespace from its Kustomization, so manifests
  it renders never need one; these are applied by hand and inherit whatever
  the operator's kubectl context points at. When that context is `default` the
  apply *succeeds*, the objects land in the wrong namespace, and every check
  downstream passes against the untouched originals - so the switch reports
  success and changes nothing. This happened once; both belts stay on.

- **Never switch modes with `kubectl patch`/`edit`/`scale`.** Those record
  ownership under a different manager, and Flux's re-apply then cannot remove
  what they set: the cluster stays stuck in the mode after `llm-normal` claims
  to have left it.
- **Mode files must be complete objects**, not fragments. A partial apply under
  the shared manager strips every field it omits.

The mode targets assert the resulting spec before waiting on any rollout, for
the same reason: `kubectl rollout status` against an object the apply never
touched returns success immediately, turning a silent no-op into a green
result.

DARK sets **`spec.suspend: true`**, not `replicas: 0` and not a delete. The
LLMKube operator co-owns `.spec.replicas` and writes it back, so an apply that
sets a different value is refused as a field-manager conflict; Flux only avoids
that conflict because it applies the value the operator already wants. Forcing
it would leave the operator and Flux disagreeing about the field. `suspend` is
the field the CRD documents for this, nothing else owns it, and clearing it is
just Flux's next apply omitting it. With no pod running, the DARK spec may omit
the runtime detail the NORMAL spec carries - there is nothing for the omitted
fields to configure, and Flux restores them on the way back.

## The degraded serving candidates

Both keep `metadata.name: qwen-3-8-fp8` and `endpoint.port: 8000`, so the
Service keeps its name, the LiteLLM catalogue is not edited, and the catalogue
validator stays green. Only the thing behind the address changes.

- **`split-a-llamacpp.yaml`** - Unsloth Dynamic V3 GGUF on llama.cpp. ~17.6GB
  of weights leaves real KV headroom; llama.cpp's MMQ kernels use the card's
  integer tensor cores. No MTP, `--parallel 2`, no vision.
- **`split-b-vllm-nvfp4.yaml`** - the 4-bit mixed-precision safetensors build
  on vLLM's pre-Blackwell weight-only path. Keeps continuous batching and the
  8-bit-activation quality ceiling, but ~22.6GB on a 24GB card is marginal:
  context is cut to 16k with 8-bit KV, and whether it fits at all is the
  question the A/B answers.

Selection rule: keep whichever clears **20 tok/s single-stream decode with at
least 16k usable context**; ties break toward B, which additionally keeps a
4-bit-storage GEMM path warm on the serving card.

**Result (2026-08-24): A is the degraded mode.** It measured 35.34 tok/s
single-stream with 24,576 usable tokens per request and two working seats,
clearing both bars. B never reached the bars - it loads all 21.81 GiB and then
crashes in vLLM 0.25.1's compressed-tensors W8A16-FP8 path on this
checkpoint's quantised `lm_head`, so its VRAM fit is still an open question
rather than a measured failure. Details are in each mode file's header.

Two things A's run settled that the plan had marked unverified: llama.cpp
ignores this model's MTP block entirely (no speculative decoding), and
`contextSize` is divided by `parallelSlots` rather than shared across them.

## Known consequence of leaving the catalogue alone

LiteLLM keeps advertising its per-alias budgets (262144 on the passthrough
alias, 131072 on worker/reviewer) in every mode, because the catalogue is not
touched. In SPLIT the backend serves 48k (A) or 16k (B), so a prompt longer
than that fails at the backend instead of being refused by the proxy. That is accepted: the alternative is editing the catalogue on every
switch, which is exactly the drift this design exists to avoid. `worker` and
`reviewer` carry no fallback by standing decision, so in DARK they simply fail
and the coordinator escalates after reading the failure.

## `kubernetes/apps/llm/llmkube/modes/cuda-dev-1gpu.yaml`

CUDA dev pod holding 1 GPU. Complete replacement for
../../cuda-dev/app/deployment.yaml, whose header explains every field that is
not about the GPU. Applied by `just kube llm-split`; `just kube llm-normal` restores
the zero-GPU form from git.

Unlike the NORMAL spec this one DOES select the nvidia runtime and drops
NVIDIA_VISIBLE_DEVICES=void, so the device plugin's allocation is what the
container sees - exactly 1 card, not the node's pair.

Namespace is pinned here on purpose. These files are applied by hand
rather than by Flux, so they inherit whatever namespace the operator's
kubectl context happens to point at - which is how a mode switch silently
lands in `default`, reports success, and changes nothing. Flux-rendered
manifests get their namespace injected by the Kustomization, so this is
the one place it has to be written out.


## `kubernetes/apps/llm/llmkube/modes/cuda-dev-2gpu.yaml`

CUDA dev pod holding 2 GPUs. Complete replacement for
../../cuda-dev/app/deployment.yaml, whose header explains every field that is
not about the GPU. Applied by `just kube llm-dark`; `just kube llm-normal` restores
the zero-GPU form from git.

Unlike the NORMAL spec this one DOES select the nvidia runtime and drops
NVIDIA_VISIBLE_DEVICES=void, so the device plugin's allocation is what the
container sees - exactly 2 cards, not the node's pair.

Namespace is pinned here on purpose. These files are applied by hand
rather than by Flux, so they inherit whatever namespace the operator's
kubectl context happens to point at - which is how a mode switch silently
lands in `default`, reports success, and changes nothing. Flux-rendered
manifests get their namespace injected by the Kustomization, so this is
the one place it has to be written out.


## `kubernetes/apps/llm/llmkube/modes/dark-serving.yaml`

DARK: no local serving. Complete replacement for the NORMAL InferenceService
with the workload suspended - see ./README.md for the field-manager rules
these files live by.

WHY spec.suspend AND NOT replicas: 0. The LLMKube operator co-owns
.spec.replicas (field manager "manager", operation Update) and writes it
back. Flux only gets away with owning that field because it applies the same
value the operator wants; an apply of a DIFFERENT value is refused outright:

  error: Apply failed with 1 conflict: conflict with "manager"
  using inference.llmkube.dev/v1alpha1: .spec.replicas

Forcing it with --force-conflicts would win the apply and then leave the
operator and Flux disagreeing about the field - the same fight this repo
already fought once in the ModelPool era. spec.suspend is the field the CRD
documents for this exact purpose ("stops the inference workload without
losing the desired replica count"), nothing else owns it, and because it is
set through a server-side apply under Flux's own manager, Flux's next apply -
which does not mention suspend - removes it again. The revert stays free.

With the workload suspended there is no pod, so this spec deliberately
carries only what the CRD needs to validate. Do not copy tuning in here,
where it would rot out of sync with the real spec; Flux restores the full
NORMAL spec on `just kube llm-normal`.

Namespace is pinned here on purpose. These files are applied by hand
rather than by Flux, so they inherit whatever namespace the operator's
kubectl context happens to point at - which is how a mode switch silently
lands in `default`, reports success, and changes nothing. Flux-rendered
manifests get their namespace injected by the Kustomization, so this is
the one place it has to be written out.

NOTE: replicas is deliberately ABSENT - see the header.


## `kubernetes/apps/llm/llmkube/modes/split-a-llamacpp.yaml`

SPLIT candidate A: Unsloth Dynamic V3 Q4 GGUF on llama.cpp, one 3090.
Complete replacement for the NORMAL InferenceService - see ./README.md for
why these files must stay complete and must be applied with Flux's own
field manager.

Namespace is pinned here on purpose. These files are applied by hand
rather than by Flux, so they inherit whatever namespace the operator's
kubectl context happens to point at - which is how a mode switch silently
lands in `default`, reports success, and changes nothing. Flux-rendered
manifests get their namespace injected by the Kustomization, so this is
the one place it has to be written out.

8000, not llama.cpp's usual 8080: the LiteLLM catalogue addresses this
Service at :8000 and is deliberately not edited when modes change.

MEASURED 2026-08-24, SPLIT A/B: 35.34 tok/s single-stream decode, TTFT
0.36s, ~1270 tok/s prefill at 8K, 51.16 tok/s aggregate over 2 seats.
Clears the >=20 tok/s bar. The NORMAL TP=2 baseline is 58.73 tok/s, and
most of that gap is MTP: llama.cpp ignores this model's multi-token
prediction block outright ("unused tensor blk.64.nextn.* -- ignoring"),
which settles the ops plan's open question - no MTP on this runtime.

CONTEXT DIVIDES BY SLOTS, it does not share. llama.cpp splits contextSize
across --parallel, so 49152 with 2 slots yields 24576 usable tokens PER
REQUEST and a 32K prompt is refused with HTTP 400 "exceeds the available
context size (24576 tokens)". That still clears the 16K bar. To give one
seat the full 48K, ask for 98304 here or drop parallelSlots to 1.

Hybrid backbone: only 16 of 64 layers are full attention, so KV is cheap
and a long window is affordable even with the whole model resident.

The served name clients see must keep matching the catalogue entry,
which sends `qwen-3-8-fp8` regardless of what is behind it.


## `kubernetes/apps/llm/llmkube/modes/split-b-vllm-nvfp4.yaml`

SPLIT candidate B: the 4-bit mixed-precision safetensors build on vLLM's
pre-Blackwell weight-only path, one 3090. Complete replacement for the
NORMAL InferenceService - see ./README.md.

DOES NOT CURRENTLY START on vLLM 0.25.1 (tried 2026-08-24). It is NOT a
VRAM failure - the engine loads all 21.81 GiB of weights and then dies in
process_weights_after_loading:

  AttributeError: 'ParallelLMHead' object has no attribute
  'output_partition_sizes'   (humming_utils.py:457, via the
  compressed-tensors W8A16-FP8 scheme)

This checkpoint quantises lm_head to FP8, and W8A16-FP8 is the scheme vLLM
picks precisely BECAUSE SM8.6 has no FP8 tensor cores - so the working
hypothesis is that stock vLLM 0.25.1 cannot serve this build on Ampere at
all, regardless of memory. Consistent with Unsloth pointing pre-Blackwell
users at GGUF instead.

The VRAM question is therefore still open: nothing here has been shown to
fit or not fit. Kept for a retest after a vLLM bump or an lm_head
workaround. Candidate A is the degraded mode until then.

~22.6GB of weights on a 24GB card. Everything below is chosen to buy back
VRAM, and the fit is still not guaranteed.

Same object as candidate A, and as NORMAL: SPLIT frees exactly one GPU, so
the two candidates are measured one at a time, in place. Re-applying the
other file is the whole switch, and `just kube llm-split a` is therefore
also the recovery path if this candidate does not fit.

Namespace is pinned here on purpose. These files are applied by hand
rather than by Flux, so they inherit whatever namespace the operator's
kubectl context happens to point at - which is how a mode switch silently
lands in `default`, reports success, and changes nothing. Flux-rendered
manifests get their namespace injected by the Kustomization, so this is
the one place it has to be written out.

Higher than NORMAL's 0.90 because there is no second worker to leave
room for, and every megabyte is contested here.

quantization is deliberately unset: the mixed 4-bit/8-bit layout is
described by the checkpoint's own config and is not in the CRD's enum.

No --speculative-config: the MTP head is another 0.85GB of weights, and
this candidate has no VRAM to spend on decode tricks.

