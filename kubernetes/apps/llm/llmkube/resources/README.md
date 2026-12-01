# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/llmkube/resources/cache-prime-embeddinggemma2.yaml`

Cache-prime Job (Phor's pattern, cache-prime-retrieval conventions): stage
the EmbeddingGemma 2 text GGUF into the NFS archive for the A/B side-by-side
against bge-m3 on the A380. Text-only Q8_0 (271M params, ~310MB); the mmproj
vision/audio files are deliberately NOT staged - llama.cpp serves text
embeddings only, and the A/B is a text-retrieval comparison.

When changing this Job, change metadata.name too: Job pod templates are
immutable, and Flux prunes the old Job after applying the new one.


## `kubernetes/apps/llm/llmkube/resources/cache-prime-qwen38-int8.yaml`

Stage the INT8 W8A16 DFlash2 build and its matching W8 drafter into the NFS
archive and iggy's NVMe hot tier.

NEITHER IS CURRENTLY SERVED. The lane runs the sibling INT8-W8A16-MTP build
(see models.yaml) because this build packs its embedding table and vLLM
0.29.0 cannot load that: "no module or parameter named
embed_tokens.weight_packed in Qwen3_5Model". The club-3090 patch the model
card credits for it does not exist in that repo's current tree.

They are staged anyway, and deliberately: the packed embedding is worth
~1.12 GiB of KV pool if vLLM ever grows support, and re-pulling 30 GB to
test that later is the expensive part. The staged trees are NOT owned by this
Job - the manifest creates no PVC or PV, the files sit on the shared
llmkube-model-cache hot tier and the llm-model-archive NFS claim - so holding
this Job out of the kustomization (done 2026-11-19, after the Nov 17 recreate
burned its full 6 h deadline and left llmkube-resources Healthy=False) does
not delete them. Verified that day: /hot/Qwen3.8-27B-DFlash2-W8 and
/hot/qwen-3-8-int8-w8a16-dflash2 both exist on iggy's NVMe, and
/archive/llmkube/Qwen3.8-27B-DFlash2-W8 carries its 2172742656 B
model.safetensors (the INT8 trunk directory exists on the hot tier but its
contents were not enumerated). Keep the weights until the untried-lever entry
in plans/llm/bench-notes.md is retired; delete the files, not just the Job,
when that lever is abandoned.

Both repos are pinned by revision and every LFS blob is verified by sha256
in the archive and again after its atomic install into the hot cache.

Job pod templates are immutable and Flux prunes the old Job after applying
the new one: rotate metadata.name when changing this file. Note that YAML
comments are stripped from the rendered object, so editing only comments
does NOT trigger that recreation.


## `kubernetes/apps/llm/llmkube/resources/cache-prime-retrieval.yaml`

Cache-prime Job (Phor's pattern, plan.md conventions): stage the retrieval
floor's GGUFs into the NFS archive with the official HF tooling. The floor
serves DIRECTLY from the archive - the NVMe hot tier is openebs-hostpath on
iggy (RWO, node-local) and cannot mount on kristeva; two ~700MB GGUFs over
NFS load in seconds, so the hot tier is not missed.

When changing this Job, change metadata.name too: Job pod templates are
immutable, and Flux prunes the old Job after applying the new one.


## `kubernetes/apps/llm/llmkube/resources/cache-prime-single-card.yaml`

Stage the single-card candidates into the NFS archive with the official HF
tooling (the cache-prime pattern; LLMKube cannot fetch multi-file HF repos
itself). ~41GB over the download link, never through the desktop.

The mmproj companions are deliberately NOT staged: the cluster already
serves text-only (--language-model-only) and routes image traffic to
kristeva's CPU vision lane, so a vision tower on the degraded card would
spend VRAM that KV needs.

Job pod templates are immutable and Flux prunes the old Job after applying
the new one: rotate metadata.name when changing this file.

16Gi, not the 4Gi the sibling prime Jobs use. Those stage
files of a few hundred MB; this one pulls a single 22.6GB
shard, and hf_xet's concurrent range fetches scale their
buffers with file size and worker count. v1 died on the 4Gi
ceiling partway through that shard, after the small files had
already landed - which is why a retry looks like it is
"doing nothing" until it reaches the big file again.


## `kubernetes/apps/llm/llmkube/resources/embeddinggemma-2-floor.yaml`

EmbeddingGemma 2 (text lane) - A/B side-by-side against bge-m3 on the
retrieval floor's A380. Deliberately NOT wired into litellm yet: this is a
shadow endpoint for retrieval-quality comparison before any embedder alias
switch. Text-only Q8_0 (271M, ~310MB); the 740M multimodal encoders are not
servable through llama.cpp's OpenAI API.

Runtime: pinned to the server-intel amd64 digest (build b11459) which is
AFTER upstream 4fbc76de "model: support embeddinggemma2" - the tag the
existing floor pods pull (Aug 21, b10548) does NOT know this architecture.
Do not "simplify" this back to the floating tag.

Gemma-embedding2 advertises a 262k GGUF context but is trained/published
at 8k; 8192 also keeps the A/B apples-to-apples with bge-m3. Pooling is
LAST and recorded in the GGUF (pooling_type=1), so no --pooling override.


## `kubernetes/apps/llm/llmkube/resources/exclusive-gpu-rollout-policy.yaml`

Only mutate Deployments owned by LLMKube InferenceServices. The binding
below further limits this to the two explicitly UUID-bound GPU lanes.

Replacing the complete strategy also removes rollingUpdate, which is
invalid beside type=Recreate. JSON Patch "add" replaces an existing
object member and creates it when the member is absent.


## `kubernetes/apps/llm/llmkube/resources/gemma-4-12b-amnesia.yaml`

Gemma 4 12B (it) on Amnesia's RTX 5070 Ti - the preemptible local lane.

Weights are served straight from the NFS cold tier (/model-source), the
vision-cpu pattern: a single 12.7 GB Q8_0 file that lives entirely in VRAM
once loaded, so the mmap page-in over LAN is a startup cost only and no
node-local PVC is warranted. Staged by cache-prime-gemma-4-12b-v1.

Q8_0 is the fp8-class fidelity tier: llama.cpp has no FP8 weight path and no
FP8 checkpoint exists upstream; Q8_0 is the nearest fidelity/size point.

VRAM budget (16303 MiB card, driver leaves ~15.8 GiB to the process):
  weights 11.8 GiB + KV (q8_0) 2.15 GiB @ 32k + compute buffers ~1 GiB
  ~= 15.0 GiB. 32768 is the guaranteed-fit window; plans/llm/
  gemma-4-12b-amnesia-2026-10-07.md records the bench ladder toward 65k.
  KV is cheap here because 40 of the 48 layers are sliding-window (1024):
  q8 KV costs 2.15/4.25/8.4 GiB at 32k/64k/128k.

Priority: LOW by standing design. Amnesia is the Fenrir gaming node; a
Direwolf session pod carries gaming-interactive (20000, PreemptLowerPriority)
and reclaims the card from this lane (llmkube-low, 1000) the moment one
launches. Do not raise this.

unsloth/gemma-4-12b-it-GGUF @ fc034cfff751157913579611efad8462ac1be606
sha256 f20e7ff1be28c283eeeb18fc895733791c56a5851d5cd3fe9691b7f7d12afa72
(verified at stage time by the cache-prime Job; pvc:// sources are
already-staged read-only mounts, so the operator runs no download).

Same pinned build the FlashNext Amnesia lane ran on this exact
card/driver: gemma4 arch + the 2026-09-04 gemma4 vision fix + Gemma4 MTP
are all in; CUDA arch 120a (Blackwell) is compiled in.

Staged 2026-10-07 by manual/cache-prime-gemma-4-12b.yaml (all three
sha256s verified OK in-job); unsuspended the same day.

Was 768. Gemma needs non-causal attention over its vision prefix, and
llama.cpp cannot split a non-causal batch: llama-context.cpp asserts
(causal_attn || n_ubatch >= n_tokens_all). So n_ubatch is a hard ceiling on the
image tokens of a single request, and an image over it aborts the server
(exit 139) instead of answering. Measured 2026-10-23: 1280x960 = 539 image
tokens was fine, 1920x1080 (~910 by the linear-in-area scaling this projector
shows) killed the container. ubatch costs no KV - KV is sized by contextSize -
and cannot exceed batchSize, so 1024 is the ceiling that costs nothing here.

Unified multimodality: the 35M embedder projector. It stays on the CPU on
purpose, unlike the Muse lane: this projector is 175 MiB F16 and encode-only
(max_tokens: 1) costs 0.20 s at 320x240, 0.24 s at 640x480, 0.43 s at
1280x960 - there is nothing to win by offloading it, and amnesia's 5070 Ti is
the gaming GPU (2458 MiB free with this lane loaded), so keeping ~150 MiB of
projector off it is the better trade. The catalogue now declares
supportsVision: true (verified by colour round-trip 2026-10-22), so the old
"text-only until verified" gate below no longer applies.

Ceiling, not a tuning knob. --image-max-tokens only applies to projectors
with dynamic resolution, and this one qualifies (image tokens scale linearly
with pixel area), so this bounds the non-causal batch that uBatchSize above
asserts on: 768 image tokens, 256 below uBatchSize, because the assert is on
the whole batch rather than the image alone. Without a bound, any large
enough screenshot (4K measures ~3600 tokens) re-triggers the exit-139 abort
at any uBatchSize worth running. Raising this needs uBatchSize raised with it,
and batchSize is the hard limit at 1024.

Claim both time-sliced units so nothing else can consume the rest of
the card's VRAM behind our back.


## `kubernetes/apps/llm/llmkube/resources/iggy-radiance-rccl-stage.yaml`

HELD OUT of the kustomization since 2026-11-19 (see
resources/kustomization.yaml). Two reasons, both measured:

 1. It could never have run. iggy carries
    workload.cogito/dedicated=ml:NoSchedule and this pod only tolerates the
    control-plane taint, so the pod sat Pending for 2d21h
    ("3 node(s) had untolerated taint(s), 4 node(s) didn't match Pod's node
    affinity/selector") while holding llmkube-resources Healthy=False. Add the
    dedicated=ml toleration before this is ever registered again.
 2. Its payload is already installed and in use: /hot/iggy-radiance-rccl
    (the llmkube-model-cache claim) holds librccl.so.1 (873325984 B) and
    libiggy-rccl-compat.so, both dated Sep 29, and
    inferenceservices.yaml:60-62 mounts that directory into the iggy Radiance
    lane. Re-running it would overwrite a live lane's RCCL library with
    whatever the pinned image carries now, so it is not a no-op: treat a
    re-stage as a deliberate lane change, not as cleanup.

Copy the RCCL compat payload into iggy's hot tier, once.


## `kubernetes/apps/llm/llmkube/resources/inferenceservices.yaml`

Radiance TP=2 on Iggy's R9700 pair. The chipset-side GPU lacks PCIe
AtomicOps hostcall support, but HIP IPC and RCCL P2P work with the tested
RCCL 7.1.1 library injected into the ROCm 7.14 Radiance runtime.

Muse Glimmer 30B on Iggy's RTX 3090 — the UNCENSORED lane.

Two changes ride together here, and the second is why the first was
necessary:

  1. Weights are the abliterated (refusal-removed) family, not Meta's
     censored KQuant build. Text, projector and drafter all come from the
     same modified lineage so the drafter is scored against the hidden
     states it will actually see.
  2. The lane moved Kristeva -> Iggy. Kristeva's 3090 was physically
     relocated into Iggy and Kristeva now advertises nvidia.com/gpu=0, so
     this object could never schedule again: clearing `suspend` alone would
     have left it Pending on a node with no NVIDIA device plugin.

Explicit generic-runtime arguments retain the three 131k slots, Q8 KV, and
the CPU projector, and name the DFlash file.

Suspended for GPU experiments; now held off alongside qwen3-8-awq-iggy
so the Maya-M trial can own both Iggy 3090s. Its NAS archive and local
weights remain intact. The initial procedural-compression work is recorded
in procedural/docs/research/findings/2026-11-12-cpu-behavioural-cost.md.

`suspend`, not removal, on purpose: Flux garbage-collects a PVC dropped from a
Kustomization, and this lane's `muse-iggy` claim holds 18.6 GiB of resumable
GGUF weights (text + matched mmproj + DFlash drafter). llmkube co-owns
.spec.replicas, so the flag is the field-safe off switch; the Model, the claim,
the alias and the key scopes all stay registered.

Consequence while suspended: the `Muse-Glimmer-30B` alias - the workstation
agent's `auxiliary.vision` lane - resolves to a backend with
no pod, so image analysis fails until this flag is cleared. Nothing else moves.

Repinned: the digest this lane carried (sha256:6ac92152...) 404s at GHCR -
llama.cpp garbage-collects untagged builds, so a pin that booted last month
can become ErrImagePull with no warning. This one is tagged
server-cuda-b11783 and was probed on Iggy's own 3090 before pinning:
libllama registers the muse-glimmer architecture, libmtmd carries the
vision projector keys, --spec-type accepts draft-dflash, and
--list-devices reports CUDA0 (24123 MiB) under runtimeClassName: nvidia.

Split request from ceiling ON PURPOSE. The 32 GiB-board pair this lane
carried (6 Gi request / 22 Gi ceiling) is retired: iggy's DIMMs went
back in on 2026-11-04 and the node reports 60.1 GiB allocatable, so the
reservation no longer has to be squeezed to share the node with the
Qwen AWQ coding lane on the other 3090.

12 Gi is the scheduling reservation. llama.cpp maps the GGUF with mmap,
so the ~17.3 GiB of weights is FILE-BACKED page cache, not anonymous
memory: it charges the cgroup - measured 15.08 GiB working-set peak on
an active pod, 1.68 GiB once idle and reclaimed - but it is clean, so
the kernel reclaims it instead of reaching for the OOM killer. The
anonymous need (compute buffers, the sampler, the CPU fallback path) is
low single-digit GiB. Reserving 12 Gi instead of 6 Gi is what stops a
packed node from reclaiming tensor pages between decode steps; that
failure reads as a slow model, not a fault.

32 Gi is the ceiling, well above the ~18.6 GiB the weights plus KV plus
buffers want. The gap is the load-bearing part: with the ceiling near
the mapped working set the kernel evicts tensor pages between decode
steps and re-reads them off NVMe every token - a slowdown, not a crash,
and easy to mistake for a slow model. Raising the ceiling buys host-RAM
headroom only; the window here is still capped by the 3090's 24 GiB, so
--ctx-size does not move with it (see the VRAM measurements in the args
below before touching that).

The two GPU lanes together now ask 44 Gi of iggy's 60.1 GiB allocatable
(Qwen 32 Gi with request=limit, this lane 12 Gi). Node limits overcommit
deliberately - the excess is reclaimable page cache, and measured whole-
node working set with both lanes loaded was 14.5 GiB of 62.7 GiB.

One 24 GiB card, not Kristeva's 128 GiB board: 393216 tokens across 3
slots was a number for the old host and would have died at cache
allocation, after the slow 16 GiB load. Single slot, and the window is
this artifact's trained context_length (131072).

KV is cheaper than the parameter count suggests. The GGUF header carries
attention.sliding_window 2048 with a pattern of 39 sliding and 13
full-attention layers (head_count_kv 2, head_dim 128), so at q8_0 only
those 13 layers scale with context: 6.91 KiB/token, i.e. 884 MiB at
131072, plus 41 MiB for the sliding layers capped at the 2048 window -
~925 MiB of KV total, against 3.45 GiB if all 52 layers were full. The
dflash drafter adds ~22 MiB (all 5 of its layers are sliding). This
doubling was predicted to cost 442 MiB and measured 402 MiB, 20072 ->
20474 of 24576 MiB. Raise further only with a fresh measurement, and move
maxInputTokens in the LiteLLM model together with this number.

Blackfrost advertises 15 draft tokens; 8 stands. Measured on this card
over 143 drafts, per-position acceptance was 133/65/33/23/18/14/6/4 for
positions 0-7 - acceptance is spent by position 5 - so the last seven
draft slots would buy nothing and still cost CUDA-graph memory. Raise only
if llamacpp:spec_decode_num_accepted_tokens_per_pos_total stays high.

The projector runs on the GPU - llama.cpp's default; the lane used to pass
--no-mmproj-offload (carried over unexplained from the Kristeva-era Muse
manifest, and later copied by the gemma lane as "the Muse precedent"). On
CPU the encoder owned the image path: measured with max_tokens=1 so these
are encode-only, 640x480 = 14.3 s, 1280x960 = 65.2 s, 1920x1080 = 130.7 s,
at 0% GPU utilisation with ~6 cores (the --threads value) burned, against
0.2 s for a 544-token text prefill. ~35-48 ms per image token, and the cost
is superlinear in patch count, so a full-HD screenshot cost more than two
minutes before the first token. --cache-prompt does not amortise it: three
byte-identical requests each paid 14.3-14.6 s.


## `kubernetes/apps/llm/llmkube/resources/kustomization.yaml`

Retired Iggy lanes stay out of the deployment; retained claims above
preserve their local copies alongside the authoritative NAS archive.
Three finished one-shot staging Jobs are deliberately NOT listed here
(muse-iggy-staging-job.yaml, iggy-radiance-rccl-stage.yaml,
cache-prime-qwen38-int8.yaml). Each one already did its work - verified on
the tiers 2026-11-19, see the header of each file - and a registered Job
that is Failed or unschedulable holds this Kustomization's health check
red forever, which makes every unrelated llmkube change look stuck. Keeping
them registered also made Flux relaunch ~50 GiB of already-finished HF
downloads on every recreate. Re-register only after rotating metadata.name,
and give the pod the dedicated=ml toleration or it can never schedule.


## `kubernetes/apps/llm/llmkube/resources/maya-m-gateway-networkpolicy.yaml`

Companion to maya-m-ingress, which keeps every other Pod off the engine.
maya-m-ingress selects these Pods too, so this policy only ADDS the internal
gateway proxy: the dashboard is reachable from envoy-internal and from
LiteLLM, and from nothing else. envoy-external is deliberately excluded, so
routing this lane onto the public gateway would fail closed at the Pod.


## `kubernetes/apps/llm/llmkube/resources/maya-m-httproute.yaml`

The MAYA-M native dashboard, following the radiance internal-dashboard
convention: an HTTPRoute on envoy-internal only, authenticated by the gateway.


## `kubernetes/apps/llm/llmkube/resources/maya-m-networkpolicy.yaml`

The native dashboard has model-management endpoints and no separate auth.
Only the authenticated LiteLLM proxy may reach it over the Pod network.


## `kubernetes/apps/llm/llmkube/resources/maya-m-oidc.yaml`

Same Pocket ID gateway-authentication convention as the radiance lane: the
engine's dashboard has no authentication of its own, so the gateway supplies it.
The maya-m-oidc Secret is minted by the Pocket ID operator from this client.


## `kubernetes/apps/llm/llmkube/resources/maya-m-storage.yaml`

Retain the pinned Maya-M shards and generated pack on Iggy's fast NVMe.
The manual staging Job is not a Flux health dependency and starts no server.


## `kubernetes/apps/llm/llmkube/resources/maya-m.yaml`

GLM-5.3-Flash's native 1048576-token window; both parallel seats size to
it (streamed KV ~6.5 KB/token/seat), absorbed by the RAM tier at start.
Mirrored to the runtime config copy by COGITO_MAYA_CONTEXT_SIZE.

Calibration survives Pod replacement; the image seed never overwrites it.


## `kubernetes/apps/llm/llmkube/resources/model-archive.yaml`

COLD TIER of the two-tier model cache.

This is the pre-existing NFS model archive on the NAS, surfaced in-cluster so
LLMKube can stage weights from it with `Model.spec.source: pvc://`. It is a
statically provisioned PV rather than a dynamic nfs-slow claim because it must
land on an *existing* directory that already holds ~336GiB of model weights -
nfs-slow would provision a fresh empty subdirectory under Kubernetes/ instead.

The tiering works like this:
  cold (here, NFS)  -> Model.spec.source: pvc://llm-model-archive/llmkube/<model>
  hot  (NVMe)       -> llmkube-model-cache PVC on openebs-hostpath, on iggy
The operator's download init container copies cold -> hot on first serve, so
a cache miss costs a LAN copy instead of a re-download from Hugging Face.

Under llmkube/ each model is a directory of real files with their upstream
names, hardlinked from cache-manager's content-addressed blob store (so this
occupies no extra space on the NAS, and the original artifacts/ tree remains
untouched as a fallback).

Nominal only - NFS enforces no quota, and the share has ~6.7TiB free.
Sized to comfortably exceed the ~336GiB working set.

Retain, emphatically: this volume points at the authoritative archive of
model weights that are expensive to re-download and, for the quantized
ones, effectively impossible to reproduce byte-for-byte. Deleting the PVC
must never delete the data.

No mountOptions on purpose. Talos's in-tree NFS client rejects the
nfsvers=4.2/nconnect options the nfs-slow StorageClass uses
("mount.nfs: Protocol not supported"), and the long-running cache-manager
mounts this same export with plain defaults, so defaults are the
known-good configuration on these nodes.

Empty string (not unset) opts out of dynamic provisioning entirely so this
binds to the static PV above rather than the default class.


## `kubernetes/apps/llm/llmkube/resources/models.yaml`

Muse files are staged together on Iggy's retained NVMe claim (see
muse-iggy-storage.yaml: cold NFS tier -> node NVMe, sha256-gated).
Request the physical GPU through the device plugin, without a UUID override.
The artifact is the abliterated family: refusal behavior removed upstream of
quantization, so this is a different model than the one that used to occupy
this name on Kristeva.


## `kubernetes/apps/llm/llmkube/resources/muse-iggy-staging-job.yaml`

HELD OUT of the kustomization since 2026-11-19 (removed from
resources/kustomization.yaml, which lets Flux prune the Job object). The trio
it stages is verifiably already installed: /archive/llmkube/muse-glimmer-30b-
abliterated and muse-iggy's hot /models/muse-glimmer-30b both carry the text
Q4_K_M (16935296896 B), mmproj (1400329152 B) and dflash (1631210720 B) files,
read directly off both tiers on 2026-11-19. Registered, the Nov 17 recreate
ran the full 6 h activeDeadlineSeconds and returned Failed/DeadlineExceeded,
which held llmkube-resources Healthy=False and made every unrelated llmkube
push look stuck. Pruning the Job does NOT touch the weights: this manifest
creates no PVC or PV - the files live on the shared llm-model-archive and
muse-iggy claims, defined in muse-iggy-storage.yaml / model-archive.yaml.
To re-stage: add the file back to resources/kustomization.yaml AFTER rotating
metadata.name, or apply it out-of-band from here.

History: this Job was held out of the kustomization for one release, because
Iggy's local-volume filesystem (/dev/nvme1n1p1 at /var/mnt/local-hostpath)
had reached 100% - 1.4M free - and an 18.6 GiB staging run had nowhere to
land. Registered, it meant every 30m sync recreated a Job that died on ENOSPC
partway through the first file and left the shared llmkube-resources
Kustomization degraded on its health check, which made every unrelated
llmkube change look stuck too.

It is registered again now that Iggy has ~100 GiB free: /var/mnt/local-hostpath/d4-work
held a stale Flash-Next D4 workspace (Aug 29, no PV, no pod, no open handles)
whose unique 100 GiB Q4KD quant and build tree were purged. The D4X-IQ4 file
survived - it is hardlinked into flashnext/, so unlinking d4-work freed the
Q4KD and left the IQ4 intact.
Stage the UNCENSORED (abliterated) Muse trio: text Q4_K_M, its matched
mmproj projector, and its matched DFlash drafter.

Two tiers, in this order, so a restart never re-downloads:
  cold  /archive/llmkube/muse-glimmer-30b-abliterated   (NFS, RWX, reusable)
  hot   /models/muse-glimmer-30b                        (this node's NVMe)

Why the drafter and projector come from the SAME abliterated family as the
text file: the Blackfrost build re-quantized both against its own modified
weights, and the card reports text + image + DFlash validated together on
current llama.cpp. Meta's own mmproj/dflash also work (the vision tower is
frozen and bit-identical across derivatives), but Meta's drafter was trained
on the censored model's hidden states, so its accept_len is lower here.

Every file is sha256-gated, copied through .partial, and verified on both
tiers before it is made visible to the lane. The expected digests are the
LFS OIDs published by Hugging Face, and both mirrors
(Blackfrost-AI/... and The-freezer/...) carry byte-identical objects, so the
digest is the contract, not the repo name.

Long enough to ride out Hugging Face throttling: the stager resumes from its
.partial, so a patient deadline beats a fast failure that restarts the pod.

Headroom for in-flight write pages: this pod streams ~19 GB, and
a 1 GiB ceiling got the writer OOM-killed on the NFS copy before
the posix_fadvise drops existed. The request stays small because
Iggy only has ~9 GiB unreserved alongside the Qwen lane.


## `kubernetes/apps/llm/llmkube/resources/muse-iggy-storage.yaml`

Node-local hot claim for the Muse Glimmer lane ON IGGY.

The lane used to live on Kristeva's 3090 and its weights on the
muse-kristeva claim. That card now lives inside Iggy and Kristeva advertises
nvidia.com/gpu=0, so the old claim can no longer serve the lane: its PV is
hostpath, therefore pinned to a node with no NVIDIA GPU to run on.

openebs-hostpath-retain + the selected-node annotation keep the staged GGUFs
on Iggy's NVMe across pod restarts, exactly like muse-kristeva did on
Kristeva. Retain matters: re-pulling ~20 GiB from Hugging Face is the
expensive path, and the NFS cold tier is the fallback, not the fast one.

The Job that fills this claim lives in muse-iggy-staging-job.yaml, which is
currently held back from the kustomization (that file's header explains why).


## `kubernetes/apps/llm/llmkube/resources/muse-kristeva-storage.yaml`

SUPERSEDED by muse-iggy-storage.yaml. Kept, like qwen38-awq-kristeva-staging,
as the record of where this lane's weights used to live: Kristeva's 3090 was
relocated into Iggy, so this claim now sits on a node with nvidia.com/gpu=0
and nothing schedules there. Do not point a lane at it.

Stage the target, DFlash draft, and projector without modifying the archive.
Copy atomically and verify each file before making it available to Muse.


## `kubernetes/apps/llm/llmkube/resources/qwen38-awq-iggy.yaml`

Qwen 3.8 27B, AWQ INT4, on one of Iggy's RTX 3090s. The coding lane:
repository changes, tests, debugging, PR preparation, for delegated work
handed down from the planner.

GPU IDENTITY

This lane was born on Kristeva's single 3090; that card now lives IN Iggy
(UUID GPU-a5982685-6ed7-6fce-8096-52d29e241396 kept its identity through
the move). Iggy carries two RTX 3090 24576 MiB (sm_86): UUID
GPU-787b1f07-4246-5ccd-5074-4bb2120f2c14 and the relocated GPU-a5982685...,
and the device plugin's default config advertises each physical card as one
exclusive nvidia.com/gpu unit (no time-slicing on this DaemonSet's default),
so one nvidia.com/gpu request is a whole card and no other workload can
share it. Following muse-glimmer-30b, the physical GPU is requested
THROUGH THE DEVICE PLUGIN with no UUID override: NVIDIA_VISIBLE_DEVICES is
what the plugin injects for the allocated device, and setting it by hand
here would fight the allocation rather than pin it. Which of the two cards
is ours is therefore asserted, not assumed - `nvidia-smi -L` in the pod
names it. Both cards are held at a 280 W cap by the nvidia-power-limit
DaemonSet (iggy branch of the wattage).

WHY IT FITS, AND WHAT IS DELIBERATELY NOT LOADED

Weights are 19.58 GiB of 24 GiB: 12.49 GiB quantised attention/MLP,
3.07 GiB GDN linear-attention (kept at higher precision by the recipe's
ignore list, which is why it costs more than its parameter count),
2.37 GiB lm_head, 0.86 GiB vision tower, 0.79 GiB MTP head. Two of those
are not resident at baseline:

  - vision tower: dropped by --language-model-only. Vision on this cluster
    lives on the kristeva vision-cpu lane and the cloud tier; nothing in
    the coding lane sends images. Returns 0.86 GiB to the KV pool.
  - MTP head: belongs to the draft model, so vLLM loads it only when a
    --speculative-config is present. Baseline runs without speculative
    decoding, so its 0.79 GiB is available headroom, not savings.

Net baseline expectation is roughly 18.7 GiB of weights, which leaves
~3.5 GiB for KV, activations and CUDA graphs. That is genuinely tight, so
context and concurrency are both pinned low and must be raised only against
a measured KV pool size from the startup log, never against the model's
advertised 262144 ceiling.

WHY THE GENERIC RUNTIME RATHER THAN THE vllm BLOCK

The same reason muse-glimmer-30b does: llmkube's model-init stages weights
into `llmkube-model-cache`, whose PV is pinned to iggy, so a Kristeva lane
cannot route through it. skipModelInit plus a direct read-only mount of the
NFS archive is the established Kristeva pattern (vision-cpu and Muse both
use it). The consequence to remember: VLLMConfig is then unused, so the
catalogue validator reads no maxModelLen from this object and CANNOT
enforce the advertised-context mirror. The LiteLLM entries that point here
are therefore held at 65536 by hand, and any change to --max-model-len
below must be made in the same commit as their maxInputTokens.

Reserve both Iggy 3090s for the Maya-M trial. Keep the NAS-backed model,
endpoint, aliases and key scopes intact; clear this flag to restore Qwen.

vLLM 0.31.0, amd64, CUDA 13.0.2, built with sm_86 in TORCH_CUDA_ARCH_LIST
(7.5 8.0 8.6 8.9 9.0 10.0 12.0), vllm commit db9527a4. Pinned by digest,
not tag: this is the release that carries the qwen3_5 architecture and the
--language-model-only flag this lane depends on, and a floating tag would
silently move that ground under a working lane.

Default (normal), stated rather than inherited. Nothing interactive runs
on Iggy's NVIDIA GPUs, and this lane holds long delegated coding tasks
that must not be preempted mid-task by lower-priority batch work. The
pair of Iggy cards also backs the suspended muse-glimmer-30b lane; if it
is resumed onto this card, the two lanes are mutually exclusive on it and
one must be scaled down first - the scheduler will not share the card.

32Gi request = 32Gi limit. Restored 2026-11-04: iggy's missing DIMMs
went back in and the node now reports 65739608Ki capacity / 60.1 GiB
allocatable, where it had been a 32 GiB box with 28.6 GiB allocatable
when this lane moved onto it. At 16 Gi the lane was running on its
ceiling, not under it: container_memory_working_set_bytes peaked at
15.34 GiB in the 24 h before this change (96 % of the limit) while the
pod was otherwise idle - exactly the page-cache pressure the matched
request/limit pair exists to absorb.

The second, measurable win is the cold path. vLLM skips its NFS
read-ahead when the checkpoint is bigger than 90 % of the cgroup limit,
so at 16 Gi the 19.57 GiB weights never prefetched and the load was the
slow ~450 s path measured on the first iggy boot. 0.9 x 32 = 28.8 GiB
clears the checkpoint, so the prefetched path should come back - read
the startup log on the next cold boot to confirm it rather than
assuming it, and note that the 1 h startup-probe budget no longer has
to carry a slow load.

Request STILL EQUALS limit on purpose: Talos's userspace OOM controller
kills BestEffort cgroups first and a prior Qwen lane was SIGKILLed four
times under page-cache pressure while it had no requests at all; the
matched memory pair keeps this cgroup out of that tier (QoS reports
Burstable, not Guaranteed, because llmkube sets no CPU limit - the
memory tier is what the OOM order keys on). It also means the ceiling
is honestly reserved: this lane plus muse-glimmer-30b (12 Gi) ask 44 Gi
of iggy's 60.1 GiB allocatable, leaving room for the DB replicas and
the DaemonSets that share the node. Page cache is
reclaimable, so a full cache throttles prefetch rather than OOM-killing
the container.

GPU-side ceilings are unchanged by this resize: --max-model-len,
--gpu-memory-utilization and --max-num-batched-tokens below are
sized against the 3090's 24 GiB, not against host RAM.

Declared, not inherited. llmkube derives the container port and the
Service target from this field and defaults it to 8080; the first render of
this lane advertised 8080 while vLLM was told to listen on 8000, which is
an endpoint that answers nothing. 8000 is vLLM's own default and matches
the apiBase port in every LiteLLM entry that points here.

Must stay byte-identical to the `openai/<name>` string in every LiteLLM
entry that points here, or the request 404s at the backend.

65536, not the model's 262144, and only reachable because the KV cache
runs fp8 below. vLLM refuses to start unless the KV pool can hold one
full-length sequence, so this number is a floor on the pool, not a cap
on usage: raising it costs KV headroom directly. Raise only from the
"GPU KV cache size" figure in the startup log.

KV cache in fp8_e4m3 (was auto = bf16). This is THE lever for context on
this card: attention KV costs 64.2 KiB/token bf16 (fitted from vLLM's
three boot-time refusals), so bf16 caps the window at ~34.8K no matter
how utilization is tuned - and utilization is already at its ceiling
(0.99 fails the free-memory startup check). fp8 halves storage to
32.1 KiB/token: 65536 x 32.1 KiB + 0.32 GiB GDN state = 2.33 GiB against
the 2.46 GiB pool, fitting with the same ~0.1 GiB margin the bf16 boot
accepted. The two-card lane's comment rejecting fp8 KV cited sm_86's
missing FP8 tensor cores, but that objection is about COMPUTE, not
storage: this vLLM's FlashAttention backend lists fp8_e4m3 as a
supported KV dtype with no sm gate (the sm90-only branch is the FA4
block-size path), and on Ampere KV is stored fp8 and dequantized to
bf16 for the attention math. Quality risk is real (e4m3 has 3 mantissa
bits) and is validated with long-context needle tests after boot; if
recall degrades, revert this flag and --max-model-len together and the
lane goes back to bf16 @ 32768.

One seat for the baseline, as specified. The recurrent-state cache for
the 48 GDN layers is sized PER CONCURRENT SEQUENCE, so unlike a pure
transformer this model's per-seat cost is not just KV: each additional
seat spends real gigabytes, which is why concurrency is a measured
decision here and not a free knob.

MEASURED 2026-10-12, first boot: 0.92 gave 0.92 GiB of KV against the
2.3 GiB that 32768 tokens requires (64 KiB/token of full-attention KV
plus ~0.3 GiB of GDN recurrent state), and the engine refused to start
with "estimated maximum model length is 9408". The card is genuinely
tight: vLLM reported "Model loading took 18.05 GiB" of a ~23.5 GiB
usable budget, so almost everything else has to come out of 5 GiB.
0.985 is not a taste value, it is the only two-decimal value that clears
both of vLLM's independent gates on this card. They pull in opposite
directions, which is what took four boots to find:
  - KV gate: 0.98 gave 2.29 GiB against the 2.328 GiB that 32768 tokens
    need ("estimated maximum model length is 32144") and refused to boot.
    Fitting the three refusals vLLM printed (9408/0.92, 24304/1.81,
    32144/2.29) gives fixed 0.322 GiB + 0.1 KiB/token, so KV scales as
    21.5 GiB per unit of utilization: 0.985 -> 2.40 GiB, margin +0.07.
  - Startup gate: vLLM compares util * 23.56 against the memory actually
    free at attach time, which was 23.3 GiB - the ~0.26 GiB the driver and
    CUDA context take before any allocation. nvidia-smi on an idle card
    reported 24126 MiB free and zero compute processes, so that gap is
    vLLM's own context, NOT a neighbouring workload. 0.99 wants 23.33 >
    23.3 and dies with "Free memory on device cuda:0 (23.3/23.56 GiB) on
    startup is less than desired GPU memory utilization".
0.985 asks for 23.21 (0.09 under the startup limit) and yields 2.40 GiB
of KV (0.07 over the requirement). Thin on both sides by design - the
card is 18.05 GiB of weights and there is nothing else to sell.
FALLBACK if it OOMs at runtime rather than at boot: 0.96 with
--max-model-len 24576 and update maxInputTokens in every LiteLLM alias
that points here. A lane that serves 24K beats one that crash-loops.

Chunked prefill with a small batch: peak activation memory scales with
this, and on a card where weights already take 18.05 GiB it is the
cheapest place to give up some prefill speed for a fit. 2048 -> 1024 ->
512 across the first three boots, each step bought KV room; 512 is where
the 32K window finally fits. Prefill is the cost, and it is the cheaper
thing to lose on a coding lane whose requests are long and infrequent.

(fp8 KV dtype is set above, next to --max-model-len. It used to be
pinned to auto here with an "sm_86 has no FP8 tensor cores" comment -
stale reasoning: the objection is about attention COMPUTE, and this
vLLM's FA2 backend lists fp8_e4m3 KV support on Ampere via store-fp8 +
dequant. Worse, leaving this pair here made argparse see the flag
twice and the LAST one won: --kv-cache-dtype fp8_e4m3 placed above
silently did nothing - check kv_cache_dtype= in the engine-init config
line, not just the args list, when this flag matters.)
Tool calls in this checkpoint's chat template are
<tool_call><function=name><parameter=k>value</parameter></function>,
which is qwen3_xml - the parser the two-card Qwen lane also used for
this same base model. Verified registered in vLLM 0.31.0.

Weights are on disk; never let the engine resolve anything from the Hub.

The weights mount must be declared here. llmkube auto-injects the pvc://
Model source as `model-source` at /model-source for the llamacpp runtime
only - vision-cpu declares no volumes and gets the mount - but the generic
runtime does not: the rendered pod for this lane came up with just shm and
tmp until this block was added. muse-glimmer, the other generic lane,
declares its own the same way.

19.58 GiB off NFS at ~1 GbE is ~3 minutes, then torch.compile and
CUDA-graph capture. Bounded generously so a slow cold load reads as
slow, not as failed.


## `kubernetes/apps/llm/llmkube/resources/qwen38-awq-kristeva-staging.yaml`

Scratch claim for staging the AWQ INT4 Qwen checkpoint onto Kristeva's NVMe.

This is NOT a serving volume. The serving pod mounts the shared
`llm-model-archive` NFS claim directly (the vision-cpu pattern), so nothing
needs a per-node hot copy at steady state. This claim exists only so the
one-shot download below has somewhere to land, which keeps ~21 GB of HF
traffic off Kristeva's root disk (/var, 463 GiB, already 133 GiB used, the
Talos container store). Deleting this file also deletes the copy - that is
intentional; the authoritative copy is the NFS archive, which is Retain.

Declared BEFORE the Job in this file and listed BEFORE it in the
Kustomization on purpose: openebs hostpath uses WaitForFirstConsumer, so an
unconsumed claim stays Unbound until a pod asks for it. Binding is therefore
driven by the pod's own nodeSelector, and a claim that binds early could be
pinned to a node other than the one the Job runs on.

30 GiB of content plus headroom for huggingface_hub's bookkeeping and
the temporary .partial files the copy step makes.

One-shot staging of cyankiwi/Qwen3.8-27B-AWQ-INT4 into the cold archive.

WHY IT IS ONE-SHOT AND THEN INERT

The serving pod reads the archive directly, so the archive being correct is
the only correctness requirement; nothing re-reads this Job's output.
`force: Enabled` means Flux DELETES and RECREATES this Job whenever the
rendered object changes. Because every sha is already in the archive and the
script short-circuits when verification passes, a recreate costs the pod
scheduling and nothing else - no 21 GB re-copy. Comments alone do not change
the rendered object, so editing commentary will not even trigger that.

GPU-SHARING HAZARD (the reason the fast path is written the way it is)

This Job must never hold GPU-adjacent memory while the lane is loading
weights. Kristeva has 128 GiB of host RAM; the archive copy is page-cache
heavy, and Talos's userspace OOM controller kills BestEffort cgroups first -
which is what an inference pod without CPU/memory requests would be. The
pod below therefore requests CPU and memory so it is not BestEffort, and the
fast path exits before touching the page cache at all when the bytes are
already verified in place. Observed cost of getting this wrong on the
sibling cache-prime Job: a re-run competed with a 28 GB weight load on the
same storage and was killed mid-copy, leaving the Kustomization red while
both tiers were actually byte-correct.

PINNING

Revision 6e134bae811fb5adac50ee042ae5f029ac6779aa (2026-09-11, HEAD of main
at staging time). Every LFS blob is pinned by the sha256 HF reports; the
non-LFS files by hashes computed independently from the same revision. A
drift here is a supply-chain event, not a version bump: recompute all of
them deliberately and say so in the commit message.


## `kubernetes/apps/llm/llmkube/resources/qwen38-awq-stage-storage.yaml`

Retain the old staging copy without deploying its retired download Job.


## `kubernetes/apps/llm/llmkube/resources/qwen38-fa2-artifact.yaml`

One-shot export of the reviewed FA2 FP8-KV plugin. The serving pod waits for
this exact artifact ID and then verifies its manifest, payload hashes, ABI,
vLLM interface, GPU architecture, and device count before loading weights.


## `kubernetes/apps/llm/llmkube/resources/radiance-api-key.yaml`

The radiance engine's bearer key, sourced from the 1Password item `Radiance`
(vault kubernetes, field API_KEY) and surfaced as a Secret exactly like every
other credential in this repo - see ../litellm/app/externalsecret.yaml. No key
literal belongs in git, not even a long-standing dummy.

The cluster contract is the item TITLE and the field LABEL, both matched
literally by the 1Password Connect store (ClusterSecretStore `onepassword`,
cluster-infra/external-secrets/stores/onepassword.yaml), so they are spelled
exactly as the vault holds them: key "Radiance", property "API_KEY".

Three consumers pin this Secret by name, so it must keep a stable name:
  * the engine        - server.api-key-env RADIANCE_API_KEY (radiance-deleuze.yaml)
  * LiteLLM           - os.environ/RADIANCE_API_KEY on the proxy (litellmproxy.yaml)
  * Prometheus scrape - bearer patched onto PodMonitor llmkube-inference
                        (../app/helmrelease.yaml postRenderers)

Rotation: external-secrets re-reads 1Password on the interval below, which only
updates the Secret. Both the engine and LiteLLM read the key at process start,
so a rotation needs both pods rolled - litellm carries
reloader.stakater.com/auto and rolls itself; the radiance pod is rolled by hand.


## `kubernetes/apps/llm/llmkube/resources/radiance-deleuze.yaml`

Radiance on Deleuze: exact TP2, disk n-grams, measured prefill span, host tier,
and a capped vision tower on the agent lane (see mm-max-patches below).

Retained node-local model cache; do not move to Ceph or add Kopia/VolSync.

2.4.1 (published 2026-11-29T23:23:38Z, upstream tag v2.4.1 = commit
fe12b49a610b6b7f57f747a84369441a258fabe3; amd64 child digest
sha256:31011253951c17a48e75dffa45fe48db4ef58768ca2b9ff83e6abb2770ad831f of index
sha256:35eeee1966e4f6e04173922e0acbe277ec6f3dc63f123adf43943273b7247db7, read
from Docker Hub's tag object, the same two-digest convention as every pin in
this file) is an engine-only bump: no serve key changes, and the only non-comment
fleet edits are three version anchors re-read at v2.4.1, which is why the 2.3
preflight copy is regenerated and manual/radiance-241-preflight.yaml exists.
Why this pin and not 2.4.0 (published six hours earlier): v2.4.1 fixes
Engine::page_back_in (core/engine.cpp) to re-initialise the kvstream residency
maps after a park discarded the elastic KV pool - 2.4.0 restored a parked model
against fresh, uninitialised pages. Park/restore is this lane's hot path: all
five entries displace each other through the one-at-a-time exclusive group on
every cacheable swap. The audit over v2.3.0..v2.4.1 (112 commits) that lets the
lane move without a single serve-key edit:
  - RAD_FORMAT_VER is still 2 (abi/rad_format.h, both tags), so the five
    containers on the PVC load under the same format gate; RAD_ABI_VERSION
    44 -> 46 is the plugin ABI (abi/rad_abi.h) and the plugins ship inside the
    image - cogito carries no out-of-tree plugin, so nothing is rebuilt.
  - core/fleet/config.cpp is a strict superset of 2.3's parser: it ADDS model
    `pool:` virtual ids and scheduler.swap-hold / scheduler.max-in-flight
    (defaults 0: off) and removes nothing, so every key this fleet sets is
    still accepted; scheduler.swap-hold and max-in-flight are deliberately
    UNSET here, keeping the lane's scheduling arithmetic on 2.3's path.
  - core/config.cpp's option table adds --control-vector-slots and
    --kv-host-tokens and extends --kv-cache-dtype with i6r and i4r (rotated
    int6/int4, "Qwen3.8-Flash-Next only"); nothing is removed. The fleet stays
    on i8 by choice - switching the agent entry to a rotated cache is a quant
    decision with its own KV-arithmetic and quality gates, not a pin bump.
  - The only new startup refusal on any arch this lane serves is in
    qwen4exp_fp8: i4r/i6r at head_dim != 256 - the lane's i8 path never
    reaches it. core/main.cpp is byte-identical across the range, so
    `radiance --check` (manual/radiance-241-preflight.yaml) still proves key
    acceptance only; container-format acceptance by the 2.4.1 plugins, weight
    presence and the pairing rule stay gated by the startup report on the roll.
  - Per entry: muse's plugin files are untouched in this range; gemma4 lands
    MTP-drafter and IQR-expert arms for Gemma 4 MoE (heretic-ara is dense, and
    the probe's refuse-by-name list for retired linear forms is documented the
    same way at both tags); inkling2 gains its content-close fix (no more
    recovery warning per answer) and opt-in control vectors (default
    `disabled`); the qwen35/qwen4exp kernels gain prefill arms; arch/common/exl3
    moved out (this lane serves no exl3 container).
  - Upstream trimmed its docs at 2.4.1 (docs/MULTIMODEL.md 987 -> 104 lines;
    OPS.md, KERNELS.md and friends likewise, content folded into
    ARCHITECTURES.md/spec.md). The section-number citations in this lane's
    fleet comments (§4.1, 6.4, 6.5, 7.1...) are provenance anchors naming the
    tag each claim was read at - as the "tag v2.1.0" stamp already is - not
    live pointers into upstream main's docs tree.

2.3.0 (published 2026-11-26T15:17:16Z, upstream tag v2.3.0 = commit
3b13fd32663ef52252a7f0be255523480aa22ffe; amd64 child digest read from
Docker Hub's tag object, the same two-digest convention as every pin in this
file) is a REQUIRED engine bump, not a routine one: the `inkling-2-mini`
entry added below is served by `arch/inkling2`, which does not exist before
2.3.0, and its container card says "Needs: radiance 2.3.0 or later". The
2.1.0 -> 2.2.0 notes this replaced are in jj history and in
plans/llm/radiance-deleuze-benchmark-2026-10-21.md; what still holds:
 - RAD_FORMAT_VER is still 2 (abi/rad_format.h, both tags), so the four
   containers already on the PVC load byte-unchanged - including the served
   Flash-Next container at model revision 8267a6738458.
   RAD_ABI_VERSION 43 -> 44 is the plugin ABI (abi/rad_abi.h): arch and
   kernel plugins ship inside the image and cogito carries no out-of-tree
   plugin, so nothing here has to be rebuilt.
 - The fleet schema is a strict superset of 2.2's, which is what lets the
   ConfigMap below keep every existing byte. Diffing what the parser accepts
   over v2.2.0..v2.3.0: core/fleet/config.cpp adds exactly two keys, both
   under memory (queue-reserve #589, pinned-numa-node #580) and removes
   none; core/config.cpp's model option table adds twelve (draft-max-lanes,
   draft-min-accept, draft-window-ckpt, dspark-walk, expert-split, ...) and
   removes none. Gate that claim before the push with
   manual/radiance-23-preflight.yaml: `radiance --check` on the 2.3.0 image
   against the exact rendered bytes of the ConfigMap below, on the new
   five-entry file. Its "2.1.0" header comment stamps which tag the flag
   translation came from; it is provenance, not a version claim.
   `--check` proves key acceptance only: read at v2.3.0 (core/main.cpp,
   byte-identical at v2.2.0) it parses, refuses unknown and not-yet-acted-on
   keys, prints one line per entry and returns - it never opens a container
   and never builds the placement plan. Weight presence, container format and
   the mm-max-patches/placement pairing rule stay gated by the startup report.
 - Two new fleet knobs are deliberately UNSET here, so nothing about this
   lane's memory arithmetic moves. memory.queue-reserve (#589) defaults to
   the 8 hardware queues a card keeps ready (~328 MiB) that 2.2 behaved as
   if it had; its own commit says "a file that says nothing behaves exactly
   as it did", and the failure it fixes is an entry claiming a whole card
   through gpu-memory-mib, which no entry here does - but it is now the knob
   to argue with if a park/restore ever comes back short on a full card.
   memory.card-headroom-mib on single-model TP budgets (#624) is the
   one-model fleet path (a one-model fleet skips the load broker); this fleet
   has several models, so its VRAM split is untouched.
 - prefill-tail-snapshot still defaults ON (core/rad_core.h at both tags), so
   the 2.2 note stands: it touches exactly what this lane runs - a lone
   spanned prefill at two ranks - and `prefill-tail-snapshot: off` on the
   entry is the pin that would hold the older reduction order.
 - `draft-window: adaptive` changed under this lane's nose (#608: each
   sequence's drafts now verify only up to the first one unlikely to be kept)
   and the Inkling-attention verify-shape landed. qwen3.8-flash-next pins
   `draft-window: fixed`, so the agent entry is not on that path; the new
   entry below is, because that is what its card measures.
 - Also in this range and aimed at what this lane serves: misaligned loads in
   the windowed paged attention over an int8 cache fixed (#540) - this fleet
   runs kv-cache-dtype: i8 everywhere; parked weights rebuilt on the CPU and
   memory ownership kept across a failed handoff (#557-#561); a warm load may
   now unload a parked model (#592).

2.x removed all server CLI flags: radiance --config FILE only. All 20
former flags live in the fleet ConfigMap below (mounted at /etc/radiance,
same shape the radiance-21-preflight --check validated out-of-band).

MEASURED 2026-11-19, and it corrects what this comment used to claim:
pushing a changed fleet ConfigMap DOES roll this pod. llmkube owns the
Deployment with rolloutPolicy.waitForIdle: false, and it deleted and
recreated the pod ~1 s after Flux wrote the ConfigMap - events show
SuccessfulDelete then SuccessfulCreate on the SAME ReplicaSet hash, so the
pod template never changed and it is the operator killing the pod, not the
Deployment controller. `POST /admin/reload` / SIGHUP behave exactly as
docs/MULTIMODEL.md 10 describes, but they only help for edits made
out-of-band inside the container; through Flux there is no in-place reload
window to hit.

Three consequences for whoever edits this file next:
 - Every push is a lane restart, and boot cost grows with each entry added:
   no entry here sets `pin`, so nothing loads before the listener opens
   (core/fleet/fleet.cpp Fleet::run: preload is `e.pin || one-model` only),
   and `scheduler.warm-up` (default true) then loads the rest in the
   background, LOWEST priority first and LATER-IN-FILE FIRST among equals
   (Fleet::run's warm_ ordering, 2.3.0). Two live consequences, both checked
   2026-11-26 against the running lane: the FIRST entry of this file is the
   one left resident (Deleuze's /health reads qwen3.8-flash-next "resident",
   muse-glimmer "parked", flux-3-klein and gemma4-heretic "cold"), and the
   warm-up does NOT load everything - §8.6 stops it once a load would have
   nowhere to put what it displaces, or once a warm load made something
   unload. So: append new entries at the END of `models:` so the agent lane
   stays the last-loaded and the new one is warm-loaded first (or skipped),
   and never before qwen3.8-flash-next. Warm-up reads each container it does
   reach off the PVC (Muse: 33.15 GiB in 6.2 s at 5.7 GB/s), so a new entry
   lengthens the Ready window; the startup probe allows 180 x 10 s.
   Schedule pushes when the cards are free: waitForIdle: false means the
   restart lands mid-conversation.
 - `radiance --check` has to gate the PUSH, not the reload. An unknown key
   is fatal at startup (core/main.cpp returns 2 before run()), so a bad file
   here crashloops the lane that serves this agent instead of being refused
   by reload. Validate against the rendered ConfigMap with
   manual/radiance-23-preflight.yaml first - it mounts its own copy of the
   new bytes, so it gates a config change the live-ConfigMap preflight could
   not (applying new fleet bytes out-of-band to gate them would itself roll
   the lane). What it does NOT cover: an entry whose weight file is missing
   or whose format this build refuses is not fatal to the process - no entry
   is preloaded here, so it shows up as `warm-up: NAME stays cold: ...`, and
   a request to that alias then fails. Stage first anyway: an entry that
   never loads is a model that was not added. A tp larger than the node's
   usable cards IS fatal (Fleet::run refuses before serving), which is why
   every text entry here is tp 2 on Deleuze's two cards.
 - Placement failures are per-entry, and the pairing rule below is one of
   them: `radiance --check` does not build the server plan, so the lane's
   startup report is the only gate for those. Read it after every push.

80Gi, raised from 48Gi on 2026-11-25. Measured that morning: the lane's
working set was 44.75 Gi = 93% of the old 48Gi cgroup
(container_memory_working_set_bytes, 17 samples since the 05:22Z roll, p50
44.72; the six days before it p50 38.50), and 2.x derives the fleet's
pinned-host budget as 3/4 of this limit, so the cap was 36Gi. The boot
trims itself to it: "checkpoint slots: auto: 68 linear-state snapshot(s) of
112.73 MiB in pinned host memory (7.49 GiB) ... 80 wanted, held to what the
host can pin: the memory cgroup at /sys/fs/cgroup, which leaves 19.57 GiB,
less 8.04 GiB still to be allocated and 4.00 GiB to spare" (05:26:17Z) - 12
of the 80 wanted snapshots refused before a single request landed.
Scheduling is safe: Deleuze has 125.69 Gi total / 70.40 Gi available, its
allocatable is 123.10 Gi, and total pod requests here were 50.62 Gi, so
this moves the node to 82.62 Gi requested with ~40 Gi of slack.
What this does NOT do: change any VRAM claim. That is card-bound
(radiance_fleet_vram_bytes reads 29.578 Gi a card, was 28.710 before the
vision tower), and the cards' 1.64/1.72 Gi of settled free is already the
mover's lendable pool ("filled as it lends them"). Whether the raise
recovers all 80 checkpoint slots is a boot-log question, not a promise.

The Deleuze lane's radiance fleet file: five entries in one process (engine
2.3.0). Its origin is the 1.16.0 -> 2.1.0 translation, staged before the
InferenceService change, and the header inside the YAML still stamps 2.1.0 for
that reason - provenance for where the flag-to-key translation came from, not a
claim about the image. Gate every edit with manual/radiance-23-preflight.yaml
(applied out-of-band, NOT Flux-managed), which runs `radiance --check` on the
image the InferenceService pins against ITS OWN COPY of these bytes: an unknown
key exits 2 at startup, so a bad file here crashloops the lane instead of being
refused by reload. That Job's copy is checked for byte equality by
scripts/validate-llm-catalogue.py (check 10), so it cannot drift silently. The
Job also probes the weight the new entry names (exact size + published sha256)
because --check never opens a container. A format refusal at load names the
offending weight; the fallback if the gates are inconclusive is doc evidence
(GUIDE.md benchmarks this container class) plus a fast jj revert.


## `kubernetes/apps/llm/llmkube/resources/retrieval-floor.yaml`

The retrieval floor (Idle Bench S4 / plan.md Track B): embedder + reranker
on kristeva's Arc A380 - ALWAYS-ON silicon, never the preemptible node, so
RAG does not silently break when a game streams. Served by llama.cpp's
official SYCL image through the generic i915 plugin (sharedDevNum lets both
share the one card; each model is ~600MB on a 6GB card).

bge-m3 is an encoder: CLS pooling, and batch/ubatch sized to the full
context so a max-length document embeds in one physical batch.

--rerank puts llama-server in reranking mode (Jina-style /rerank + native
/v1/rerank), with rank pooling implied.


## `kubernetes/apps/llm/llmkube/resources/single-card-models.yaml`

Weights for single-card operation. Neither Model serves anything in NORMAL:
they exist so the degraded single-GPU serving variants in ../modes/ have a
modelRef to point at, and so the analysis pod has both quantizations on
local storage. A Model CR with a pvc:// source stages nothing on its own -
it is a declaration, and the copy to the hot tier happens on first serve.

The pair was the single-card A/B, decided 2026-08-24 (../modes/README.md):
A (the GGUF) cleared both bars and is the degraded SPLIT mode; B loads and
then crashes in vLLM 0.25.1's compressed-tensors W8A16-FP8 path on this
checkpoint's quantised lm_head. Both stay staged by
cache-prime-single-card.yaml so the modes keep a modelRef to point at.

Unsloth's Dynamic V3 GGUF: calibrated for intelligence retention rather
than uniform bit width, and the quant family Unsloth directs pre-Blackwell
users to for this model. ~17.6GB, so a 24GB card keeps real KV headroom.

The 4-bit mixed-precision build of the same model: MLPs of layers 0-55 at
4 bits with per-16 microscales, attention/GDN projections and the last
eight MLP blocks at 8 bits, vision tower left alone. ~22.6GB plus a 0.85GB
MTP head in a separate file. On a 24GB card this is tight enough that the
fit is an empirical question, which is the point of the A/B.

Not in VLLMConfig.quantization's enum; the engine reads the checkpoint's
own quantization_config, so the field is left off rather than guessed at.

