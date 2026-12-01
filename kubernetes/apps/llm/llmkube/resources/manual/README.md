# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/llmkube/resources/manual/cache-prime-gemma-4-12b.yaml`

Stage the Gemma 4 12B lane into the NFS cold tier: main Q8_0, the unified
multimodality projector, and the MTP draft head kept on disk for the
speculative-decoding bench pass (not referenced by the serving args yet).
Rotate metadata.name on change - Job templates are immutable.


## `kubernetes/apps/llm/llmkube/resources/manual/iggy-r9700-gguf-fallback.yaml`

Manual fallback if ROCm vLLM cannot load the W8A16 checkpoint. Suspend the
llmkube-resources Flux Kustomization before applying; this intentionally
replaces the Qwen InferenceService while preserving its endpoint and alias.


## `kubernetes/apps/llm/llmkube/resources/manual/iggy-r9700-smoke.yaml`

Manual post-swap smoke test. Apply after the AMD device plugin advertises
two physical amd.com/gpu devices; this file is not in Flux kustomization.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-21-preflight.yaml`

NOT in the Flux kustomization (convention per manual/iggy-r9700-smoke.yaml):
one-shot pre-flight for the radiance 1.16.0 -> 2.1.0 bump, applied out-of-band
with kubectl AFTER the radiance-fleet-config ConfigMap has synced. A failed
one-shot Job inside the prune+wait llmkube-resources KS stalls its health
check (see the stalled cache-prime-muse Job), so it lives here instead.

Runs `radiance --check` (parse, validate, plan, serve nothing -
docs/MULTIMODEL.md §4 at tag v2.1.0) against the real container on the PVC in
a CPU-only pod: the live lane holds both amd.com/gpu cards. A format refusal
names the offending weight; a device-enumeration failure WITHOUT a refusal is
inconclusive - doc evidence (GUIDE.md benchmarks this exact container type on
v2.1.0) plus a fast jj revert is the primary fallback.

Mirrors the lane: the 2.x pinned-host cap derives from the container memory
limit (75%), so the limit must cover host-pool-mib: 16384 like the lane's
48Gi. Mount shape (whole ConfigMap at /etc/radiance) mirrors commit 2 so the
check exercises the exact mount the lane will use.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-22-preflight.yaml`

NOT in the Flux kustomization (same convention as radiance-21-preflight.yaml):
one-shot pre-flight for the radiance 2.1.0 -> 2.2.0 engine bump, applied
out-of-band with kubectl while the lane keeps serving, BEFORE the image pin is
pushed. A failed one-shot Job inside the prune+wait llmkube-resources KS would
stall its health check forever, so it lives here instead.

Runs `radiance --check` against the LIVE radiance-fleet-config ConfigMap - which
this bump does not change - so it validates exactly the file the 2.2.0 pod will
read: every key against 2.2's schema (an unknown key is fatal at startup), and
every weight path and container format against the PVC (a format refusal names
the offending weight). CPU-only on purpose: the lane holds both amd.com/gpu
cards, and --check plans without loading them, so this never contends.

