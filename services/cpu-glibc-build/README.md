> Retired diagnostic recipe. Admin-only historical record; not the default
> coding enablement and never started automatically. Do not run for ordinary
> builds. Use `services/opencode/README.md` → “Ordinary coder-owned builds”.
> Files and evidence are preserved as instructed.

# CPU-only glibc build/host-test diagnostic

Manual, bounded BuildKit job for a real compile/link and host-test result on the
pinned RadianceHy4Flash source. It lives outside `kubernetes/apps/**`, so it is
not reconciled continuously; apply it only when a diagnostic run is wanted.

## Source and toolchain pins

- Source: `https://github.com/Code000-211/RadianceHy4Flash.git` at
  `e3be3111cc8e89ad06dc19a06200b8a941b728c6`, fetched shallow and checked clean.
  No source patch is applied.
- Base: `ubuntu:24.04` amd64 child manifest
  `sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486`
  from index `sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391`.
- Signed Ubuntu packages from `http://mirrors.edge.kernel.org/ubuntu` over IPv4
  (noble, noble-updates; main + universe), with signature checks via the Ubuntu
  archive keyring: `cmake=3.28.3-1build7`,
  `cmake-data=3.28.3-1build7`, `ninja-build=1.11.1-2`,
  `g++-14=14.2.0-4ubuntu2~24.04.1`, `build-essential=12.10ubuntu1`,
  `git=1:2.43.0-1ubuntu7.5`, `ca-certificates=20261130ubuntu0.24.04.1`.
  Installed versions and transitive dependencies are recorded in
  `artifacts/packages.txt`.
- Configure: `cmake -S . -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release
  -DRAD_WITH_HIP=OFF -DRAD_WITH_FFMPEG=OFF`. Build:
  `cmake --build /build --parallel 2`. Tests:
  `ctest --test-dir /build -LE 'gpu|oot' --output-on-failure
  --output-junit /artifacts/ctest-junit.xml`. No other test labels are excluded
  and failing tests are not converted to success.

Deviations from the reference gfx1201 Dockerfile are deliberate: HIP is OFF,
FFmpeg is OFF, the patched LLVM and shadow ROCm tree are absent, and the libc
is glibc rather than musl. These artifacts are a glibc CPU host result, not a
gfx1201 or musl result.

## Execution pattern

Dedicated BuildKit v0.26.2 job on `kristeva`/amd64, `privileged: true` root,
no service-account token, no registry push, no GPU device, no host socket or
mount, no coding/admin deployment change. Requests 2 CPU/4Gi/1Gi, hard limits
4 CPU/8Gi/2Gi, `activeDeadlineSeconds: 3600`, `backoffLimit: 0`, parallel 2,
and a dedicated 25Gi `ceph-block` RWO cache PVC (`cpu-glibc-build-cache`) that
is not shared with `opencode-image-build-cache`. The BuildKit daemon is moved
into the pod cgroup and capped by `buildkitd.toml` (`maxUsedSpace = 15GB`).

## Run

```sh
export KUBECONFIG=/etc/opencode/kube/config
kubectl -n cluster-infra create configmap cpu-glibc-build \
  --from-file=Dockerfile --from-file=build.sh --from-file=buildkitd.toml \
  --dry-run=client -o yaml > /tmp/opencode/cpu-glibc-cm.yaml
kubectl -n cluster-infra apply --dry-run=server \
  -f cache-pvc.yaml -f /tmp/opencode/cpu-glibc-cm.yaml -f job.yaml
kubectl -n cluster-infra apply -f cache-pvc.yaml -f /tmp/opencode/cpu-glibc-cm.yaml -f job.yaml
kubectl -n cluster-infra wait --for=condition=complete job/cpu-glibc-build --timeout=3600s
```

Job stdout is available with `kubectl -n cluster-infra logs job/cpu-glibc-build`.
Artifacts are on the PVC at `/scratch/artifacts` in the job pod: `configure.log`,
`configure.exit`, `build.log`, `build.exit`, `ctest.log`, `ctest.exit`,
`ctest-junit.xml`, `toolchain.txt`, `packages.txt`, `source.txt`, `flags.txt`,
plus `buildctl.log` and `buildkitd.log` at `/scratch`. Export them with
`kubectl cp` before the job's TTL cleanup.

Check cache attachment before reuse: the PVC is RWO and must have no other
running pod. A fresh PVC is used here so no shared OpenCode state, credential,
or build context is attached.
