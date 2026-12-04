# Hy4-flash lane on Deleuze — rationale, cutover, rollback

Unregistered operational notes for `../radiance-hy4flash.yaml` (the parked lane), its
preflight Job (`radiance-hy4flash-preflight.yaml` here, also unregistered) and the two
cutover commits. Same convention as the other manual/ notes: nothing here is applied by
Flux.

## Source and assets (pinned)
- Engine: Code000-211/RadianceHy4Flash `main` @ `e3be3111`. Key spellings verified against
  that tree (core/fleet/config.cpp flag table; docs/GUIDE.md §4.11 key table).
- Model: huggingface `keptn/hy4-flash-iqr` @ `2a4bbd5d` (the old keptn/hy4-flash-iqr-v4
  repo redirects to exl3 and purged the IQR files), file `hy4-flash-iqr-v4-u3.rad`,
  138,093,449,672 B (128.61 GiB), LFS oid sha256
  `c4a80918139f2bae4d097976fd2794ca3f1f56e9ea7eb60600188c45f4f5e7aa`. The card's np.rad
  (u4, 140.11 GiB) is the 4x 32 GB card option; this 2-card lane does not use it.
  Engram tables are embedded in the .rad (native E4M3 rows), so there is nothing extra to
  download and ~60 GiB of the host pin comes from that copy under `ngram-placement: ram`.
  Staged by `llm/radiance-deleuze-stage-hy4-v1` (asset agent; additive Job, sha256-verified
  after transfer) onto PVC `radiance-deleuze` under `radiance/hy4-flash/`; COMPLETE with
  every file hash-verified.
- TP2 hot-expert profile: `radiance/hy4-flash/expert-profile.json`, 432,434 B sha256
  `6b52782ae949457edbd115db15af632953a46092798767df4b9fa3dab49c72b4`, same repo and
  revision as the .rad (`radiance-expert-stats/1`, `tp: 2`); required by the card on 2
  cards (see below). Companion `config.json` (143 B, sha256
  `4d0d3e5a0104fd07945ba721e79634ab20023139a48af4eb355ab19d4498bdb9`) staged alongside.
- Control-vector bundle: `cast_8expert_dev_v3` (cast mode, 8 routes) staged at
  `radiance/hy4-flash/cast_8expert_dev_v3/vectors/hyv4flash-control-vector.gguf`,
  17,452,384 B sha256
  `565a44be1c69affbb58a2f26214029eec6a811fab6aa45bd77e9e5c481067507`. The external vector's
  rank (32) matches the hyv4flash plugin's declared maximum. `cast_8expert_universal_v3`
  is also pinned on disk but deliberately not wired into radiance-home.

## Why these config values
- `expert-profile: /models/radiance/hy4-flash/expert-profile.json`: the model card
  (keptn/hy4-flash-iqr README) is explicit for TP2 - always pass `expert-profile.json` on
  2 cards so `expert-pin-top` pins hot experts in VRAM - and its u3 speed rows (62.2 tok/s
  one stream, ~66 % experts in VRAM) are measured with it. Staged beside the .rad by the
  asset Job at the same pinned revision (`radiance-expert-stats/1`, `tp: 2`, 42 trunk
  layers, sha256-verified after transfer). The key is a model-level YAML key per
  docs/GUIDE.md 4.11 and core/config.cpp (`--expert-profile FILE`); core/engine_bringup.cpp
  refuses a profile whose trunk-layer count does not match the loaded model, so a wrong
  file fails startup rather than silently misplacing experts. The card states no
  `expert-pin-top` fraction for this file, so that key stays at its default 0 (off): the
  profile re-ranks the planner by decode counts, and no unmovable slice is invented.
- `radiance-home` puts the bundle home BEFORE `/opt/radiance/share/radiance`: the image
  ships its own `vectors/hyv4flash-control-vector.gguf`, and with the installed home first
  that baked vector wins silently (homes search in order, first wins).
- Control vector: `control-vector: "off"` loads the bundle vector and starts base-model
  requests unsteered. `control-vector-variant: auto` exposes `hy4-flash:auto` through the
  public fleet API; bare `auto` returns 404. Both ids and behavior were verified live:
  stock and steered completions work, and the steered variant rejects
  `control_vector: false` with HTTP 400. The initial source-only audit missed the fleet
  wrapper's name translation; use the live `/v1/models` ids, not its preliminary advice.
