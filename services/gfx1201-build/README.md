> Retired diagnostic recipe. Admin-only historical record; not the default
> coding enablement and never started automatically. The manual Job was
> cancelled by user instruction; do not rerun it for ordinary builds. Use
> `services/opencode/README.md` → “Ordinary coder-owned builds”. Files, logs
> and the cache PVC are preserved as instructed.

# Bounded gfx1201 reference build/host-test (build only)

Manual, bounded BuildKit job for a real HIP/device build and host test of the
pinned RadianceHy4Flash source. It lives outside `kubernetes/apps/**`, so no
Flux reconciliation touches it. There is no registry push, no target
deployment, no model, no GPU device, no SSH, no host socket/mount and no source
edit. The job's own status files may report a build or test failure; that is a
measured result and is exported, not converted to success.

## Reference fidelity

- Source: `https://github.com/Code000-211/RadianceHy4Flash.git` at
  `e3be3111cc8e89ad06dc19a06200b8a941b728c6`, shallow, checked clean.
- The vendored `Dockerfile.upstream` is byte-identical to the source Dockerfile
  (SHA256 `6f9ef3b285145ae27df98c7d2b1b8ce4c4479e297b5e49d735f246ab820c4d57`),
  and `build.sh` re-verifies that against the freshly fetched source before
  starting BuildKit.
- The LLVM/VOPD patch and `llvm-check.sh` are copied from the pinned source, not
  rewritten. The patch is SHA256-gated (`e31a8689...`) before `git apply`, and
  the clang-reported ROCm/llvm-project revision is recorded.
- `RAD_HIP_VOPD_REPEATABLE=ON` is used only after the patched libLLVM was built
  from that exact patch and installed into the shadow ROCm tree. The byte
  equivalence gate is the reference `docker/llvm-check.sh /build`, run verbatim
  before ctest; its output and exit are exported.
- Base images: `rocm/dev-ubuntu-24.04:10.1.0-full@sha256:5ed1362...` (verified
  amd64 manifest, 6 layers, 8,845,162,918 compressed bytes) and
  `ubuntu@sha256:b7521181...` (verified 24.04 amd64 child).
- apt uses `http://mirrors.edge.kernel.org/ubuntu` over IPv4 with the Ubuntu
  archive keyring; HTTPS to that mirror and to archive.ubuntu.com timed out in
  the builder. This changes only package transport, not versions selected by
  the reference Dockerfile.

## Commands

- Configure: `cmake -S . -B /build -G Ninja -DCMAKE_INSTALL_PREFIX=/opt/radiance
  -DRAD_WITH_HIP=ON -DRAD_WITH_FFMPEG=ON -DRAD_GPU_TARGETS=gfx1201
  -DCMAKE_HIP_COMPILER=/opt/rocm-repeatable/lib/llvm/bin/clang++
  -DCMAKE_HIP_COMPILER_ROCM_ROOT=/opt/rocm
  -DCMAKE_HIP_FLAGS=--rocm-path=/opt/rocm -DRAD_HIP_VOPD_REPEATABLE=ON`.
  `gfx1201` is explicit; no GPU discovery is relied on.
- Build: `cmake --build /build -j2`. The LLVM and FFmpeg stages also use `-j2`.
- Gate: `bash /src/docker/llvm-check.sh /build` (unmodified reference script).
- Tests: `ctest --test-dir /build -LE 'gpu|oot|parity' -j2
  --output-on-failure --output-junit /artifacts/ctest-junit.xml`. This is the
  upstream test stage's exact exclusion regex. No `TEST_EXCLUDE` and no
  `TEST_CPU_BUDGET_SCALE` are supplied. The CPU-glibc diagnostic used
  `-LE 'gpu|oot'` and CTest's raw wording; this reference run deliberately uses
  the upstream `parity` exclusion, recorded in `test-exclusions.txt`. No
  failing test is relabelled.

## Bounds and gates

Dedicated BuildKit v0.26.2 job on `kristeva`/amd64, privileged root as in the
approved pattern, `automountServiceAccountToken: false`, no registry push.
Requests 8 CPU/16Gi/1Gi ephemeral, hard limits 8 CPU/32Gi/2Gi ephemeral;
`activeDeadlineSeconds: 28800`, `backoffLimit: 0`, `parallel` 2, dedicated
100Gi `ceph-block` RWO PVC `gfx1201-build-cache`. Large context, BuildKit root
and outputs all live on that PVC; `buildkitd.toml` caps daemon use at 90GB.
`build.sh` refuses to run unless the pod cgroup reports exactly 8 CPU and 32Gi.

