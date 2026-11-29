# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/cuda-dev/app/deployment.yaml`

On-node CUDA development pod for GPU kernel work on iggy.

This Git-managed pod is dormant by default and runs with NO GPU when enabled.
Both 3090s belong exclusively to the
Qwen and Muse serving lanes, and the pod's CPU-only
workloads (checkpoint analysis against the weights on the model archive)
have no reason to wait for a GPU window. Former GPU-bearing variants under
../../llmkube/modes/ are retired experiment records and must not be applied.
Keep replicas at zero outside an explicit development session: its 8Gi memory
request otherwise squeezes the serving lanes on iggy.

Two consequences of "no GPU" are load-bearing and easy to get wrong:
  - runtimeClassName is deliberately ABSENT here. The nvidia runtime honours
    the image's NVIDIA_VISIBLE_DEVICES, and the upstream CUDA images ship
    `all`, so a pod that requests zero GPUs but selects the nvidia runtime
    gets every card on the node - it would be able to allocate VRAM out from
    under the serving pods. NVIDIA_VISIBLE_DEVICES=void below is the second
    belt on the same trousers.
  - the container therefore has no libcuda/nvidia-smi; that is expected.
    Any future GPU experiment must first change ownership through Git.

The image tracks the CUDA toolkit the vLLM this project TARGETS is built
against - not necessarily the one currently deployed. Deployed serving is
v0.28.0 (the -cu130 tag; see llmkube/resources/inferenceservices.yaml); the
project targets v0.27.1 (torch 2.13.0), chosen because 0.25.1 could not load
this checkpoint's quantised lm_head on SM8.6. All are CUDA 13.0 / Python
3.12, but the torch ABI in the workspace venv is pinned to the TARGET, not
the deployed version. Re-check this comment whenever either version moves -
a silent divergence here produces a plugin that imports and then segfaults.

Below every serving priority (llmkube-normal is 10000) and with
PreemptionPolicy Never, so this pod can never evict a model to get
scheduled - it waits instead.

See the header: keeps the GPUs invisible even if the nvidia
runtime is ever selected here by accident.

SYS_ADMIN, not privileged. It is what the two device-touching
operations actually need - nvidia-smi clock/power writes and
Nsight Compute's performance counters (the driver's
RestrictProfilingToAdminUsers check passes for CAP_SYS_ADMIN) -
and unlike `privileged: true` it does not hand the container the
whole node. The nvidia-power-limit DaemonSet already establishes
the same capability is sufficient for nvidia-smi writes here.

No CPU limit (repo convention): CPU limits throttle rather than
protect. The memory ceiling is sized for whole-tensor analysis
of a 23GB checkpoint with room to spare; iggy has 128GB.

The NFS weight archive, read-only. Every checkpoint this pod reads
is already staged here by the cache-prime Jobs.

The NVMe hot tier, read-only. RWO, but ReadWriteOnce is node-scoped:
this pod is pinned to iggy, which is where the serving pod that also
mounts it runs, so both mounts are legal.


## `kubernetes/apps/llm/cuda-dev/app/pvc.yaml`

Workspace for the on-node CUDA development pod: source trees, a python venv
with the CUDA-13 torch wheels, Nsight Compute, build output and result JSON.

openebs-hostpath (iggy's NVMe, the same disk as the LLMKube hot tier) rather
than Ceph, deliberately: compiles are latency-sensitive and the pod is pinned
to iggy anyway, so replicated storage buys nothing here. The tradeoff is
accepted explicitly - this volume does not survive loss of that disk, and
nothing whose loss would matter is kept only here. The class is
WaitForFirstConsumer, so the volume binds on iggy when the Deployment lands.

openebs-hostpath does not allow volume expansion; 150Gi is a one-way choice
(932G device, ~509G free at creation).