- DFly2 speculation follows the model card's recommended serving block: 5 draft tokens,
  `draft-coupling: "on"`, `draft-window: fixed`, `draft-verify: traversal`,
  `draft-depth: adaptive`, `draft-depth-load: "on"`, `draft-depth-load-from: 1`,
  `draft-suffix: "on"` (values checked against core/config.cpp at e3be3111; quoted
  `on/off`/`fixed` spellings match the existing fleet-file pattern).
- `checkpoint-interval: 1984` under `max-num-batched-tokens: 2048`: the GUIDE 4.11 iks-A
  pairing (-16 % arrival TTFT at one decoder, -12 % at four).
- Host memory: u3 with `ngram-placement: ram` pins ~60 GiB (CARDS.md §1); the engine's
  pinned-host budget is 3/4 of the container limit. 112Gi limit -> 84Gi budget; 60 GiB
  Engram + 16384 MiB pool (+8 Gi RSS) leaves ~8 Gi margin under the budget, matching the
  measured iks lanes that run the same pin with a 16000 pool. The Moebius host's 39000 pool
  (60+38 = 98 Gi) does not fit Deleuze and would be trimmed at boot, so it is not used.
  100Gi reservation fits scheduling: node allocatable 123.09 Gi, static+daemon set ~3 Gi,
  and the suspended radiance lane releases its 80 Gi request.
- `max-num-seqs: 2` and `prefix-cache-mib: 0` are conservative first-boot values (widen
  from measurements, not guesses). `ngram-placement: ram` (plain) avoids leaving a stale
  tmpfs/dir tier that would later need deleting.
- `RADIANCE_HY4_ENGRAM_EPS=f32` env: required by the card's KL measurements; the engine at
  e3be3111 already defaults unset->f32 (arch/hyv4flash/hyv4flash_engram.h), stated to pin
  the numeric contract across engine bumps.
- `IPC_LOCK` is the only added capability (all others dropped). Initial startup warned
  that the runtime's 8 MiB memlock limit prevented locking the host pool; this capability
  permits the model's pinned host memory to be locked without raising host-wide limits.
- `ttc-default-mode: "off"`: native TTC stays off for the first boot (also the engine
  default; written as an explicit decision).
- `aliases: [hy4]` is supported (fleet model key in core/fleet/config.cpp); the entry name
  `hy4-flash` is itself the served model id.

## Preflight (CPU-only, before deployment publication)
`manual/radiance-hy4flash-preflight.yaml` runs `radiance --config /etc/radiance/radiance.yaml
--check` in the SAME digest-pinned Zot image, the SAME fleet ConfigMap, and the SAME PVC mounts, on deleuze with the ml
toleration. It requests no GPU and modest CPU/RAM: `--check` validates every key against
the build's schema. It does not open the model weights or build the server plan; weight
format, host pinning, and GPU execution require the subsequent warm-up. Apply out-of-band
(`kubectl apply -f`), wait for Completion, and retain the Job as evidence.

Validated on Deleuze before cutover: the config preflight completed successfully, and
`radiance-hy4flash-hostbench.yaml` passed all 18 performance cases (13,204 checks). The
SIMD max test that missed its 400 ns laptop bound measured 20 ns on Deleuze. The production
image passed its selected host suite; `device_test` follows the documented build exclusion,
and `hostbench_test_perf` was omitted only from the laptop gate and checked here instead.

## Cutover (steps map 1:1 to the three jj commits; cards are never co-resident)
0. Gates before ANY push: asset Job complete with verified hashes; digest read back from
   Zot and written into the manifest; preflight Job Complete; this README up to date.
1. Push commit 1 (lane parked with `suspend: true`). Inert: reconcile and confirm
   `kubectl -n llm get isvc` shows the new service Suspended and radiance untouched.
2. Push commit 2 (`radiance` -> `suspend: true`). This SUSPENDS THE ORIGINAL LANE - the
   accepted downtime starts here. Gate before step 3: radiance phase Suspended, its pods
   gone, `kubectl describe node deleuze` shows both amd.com/gpu allocatable and nothing
   consuming them.