Mirrors the lane's mount shape (whole ConfigMap at /etc/radiance) and its 48Gi
memory limit, because 2.x derives the pinned-host cap from the container limit
(75%) and host-pool-mib: 16384 has to fit under it the same way it does in the
lane. Inconclusive only if it fails on device enumeration without naming a
weight or a key; then the fallback is the startup FINDINGS gate plus a fast
jj revert of the pin.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-23-preflight.yaml`

NOT in the Flux kustomization (same convention as radiance-21/22-preflight.yaml):
a one-shot pre-flight for the radiance 2.2.0 -> 2.3.0 engine bump AND for the
fifth fleet entry (models.inkling-2-mini), applied out-of-band with kubectl
while the lane keeps serving, BEFORE either is pushed.

WHY IT CARRIES ITS OWN COPY OF THE FLEET BYTES. The 2.1/2.2 preflights mounted
the LIVE radiance-fleet-config, which worked because those bumps changed no
fleet byte. This change does, and applying the new fleet bytes to the live
ConfigMap in order to gate them would itself restart the lane: llmkube deletes
the pod ~1 s after a ConfigMap write (measured 2026-11-19, waitForIdle: false),
and the image still in the Deployment would be 2.2.0 - which has no
arch/inkling2, so the one entry it cannot serve would be the one warm-up loads
first. So this Job checks the bytes as they will be pushed, from a ConfigMap of
its own, and scripts/validate-llm-catalogue.py fails the repo if this copy
drifts from the ConfigMap the lane mounts. Regenerate with
plans/llm/artifacts/2026-11-26-radiance-23-inkling-deleuze/gen_preflight.py (or
`kustomize build resources/`); what matters is byte equality, asserted by both:
  sha256 8ace78e82f22398142e65bbad7f99c8b3b283cb7d078fef924f1cabccbaa57de
  25717 bytes, 5 entries:
  qwen3.8-flash-next,
  muse-glimmer,
  flux-3-klein,
  gemma4-heretic,
  inkling-2-mini

WHAT `radiance --check` PROVES at 2.3.0 (core/main.cpp, that branch unchanged
from 2.2.0): the file parses, every key is one this build accepts - unknown
keys, and keys "this build does not act on yet", both exit 2 BEFORE the fleet
runs, which is exactly the crashloop class this gate exists for - and it prints
one line per entry. WHAT IT DOES NOT PROVE: it opens no container, resolves no
path and builds no placement plan, so a missing weight, a refused container
format, and the mm-max-patches/placement pairing rule all PASS --check and fail
at load instead. Hence the weight probe below, which requires the exact size
and the published sha256 on the real claim, and hence the standing rule that
the lane's startup report gates whatever is left.

CPU-only on purpose: the lane holds both amd.com/gpu cards and --check plans
without loading them, so this never contends with the agent lane.

  kubectl apply -f manual/radiance-23-preflight.yaml
  kubectl -n llm logs job/radiance-23-preflight -f

Expect: `weight ok: inkling-2-mini-iq4r-v4.rad 15496360448 B sha256 1522e6d7...`,
then 5 `model <name> = /models/radiance/..., tp N` lines including
inkling-2-mini, exit 0. A refusal names the key or the weight; fix it in the
same task change, re-run this, then push. Delete the Job afterwards: a finished
or failed one-shot inside llmkube-resources holds that KS's health red forever
(this one is out-of-band, so only a forgotten Job can do that).

Image under test (the same string the InferenceService pins):
  docker.io/stilldeadcode/radiance:2.3.0
  sha256:1e0fe6a2c310e483e9e66e8446ba274ee767f06044f6761ababd593d7517af12

The weight probe reads 14.43 GiB; the check itself takes seconds. 2 h is
generous by an order of magnitude and bounds a stuck node read.

Gate 1: the weight this change names is on radiance-deleuze, at the exact
published size and digest. Run BEFORE the check, because "keys are fine"
plus "model never loads" is the failure this whole ordering exists to
avoid.

server.api-key-env names this variable and the loader refuses a file
whose key variable is unset, so it has to exist - and nothing here talks
to anything, so a placeholder is enough and the lane's real bearer (the
radiance-api-key Secret, from 1Password) never enters this pod.

Requests are what scheduling pays for, and --check allocates nothing.
The LIMIT mirrors the lane's 80Gi anyway: 2.x derives the fleet's
pinned-host budget as 3/4 of the tightest memory cgroup the process
sits in (docs/MULTIMODEL.md 6.5), so anyone who later runs a mode that
does allocate gets the lane's answer here, not some other box's.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-241-preflight.yaml`

NOT in the Flux kustomization (same convention as radiance-21/22/23-preflight.yaml):
a one-shot pre-flight for the radiance 2.3.0 -> 2.4.1 engine bump, applied
out-of-band with kubectl while the lane keeps serving, BEFORE the pin is pushed.

WHY IT CARRIES ITS OWN COPY OF THE FLEET BYTES. The pin itself changes no serve
key, but it re-anchors three version comments inside the fleet ConfigMap
("at engine 2.4.1", "this lane is on 2.4.1", "at 2.4.1 it stops"), and a fleet
byte change means the live-ConfigMap mount pattern of radiance-21/22 does not
apply: writing the new bytes to gate them would itself roll the lane. So this
Job checks the bytes as they will be pushed, exactly as radiance-23 does, and
scripts/validate-llm-catalogue.py fails the repo if its copy drifts from the
lane's ConfigMap (as it does for the 2.3 copy, regenerated in the same change):
  sha256 f47d637f98918cea980fa23e16df7fa67aa6548aa6e40e77dc8cfe01517f860a
  22642 bytes, 5 entries: qwen3.8-flash-next, muse-glimmer, flux-3-klein,
  gemma4-heretic, inkling-2-mini

