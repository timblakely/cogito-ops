# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/llmkube/resources/disabled/qwen-3-8-fp8-inferenceservice.yaml`

Disabled 2026-09-12. Retained as the rollback definition for the former
two-card FP8 lane; this file is intentionally absent from kustomization.yaml.
The one local backend (plan.md T1.3): a single always-on tensor-parallel
Qwen 3.8 spanning both 3090s, serving every worker/reviewer seat through
continuous batching. The eleven-member swap pool, the ModelRouter, and the
other ten InferenceServices were deleted when the target state landed -
nothing swaps, so residency is a plain replicas field, not a pool decision.

CAPABILITY NOTE (unchanged): VLLMConfig has no toolCallParser/
reasoningParser fields, so those pass as raw extraArgs; nothing validates
them at admission - a typo fails at pod startup, so re-run the tool-calling
smoke test after editing them.

Explicit now that the ModelPool is gone: residency is this file's opinion
again, and there is no controller left to fight Flux over the field (the
old fight is documented at f77bb0a4). The CRD would default to 1 anyway,
but a pool-era write of 0 would have survived pool deletion - explicit is
deterministic.

Pinned above the operator default (v0.25.1): v0.28.0 ships the fused
CUDA GDN MTP decode kernel (vllm#51674), which is compiled for sm8.6
and fuses the whole GDN decode step (gating, delta-rule recurrence,
state update, gated RMSNorm) into one launch for MTP speculative
decode. It is built only when the image is CUDA >= 13.0, so this must
be the default -cu130 tag, not -cu129; iggy's 595.x driver supports it.
Safe either way: VLLM_GDN_DECODE_KERNEL defaults to cuda and falls
back to the Triton path (logged) if any runtime precondition fails.

CPU/memory requests exist to buy QoS class, not because vLLM needs much
host RAM - the weights live in VRAM and the two TP workers hold ~2.6 GiB
RSS each. Without them this pod is BestEffort, and Talos v1.13's userspace
OOM controller picks BestEffort cgroups FIRST: it SIGKILLed this lane four
times under page-cache pressure during the D4 bench
(d4-qwen4exp-results-v2.md S7). Now that flashnext holds ~69 GiB of
anonymous memory on the same node full time, that pressure is permanent,
so the cluster's most important GPU workload must stop being its first
OOM victim.

Full ceiling, with the seats budget moved up a layer. The earlier
"seats over ceiling" retune (Idle Bench S2 / plan.md T1.1) halved this
to 131072 to buy concurrency, but the A1 sweep showed the two are not
actually traded against each other: the KV pool is sized by weights and
gpuMemoryUtilization, not by maxModelLen (277,007 tokens measured at the
262144 ceiling, 275,656 at 131072 with 8 seats - unchanged), and at real
worker shapes (<=18k KV/seat) 8 full seats occupy ~144k of that pool.
So the ceiling was free to give back, and it is restored here for the
one caller that wants it: a human talking to the Qwen/Qwen3.8-27B-FP8
alias directly.

The 131072 budget did not disappear, it moved to the role aliases -
worker and reviewer declare maxInputTokens 131072 against this backend
on purpose, so coordinated agents keep planning against the smaller
window (see their cogito.dev/context-budget annotation). Only the
HF-named passthrough alias mirrors this number exactly, and the
validator asserts that: aliases may declare LESS with the annotation,
never more.

Measured on the 2026-08-28 restart (manifest-comment convention):
  GPU KV cache size: 273,859 tokens
  Maximum concurrency for 262,144 tokens per request: 1.04x
273,859 against 275,656 at the old 131072 ceiling - a 0.65% difference,
which is the whole argument: the pool did not move, only the ceiling.

What a full-length request actually costs, so it is chosen knowingly:
262144 tokens is ~96% of the pool, so one of them preempts-and-recomputes
the worker seats around it, and prefill is the real wall. End-to-end
proof on the same restart: a 257,600-token unique-text prompt answered
correctly through the proxy in 390s cold (~660 tok/s prefill), 13s on the
prefix-cache repeat. Four-plus minutes of TTFT is fine for a human in an
interactive session and useless inside a 300s worker turn, which is
exactly why the long-context lane is the direct alias and not the roles.

fp8 is in VLLMConfig.quantization's enum, so it is typed here rather
than passed as a raw extraArg.

8 seats, PINNED by the A1 sweep (2026-08-23, full table in
plans/llm/bench-notes.md). Worst-case-prefix load, 4-16k prompts,
0.5-2k completions, MTP=3:
  conc  agg tok/s  seat tok/s  ITL p50   preempt
    2      76         55        19ms       0
    4     104         35        29ms       0
    6     115         25        44ms       0
    8     122         21        50ms       0
Aggregate saturates (~122); 8 admits two more seats for +6% agg, zero
preemptions, no ITL cliff - the ceiling is free, so take the seats.

The build carries a vision tower (Qwen3_5ForConditionalGeneration,
vision_config present) that nothing uses - vision tiers to the kristeva
CPU path and the cloud (Idle Bench S4). Dropping it returns its VRAM to
the KV pool. Flag verified present in vllm 0.25.1.

The repo ships mtp.safetensors, so this build carries an MTP head.
MTP=3, PINNED by A2's three arms (2026-08-23, bench-notes): per-seat
decode 89/62/44 tok/s (3/2/off) at conc 1; aggregate 122/115/106 at
conc 8. The model-card "2" and the vLLM acceptance warning both lose
to 3 on this build in both regimes.


## `kubernetes/apps/llm/llmkube/resources/disabled/qwen-3-8-fp8-model.yaml`

Disabled 2026-09-12. Retained as the rollback definition for the former
two-card FP8 lane; this file is intentionally absent from kustomization.yaml.
The one local Model (plan.md T1.3). Source is the NVMe hot-tier PVC; the
NFS archive (model-archive.yaml) keeps the durable copy of these weights
and of the retired fleet's. hardware.accelerator MUST stay cuda - the cpu
default silently serves from CPU, presenting as "unexpectedly slow".

Staged into both tiers by hand, then served from the hot tier.

LLMKube 0.9.18 cannot fetch a multi-file Hugging Face repo, despite the CRD
documenting hf:// as a supported scheme and stating that multi-file staging
REQUIRES an hf:// or s3:// source. The download init container shells out to
curl, so:
  source: hf://Qwen/Qwen3.8-27B-FP8  -> curl: (1) Protocol "hf" not supported
  source: Qwen/Qwen3.8-27B-FP8       -> curl: (6) Could not resolve host: Qwen
The bare form additionally makes the Model report Ready "without a
controller-side download", so the failure only surfaces later, when the
serving pod's init container dies.

Files were therefore pulled from the resolve endpoint at a pinned revision
(017b9c7af6b5689d5dd426a76e0bc077eb5ca20a) into the NFS archive and copied to
the hot tier, which also gives this model the same durable second copy as the
rest.