3. Push commit 3 (new lane `suspend: false`, HTTPRoute `radiance` backendRef ->
   `radiance-hy4flash`). The route keeps its name/hostname/parentRefs, so the
   radiance-oidc SecurityPolicy and PocketID client ride along unchanged.

Warm-up proof (readiness `/health` alone does NOT prove the model loaded): after Ready,
POST a chat completion:
`curl -sS https://radiance.timblakely.com/v1/chat/completions -H "authorization: Bearer $RADIANCE_API_KEY" -H content-type:application/json -d '{"model":"hy4-flash","messages":[{"role":"user","content":"reply with the single word: ready"}],"max_tokens":8}'`
(expect a completion naming model `hy4-flash`), plus the same against the in-cluster
service, plus one request with `"model":"hy4-flash:auto"` to confirm the steered variant
answers. Then check `/admin/fleet` shows `hy4-flash` resident and record the
boot-log pin lines (Engram pinned size, pool accepted, `expert-profile` accepted). A
profile from a different model is refused at startup by the trunk-layer check. Measure
actual residency with this host-pool size rather than assuming the model card's ratio.

Verified live after the final rollout: stock and CAST-v3 chat completions, the variant's
forced-steering guard (HTTP 400 when steering is explicitly disabled), function calling
(`add` with integer arguments), streaming through `[DONE]`, and dashboard HTML. The
control-vector API reports `mode: cast`, eight experts/routes, and the staged dev bundle.
The original Deployment remains at zero replicas; its files and configuration persist.

Access: browser dashboard at `https://radiance.timblakely.com` (existing PocketID login),
in-cluster API base `http://radiance-hy4flash.llm.svc.cluster.local:8080/v1`, stock model
`hy4-flash`, steered model `hy4-flash:auto`. Existing LiteLLM FlashNext routes are left
unchanged and unavailable while their original Radiance service is suspended; a Hy4
LiteLLM entry can be added separately without renaming the old model.

## Rollback (additive; never move `main` backwards over published work)
Nothing is deleted by any step: suspend preserves the manifest and scales the Deployment
to zero, which does terminate serving pods (expected), while the PVC, ConfigMaps, Secrets
and Zot image persist (Zot allows no deletes at all).
- After step 1 only: leave the parked lane suspended; the original is already serving.
- After step 2 (before 3): push a follow-up that sets `radiance` back to
  `suspend: false`. Do NOT `jj bookmark set main` backwards; new commits only.
- After step 3: publish a follow-up setting `radiance-hy4flash` `suspend: true`, reconcile,
  and wait until its serving pod terminates. Then publish a follow-up setting `radiance`
  `suspend: false` and retargeting the HTTPRoute backendRef back to `radiance`. Verify
  radiance Ready and `/health`/completion as above. LiteLLM's `openai/qwen3.8-flash-next`
  entry was never changed, so gateway rollback needs no step.
- A hy4 entry in LiteLLM is a separate additive decision AFTER the lane proves itself;
  never repoint the existing qwen entry (wrong model class, and it is the rollback path).

## Temporary controller-unavailable handoff

At cutover, llmkube's controller was Pending because both its node selector and shared
cache were pinned to offline `iggy`. Those unrelated controller/storage settings are
left intact. Flux still applies InferenceServices, but cannot make their runtime objects
converge without the controller; InferenceService status is therefore not readiness proof.

After publishing the original service's suspension, explicitly scale Deployment `radiance`
to zero and wait for its running pod to terminate. Publish the Hy4 enablement, then run
`python3 manual/radiance-hy4flash-materialize.py > /tmp/hy4-runtime.json` from this
directory (with a working `kubectl` and `KUBECONFIG`). Review/dry-run the result, then apply
it. The helper asserts the original Deployment is at zero, reads the live Hy4 service
spec, and emits its Deployment and Service with the correct InferenceService owner.
It neither changes the controller nor deletes any persistent resources.

The helper accepts `--kubeconfig PATH --kubectl PATH` to avoid workstation Mise shims
overriding the intended kubeconfig in this additional jj workspace.

For rollback while the controller remains unavailable, publish Hy4's suspension, manually
scale its Deployment to zero and wait for its serving pod to terminate. Then publish the
original service's resumption and route restoration and explicitly scale Deployment
`radiance` to one. Keep both Deployments and all model files. Once the controller is
restored, its declared service specs remain the intended source of truth.