WHAT `radiance --check` PROVES at 2.4.1: core/main.cpp is byte-identical from
v2.3.0 to v2.4.1, so the same contract holds - the file parses, every key is
one this build accepts (unknown and not-yet-acted-on keys exit 2 before the
fleet runs), and one line prints per entry. WHAT IT DOES NOT PROVE is
unchanged either: no container opens, no path resolves, so weight presence,
container format acceptance by the 2.4.1 arch plugins, and the
mm-max-patches/placement pairing rule stay gated by the lane's startup report.

  kubectl apply -f manual/radiance-241-preflight.yaml
  kubectl -n llm logs job/radiance-241-preflight -f

Expect five `model <name> = /models/radiance/..., tp N` lines, exit 0, in
seconds: this bump adds no weight, so there is no hash probe and the deadline
is 30 min instead of the 2.3 Job's 2 h. Delete the Job afterwards: a finished
or failed one-shot inside the namespace can hold health checks red.

Image under test (the same string the InferenceService pins):
  docker.io/stilldeadcode/radiance:2.4.1
  sha256:31011253951c17a48e75dffa45fe48db4ef58768ca2b9ff83e6abb2770ad831f


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-deleuze-stage-gemma-heretic.yaml`

NOT in the Flux kustomization (same convention as the other manual/ Jobs): a
one-shot weight stager applied out-of-band with kubectl. A Job that ends
Failed inside the prune+wait llmkube-resources KS stalls that KS's health
check forever, so nothing one-shot lives in resources/.

Stages keptn/gemma4-31b-heretic-ara-i8g (Gemma 4 31B-it heretic-ara at int8:
int8 trunk, int8 activations, bf16 drafter, bf16 vision tower) for the deleuze
radiance fleet entry `gemma4-heretic`.

The digest is the LFS OID Hugging Face publishes for the object, so the digest
is the contract: 35,835,154,432 bytes = 33.37 GiB,
sha256 405dd2a8f71a16af578c7e8cb1645fa49573bd2f52554b7d94d2d0f75fa9243c.

  kubectl apply -f manual/radiance-deleuze-stage-gemma-heretic.yaml
  kubectl -n llm logs job/radiance-deleuze-stage-gemma-heretic -f

WHY THIS SHAPE - all measured on 2026-11-20 from pods on deleuze:
  * One anonymous connection to huggingface.co bursts ~7-9 MB/s and then
    settles at 2.1 MB/s. HF throttles PER CONNECTION by volume, not by host:
    six long-lived Range connections settled at 12.8-13.4 MB/s aggregate,
    which is 6 x that same ~2.2 MB/s, and 4.6 h for this container.
  * Short bursts on fresh connections stay fast: 6 connections that each read
    8 MiB measured 42-50 MB/s, repeatedly, while the throttled job was running.
  * The node's disk and pipe are not the limit.
So the file is cut into SEG-sized pieces and every piece is fetched on a NEW
connection, which keeps each connection inside its fast window. Workers only
exist to hold connections open briefly; a finished piece is recorded in one
sidecar, so a restarted pod resumes at piece granularity and re-downloads
nothing it already has.

Everything is written into one preallocated .partial with os.pwrite at absolute
offsets - no seeking, no truncating, so N workers cannot corrupt each other -
and the final sha256 over the whole object is the acceptance test: a wrong or
missing byte anywhere fails the digest and the piece map is cleared.

The repo is UNGATED (checked: gated=False), so no token is needed. Delete the
completed Job when the run is over: a Finished Job left in the kustomization
inventory makes llmkube-resources report "failed early due to stalled
resources" for every later sync.

The limit is dirty-page headroom, not a scheduling claim: page
cache written through a hostpath volume is charged to this cgroup,
and 8 streams landing on NVMe dirty pages faster than the 4 Gi
default would let writeback throttling become the bottleneck.
Requests stay small because deleuze is at 85% of its memory
requests with the serving lane running.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-deleuze-stage-inkling.yaml`

NOT in the Flux kustomization (same convention as the other manual/ Jobs): a
one-shot weight stager applied out-of-band with kubectl. A Job that ends
Failed inside the prune+wait llmkube-resources KS stalls that KS's health
check forever, so nothing one-shot lives in resources/.

