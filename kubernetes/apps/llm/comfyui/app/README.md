# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/comfyui/app/deployment.yaml`

ComfyUI on amnesia's RTX 5070 Ti - an experiment, not a service.

TENANCY. One heavy tenant at a time on this card. The Deployment claims both
advertised time-sliced units (`nvidia.com/gpu: 2`), which is how the gemma
lane already behaves there: the units are not capacity, they are a lock, and
taking only one would let a second tenant allocate VRAM behind our back on a
card with no SR-IOV and no MPS. Preemption does the rest:

  nothing running        gemma-4-12b holds the card (llmkube-low, 1000)
  scale this to 1        scheduler cannot fit 2 GPU units -> gemma is evicted
  gaming session starts  gaming-interactive (20000) evicts this pod
  scale this to 0        gemma's pending pod schedules again by itself

Preemption here is eviction, not pause. A half-finished render is gone; there
is no resume. Budget a clip at ~66 s warm (480p, 124 frames, 8 steps) and
expect to lose one if someone sits down to play.

REPLICA COUNT IS GIT-OWNED. Flux re-applies `replicas: 0` on every reconcile
(30m, and immediately on push), so a `kubectl scale` that survives a minute
does not survive the sync. Two honest ways to run it, both in README.md:
suspend the two comfyui Kustomizations for the session, or commit replicas 1.

The image is built by .github/workflows/comfyui-h3-image.yaml from
services/comfyui-h3/Dockerfile: ComfyUI v0.34.2 + nunchaku NVFP4 kernel +
the pottokao H3RotNVFP4Loader + ComfyUI-GGUF, all pinned by revision. Nothing
is pip-installed at container start on purpose - a pod that needs the network
to become usable is a pod that fails while nobody is watching.

The PVC is RWO and holds the sqlite database; two pods mounting it is a
corrupt-database story, not a rolling update.

A render is disposable; do not make a node drain wait for one.

Digest-pinned, not the moving `comfyui-v0.34.2` tag the image
workflow also pushes: a rebuild must not silently change the VRAM
profile of a card that has no capacity to spare.
  ghcr.io/timblakely/comfyui-h3:comfyui-v0.34.2
  ghcr.io/timblakely/comfyui-h3:5d4c77569e2d88224534b721ffb4045eca3f4c39
both resolve to this OCI index (856-byte manifest, anonymous pull
verified, so no imagePullSecrets - same as cuda-dev). Published by
the ComfyUI H3 Image workflow, run 41384580988, from the Dockerfile
now on main. Bump by re-running that workflow and replacing this
line; never repoint it at the tag.
renovate: datasource=docker depName=ghcr.io/timblakely/comfyui-h3

No `command:` on purpose: the image ENTRYPOINT is `python main.py`
(podman inspect on the built image), so these args are appended to
it. A command: [/entrypoint.sh] override would fail at start.

Community-measured on Blackwell: the ck backend roughly halved
H3 step time on a 5070 Ti-class card, while SageAttention made
low-VRAM cards 2.5-3x SLOWER because its own workspace pushed
more of the model into RAM. Do not "optimise" this flag away.

Everything mutable lives on the PVC; the image's install
directory stays as built.

Deliberately absent, each for a measured reason:
  --disable-smart-memory  would force the 11.8 GiB GGUF encoder
    and the 11.7 GiB DiT to be resident at once. Default smart
    memory swaps them, and that swap is what makes 16 GiB work.
  --cpu / --gpu-only      same story from the other direction.
  --lowvram               escape hatch if the peak comes in above
    the authored 13.6 GiB; it costs speed, so it is a decision,
    not a default.
  --fast                  trades output quality for speed, and
    the point of this experiment is to judge output quality.

compute,utility only - this container never needs graphics or
video, and NVIDIA_VISIBLE_DEVICES is left unset so the device
plugin decides which units the pod sees.

A long VRAM-bound generation stalls the event loop in bursts; a
liveness miss here would kill a 60-second render that was about
to finish. Failing ten times in five minutes is a real hang.

The hostpath volume and everything the staging Job wrote into it
is root-owned; running as another user would need a chown Job and
buys nothing on a single-purpose node volume.

Measured ~31 GB of system RAM to load the GGUF encoder and the
NVFP4 DiT on the reference 5070 Ti build, and amnesia's whole
node has 60.4 GiB. 24 Gi requested keeps this pod schedulable
next to gemma's 24 Gi request - the GPU lock, not RAM, is what
evicts gemma. No CPU limit (repo convention); the memory
ceiling is the real guard: going over it is an OOM kill of a
render, not a node memory-pressure eviction of a gaming pod.

torch shares tensors to worker processes through here; the
default 64 MiB is a failure waiting for a big batch.


## `kubernetes/apps/llm/comfyui/app/priority-class.yaml`

The rung between the gaming card's owner and the LLM lane.

  gaming-interactive   20000   Direwolf/Fenrir session pod (kubernetes/apps/
                               dreamcast/session-config/app/gaming-priority.yaml)
  comfyui-interactive   5000   this class
  llmkube-normal       10000   serving lanes elsewhere in the cluster
  llmkube-low           1000   gemma-4-12b on this node

Preemption lower priority: while a gaming session exists, ComfyUI is evicted
off the RTX 5070 Ti - which is the whole point of running image/video work on
this box. It preempts llmkube-low, so scaling ComfyUI up is what reclaims the
card from gemma; nothing has to be suspended for that to happen, and scaling
ComfyUI back to zero lets the gemma lane refill on its own.

5000 is deliberate: below llmkube-normal (10000) so a ComfyUI pod can never
evict a real serving lane anywhere else in the cluster, and far below the
gaming rung. Do not raise it to "make ComfyUI start faster" - on this node
that would put it above the LLM lane by accident and above gaming by ambition.


## `kubernetes/apps/llm/comfyui/app/pvc.yaml`

Model weights, outputs, workflow JSONs and the ComfyUI user database.

openebs-hostpath-retain (amnesia's NVMe) rather than Ceph, deliberately: the
H3 DiT and the Qwen3-VL encoder are read into VRAM/RAM in one long sequential
pass per generation, and a network filesystem under a streaming quant turns
into the bottleneck the moment the card is not the limit. The volume is
hostname-pinned with the Deployment anyway, so replication buys nothing.
Accepted tradeoff: this volume does not survive loss of that disk, and every
byte on it is re-staged by ../resources/weights-job.yaml except the renders
in output/ and the workflows in user/.

Retain, not Delete: the class is the one that survives a pruned PVC. 60 GiB
covers the pinned H3 set (~32 GiB), both image lines (~16 GiB) and headroom
for Civitai LoRAs; openebs-hostpath-retain allows expansion, so this number
is not one-way the way cuda-dev's is.


## `kubernetes/apps/llm/comfyui/app/service.yaml`

ClusterIP only, on purpose.

ComfyUI ships no authentication, and the queue endpoint accepts arbitrary
workflow JSON - which on this box means "run python with whatever the
request says, on the gaming GPU, as root on a hostpath volume". The cluster
has an OIDC-capable gateway and putting the UI behind it is the right next
step, but it is a next step: for the experiment, reach it with

  kubectl -n llm port-forward svc/comfyui 8188:8188

and do not add an Ingress or a LoadBalancer in front of this until the auth
policy exists.

