# Image build

The inbox image builds with the LAN BuildKit job pattern exactly as
documented in `services/opencode/build/` (manual apply only; buildkitd job
on kristeva pushing to Zot; deploy-by-digest). Own name
(`inbox-image-build`), own 10Gi cache PVC, same `registry-build-auth` push
credential, no service-account token, same Talos cgroup containment. The
build context is only the stdlib `inbox/` package plus the Dockerfile; the
catalog is mounted at runtime, never baked in. Nothing is automated: apply
by hand.

```sh
kubectl kustomize services/inbox >"$TMPDIR/inbox-build.yaml"
kubectl apply --dry-run=server -f "$TMPDIR/inbox-build.yaml"
kubectl apply -f "$TMPDIR/inbox-build.yaml"
kubectl -n cluster-infra logs job/inbox-image-build
```

The job prints `PUBLISHED_IMAGE` (tag is the recipe-content hash) and the
BuildKit `containerimage.digest`. Rebuild: confirm the previous Job
finished, delete only `job/inbox-image-build`, reapply; keep the cache PVC.
Before touching the deployment YAMLs, pin both containers' image to
`registry.timblakely.com/timblakely/inbox:<tag>@sha256:<digest>` read back
from Zot with the pull credential (the same read-back `services/opencode/
build/verify.py` performs for its own repository).

Local checks that need no cluster or registry:

```
python3 -m unittest discover -s services/inbox/tests -p 'test_*.py'
```