Stages StillDeadcode/inkling-2-mini-iq4r-v4 (Thinking Machines' Inkling 2
Mini, IQR-V4 four-bit routed experts + incoai's DFlash2 drafter + bf16 vision
tower) for the deleuze radiance fleet entry `inkling-2-mini`.

The digest is the LFS OID Hugging Face publishes for the object, so the digest
is the contract: 15,496,360,448 bytes = 14.43 GiB,
sha256 1522e6d7e0432cd8308ba0478a969d678648d0245983d05e964caecb4b03dcc9
(read 2026-11-26 from
https://huggingface.co/api/models/StillDeadcode/inkling-2-mini-iq4r-v4/tree/main?blobs=true
- size and lfs.oid agree there, and the container card states 14.43 GiB).

  kubectl apply -f manual/radiance-deleuze-stage-inkling.yaml
  kubectl -n llm logs job/radiance-deleuze-stage-inkling -f

ORDER THAT MATTERS: this must finish BEFORE the fleet ConfigMap that names
/models/radiance/inkling-2-mini-iq4r-v4.rad lands, because
InferenceService/radiance sets skipModelInit: true - the operator stages
nothing, and a fleet entry whose weight file is absent is not fatal to the
process (no entry here is preloaded, so it reads `warm-up: inkling-2-mini
stays cold: ...`) but it is a model that silently never serves. Gate the push
with manual/radiance-23-preflight.yaml, whose initContainer re-verifies this
digest on the PVC.

SPACE, stated before anyone starts a download: the claim is
PersistentVolumeClaim/radiance-deleuze, 256 Gi, openebs-hostpath-retain. The
four containers already on it, by the sizes this repo records for each, are
113.59 GiB (qwen3.8-next-flash-fp8-iq4r-moe.rad) + 35.66 (muse) + 9.35 (flux)
+ 33.37 (heretic) = 191.97 GiB, so this file takes the claim to ~206.4 GiB,
~49.6 GiB short of the claim. That is arithmetic on recorded artifact sizes,
NOT a measurement: this session cannot read the filesystem (no pods/exec for
the reader credential, and staging is a live change), so the Job itself prints
`df` and REFUSES TO START if the filesystem's own free space is under
"bytes still missing + 2 GiB". Read its first lines before believing the
number above.

WHY THIS SHAPE - all measured on 2026-11-20 from pods on deleuze:
  * One anonymous connection to huggingface.co bursts ~7-9 MB/s and then
    settles at 2.1 MB/s. HF throttles PER CONNECTION by volume, not by host:
    six long-lived Range connections settled at 12.8-13.4 MB/s aggregate,
    which is 6 x that same ~2.2 MB/s.
  * Short bursts on fresh connections stay fast: 6 connections that each read
    8 MiB measured 42-50 MB/s, repeatedly, while the throttled job was running.
  * The node's disk and pipe are not the limit.
So the file is cut into SEG-sized pieces and every piece is fetched on a NEW
connection, which keeps each connection inside its fast window. Workers only
exist to hold connections open briefly; a finished piece is recorded in one
sidecar, so a restarted pod resumes at piece granularity and re-downloads
nothing it already has.

HOW LONG: budget between ~20 min (if the per-connection measurements above
hold at 59 pieces) and ~2 h (the rate this same stager actually achieved on
the 33.37 GiB heretic container, 4.6 h there). activeDeadlineSeconds below is
the heretic job's 6 h ceiling, generous either way, and a restarted Job
resumes from its piece map.

Everything is written into one preallocated .partial with os.pwrite at absolute
offsets - no seeking, no truncating, so N workers cannot corrupt each other -
and the final sha256 over the whole object is the acceptance test: a wrong or
missing byte anywhere fails the digest and the piece map is cleared.

The repo is UNGATED (checked 2026-11-26 via the model API: gated=False,
private=False, Apache-2.0), so no token is needed - and no credential is
handled here. Delete the completed Job when the run is over: a Finished Job
left in the kustomization inventory makes llmkube-resources report "failed
early due to stalled resources" for every later sync.

Same 6 h ceiling the heretic stager used; this file's own budget above needs
at most ~2 h, so it is slack for the download and the final sha256 over
14.43 GiB, not a bound derived from it.