Capacity checked before apply: Rook cluster `HEALTH_OK`, 1.2TiB available of
1.6TiB raw; node allocatable 39.95 CPU/123.12Gi, scheduled requests 18.78
CPU/42.13Gi, so with the job 26.78 CPU/58.13Gi fit without surge.

## Reusable invocation

```sh
export KUBECONFIG=/etc/opencode/kube/config
cd /workspace/worktrees/radiance-tooling/services/gfx1201-build
kubectl -n cluster-infra create configmap gfx1201-build \
  --from-file=Dockerfile --from-file=Dockerfile.upstream --from-file=build.sh \
  --from-file=buildkitd.toml --from-file=apt-sources.sh \
  --from-file=step-ffmpeg.sh --from-file=step-llvm.sh --from-file=step-build.sh \
  --from-file=step-test.sh --from-file=finalize.sh \
  --dry-run=client -o yaml > /tmp/opencode/gfx1201-cm.yaml
kubectl -n cluster-infra apply --dry-run=server \
  -f pvc.yaml -f /tmp/opencode/gfx1201-cm.yaml -f job.yaml
kubectl -n cluster-infra apply -f pvc.yaml -f /tmp/opencode/gfx1201-cm.yaml -f job.yaml
```

Wait for completion through the background job notification, not a poll loop.
Job stdout is `kubectl -n cluster-infra logs job/gfx1201-build`. Artifacts are
under `/scratch/artifacts` on the PVC; export them with a short-lived fetch pod
on the same node via `kubectl cp`, then delete the fetch pod and PVC.

## Exported evidence

`artifacts/`: `source-provenance.txt`, `command-manifest.json`, `source.txt`,
`source-files.sha256`, `configure-proof.txt`, `CMakeCache.txt`,
`artifact-inventory.txt`, `toolchain.txt`, `rocm-version.txt`, `llvm-check.log`,
`llvm-check.exit`, `ctest.log`, `ctest.exit`, `ctest-junit.xml`,
`test-exclusions.txt`, `summary.txt`, `infrastructure.exit`, `overall.exit`,
`checksums.txt` plus each stage's `.log`/`.exit`. The `export` stage also
copies the complete `/build` tree (engine and gfx1201 HIP objects/libraries)
and `/stage` install tree. `buildctl.log` and `buildkitd.log` are at `/scratch`.

`infrastructure.exit` is nonzero only for stage failures; `ctest.exit` is kept
separately as the measured host-test result. `overall.exit` combines them.

## Test/export gate clarifications

- CTest is invoked with `RAD_TEST_CPU_BUDGET_SCALE` genuinely absent when no
  override is supplied; a supplied nonempty `TEST_CPU_BUDGET_SCALE` is exported
  explicitly. There is no implicit or default budget scaling.
- The finalizer requires integer-valued zero exits from every ffmpeg, LLVM,
  compiler, patch, shadow-tree, build, install and llvm-check stage, and an
  integer `ctest.exit`. CTest's nonzero exit is a measured host-test FAILURE and
  never counts as overall success. Missing JUnit, logs or proof files fail the
  export gate closed while raw partial artifacts are still exported.
- `gfx1201-proof.txt` records the pinned ROCm `llvm-objdump --offloading` and
  `llvm-readelf --notes` output for every ELF code object in the inventory. A
  filename or a bare target string is not accepted: architecture verification
  is `proven` only when that tooling reports gfx1201 in an actual code object,
  otherwise it is `unproven` and the export gate fails closed.
- `Job Complete`, `BUILDCTL_EXIT=0` and a successful local export only mean the
  harness ran. `export-gate.exit`, `infrastructure.exit`, `ctest.exit` and
  `architecture_verification` are the authoritative results, summarized in
  `summary.txt` with any reasons in `gate-failures.txt`.

## Cache-preserving test-stage correction

The corrected test and finalizer scripts live in `test-scripts/` and are copied
only into the `test` stage. The heavy ffmpeg, LLVM and build stages keep their
original `scripts/` context digest, so their compiled cache is reused on a
rerun. A cache-preserving rerun uses a separate `gfx1201-rerun` ConfigMap and
`rerun/rerun.sh` as the Job command: the original `/scripts` ConfigMap stays
byte-identical, so `COPY scripts/ /scripts/` and `COPY src/ /src` keep their
digests, while the corrected Dockerfile and test scripts are staged at the
context root and `test-scripts/` only. Confirm cache reuse from `# ... CACHED`
lines in `buildctl.log`. The original attempt's logs are kept alongside the
rerun's, and Job/export success is never reported as build or test success.