deleuze is a dedicated-ML node: taint
workload.cogito/dedicated=ml:NoSchedule.

The limit is dirty-page headroom, not a scheduling claim: page
cache written through a hostpath volume is charged to this cgroup,
and 8 streams landing on NVMe dirty pages faster than the 4 Gi
default would let writeback throttling become the bottleneck.
Requests stay small because deleuze is at 85% of its memory
requests with the serving lane running.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-deleuze-stage-models.yaml`

One-shot weight staging for the deleuze Radiance fleet. Applied out-of-band
with kubectl AFTER the InferenceService's weights claim is bound, and NOT
added to llmkube/resources/kustomization.yaml.

Why manual, when muse-iggy-staging-job.yaml IS registered: a registered batch
Job is health-checked by llmkube-resources, so a download that stalls or dies
on Hugging Face throttling holds that Kustomization Ready=False for its whole
activeDeadline and makes every unrelated llmkube change look stuck. A 35.66
GiB fetch is one-shot infrastructure, not desired state, so it lives beside
radiance-21-preflight.yaml instead. Re-run by deleting the completed Job and
applying this file again; the script is digest-gated and resumes, so a re-run
costs nothing once the bytes are verified.

The claim is RWO and the serving pod already mounts it read-only on this node;
mounting it read-write from a second pod on the SAME node is the pattern
muse-iggy-staging-job.yaml uses against its own lane claim.

StillDeadcode/radiance-flux-3-klein-iq8r is a GATED Hugging Face repo
("gated": "auto"): the FLUX Kommunity License must be accepted on the repo page
by the HF account itself. That happened 2026-11-19, so the gated file is listed
below. The token is NEVER in this file: it is read at apply time from
op://kubernetes/huggingface/HF_TOKEN into the Secret radiance-hf-gated
    op read ... | kubectl -n llm create secret generic radiance-hf-gated \
        --from-file=HF_TOKEN=/dev/stdin --dry-run=client -o yaml | kubectl apply -f -
and mounted via secretKeyRef (optional: true, so the ungated Muse file still
stages when the Secret is absent). A 403 from a gated resolve URL means the
gate was re-checked or the token lost its gated-repo read scope - not a bug
here. Delete the Secret when the staging run is over.

Ride out Hugging Face throttling: the fetch resumes from its .partial, so a
patient deadline beats a fast failure that restarts the download.

deleuze is a dedicated-ML node: taint workload.cogito/dedicated=ml:NoSchedule.
Without this toleration the pod sits Pending with "3 node(s) had
untolerated taint(s)", which reads like a volume-binding failure.

Page cache written through a hostpath volume is charged to this
cgroup; a small limit throttles writeback instead of letting the
fetch crowd out the serving pod's pinned host pools.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-gemma-preflight.yaml`

NOT in the Flux kustomization (see the note in radiance-deleuze-stage-models.yaml):
a CPU-only preflight that runs `radiance --check` against a CANDIDATE fleet
config, so a bad entry is caught here rather than by the serving lane.

This is the gate that matters before editing radiance-fleet-config. Unknown
keys are fatal at startup and a container whose weights carry a refused
encoding is rejected at startup too, and the ConfigMap is owned by the
Deployment's pod template - so a typo does not fail a rollout cleanly, it
crashloops the process that every model on this node lives in, including the
one the agent session runs on. --check catches both without touching the lane:
it validates every key against the schema and opens every weight path on the
PVC to check its container format, then exits without loading weights.

The candidate is NOT duplicated in this file. Build it from the repo's own
fleet ConfigMap so what gets checked is what will be pushed:

  python3 - <<'PY'
  import yaml
  p = "kubernetes/apps/llm/llmkube/resources/radiance-deleuze.yaml"
  d = [x for x in yaml.safe_load_all(open(p)) if x]
  cm = [x for x in d if x.get("kind") == "ConfigMap"
        and x["metadata"]["name"] == "radiance-fleet-config"][0]
  open("/tmp/radiance-candidate.yaml", "w").write(cm["data"]["radiance.yaml"])
  PY
  kubectl -n llm create configmap radiance-fleet-config-check \
    --from-file=radiance.yaml=/tmp/radiance-candidate.yaml \
    --dry-run=client -o yaml | kubectl apply -f -
  kubectl apply -f manual/radiance-gemma-preflight.yaml
  kubectl -n llm logs job/radiance-gemma-preflight -f

The weight must already be on the volume - --check opens the path named in the
entry, so run this AFTER the staging Job completes, or the entry is reported
missing for the wrong reason.

Delete the Job and the radiance-fleet-config-check ConfigMap afterwards; a
Finished Job in the inventory stalls llmkube-resources' health check.

backoffLimit 0 with restartPolicy Never: a failing --check exits in about a
second, and with a retry budget the Job deletes the failed pod - which is
the only copy of the message saying WHAT it refused. The first run of this
preflight did exactly that. Keep the pod, keep the log.

The same image digest the lane runs, so the schema and the format
gate being tested are the ones that will actually judge the push.

--check refuses any config whose api-key-env names an unset
variable - "RADIANCE_API_KEY is unset or empty; refusing to serve
keyless under a guarded-looking command line" - and blames the first
model entry for it. That is the harness being wrong, not the
candidate: the preflight must present the same env the Deployment
does, or every check fails before it looks at a single key. Same
secret and key as the lane; the value is only ever put in an env.

Requests are small on purpose: deleuze is at 85% of its memory
requests with the lane running, so the 2 cpu / 8 Gi this kind of Job
asked for in earlier preflights would simply not schedule. --check
reads container headers, it does not load weights.

The memory LIMIT still mirrors the serving container's 48 Gi, because
the fleet derives its pinned-host budget as min(3/4 of the host, 3/4
of the cgroup) and the check has to see the same cap the lane will
see. Limits are not what the scheduler enforces, so this is free.


## `kubernetes/apps/llm/llmkube/resources/manual/radiance-vision-preflight.yaml`

NOT in the Flux kustomization (same convention as radiance-21/22-preflight.yaml):
one-shot pre-flight for giving the agent lane its vision tower, applied
out-of-band while the lane keeps serving, BEFORE the fleet ConfigMap is pushed.

Why --check gates the push: an unknown key or an illegal pairing is FATAL at
startup, and llmkube owns this Deployment with rolloutPolicy.waitForIdle: false,
so a bad fleet file crashloops the lane this agent session runs on rather than
being refused by a reload. `radiance --check` validates every key against the
engine's schema and every weight path against the PVC, CPU-only, so it never
contends for the two amd.com/gpu cards the lane holds.

What it can't catch, recorded so the next reader doesn't trust it too much:
--check does not build the server plan, so it does not see the
placement-key/mm-max-patches pairing rule (engine_bringup.cpp) and never runs
the encoder. The lane's warm-up report and the first real image are the gates.

It checks TWO files: the live ConfigMap as a control (proves the harness and the
baseline), then that same file with the two-key flashnext delta applied in place
(`mm-max-patches: 0` -> `4096`, plus `vision-tower-placement: vram`). The delta is
the first exact `    mm-max-patches: 0` key line, which is flashnext's - Muse's is
the second, and every other mention in the file is a comment. The transformed
bytes are hashed; they must match the rendered ConfigMap of the change being
pushed, which is what makes "pre-flight validated exactly what ships" true:

  baseline 36db7af3c895c576882d89fa4883d752c31d5aafa3485f30c0a0d4e9cb0ba177 (12519 B)
  proposed 815743bf2294819b87d743f9782e2c45ab73e355a141b7e571fd6b84b640f108 (12555 B)

Memory limit mirrors the lane because 2.x derives the pinned-host cap from the
container limit (75%); host-pool-mib: 16384 has to fit under it the same way.
Lane limit as of 2026-11-25 is 80Gi, so this job asks for 80Gi too.

RADIANCE_API_KEY has to exist, and radiance-21/22-preflight.yaml do not set it -
they cannot pass on this engine as written. With `server.api-key-env` in the
fleet file, --check refuses to plan at all: "E --api-key-env: RADIANCE_API_KEY is
unset or empty; refusing to serve keyless under a guarded-looking command line",
and it then blames the model entry that follows ("models.qwen3.8-flash-next
refused by the line above"), which reads like a config fault and is not one. The
check only requires the variable to be non-empty and never serves, so this
projects a throwaway value rather than the lane's real Secret.

Non-empty only: --check plans and never serves. See the header.

Mirrors the lane's limit, which is 80Gi since 2026-11-25 (was 48Gi
when this harness was written) - see the resources block of
../radiance-deleuze.yaml for why.

