# fenrir

Builds the pinned `shrinedogg/fenrir@37a1dbd9` `operator` (with `app-registration-37a1dbd9.patch`) and `moonlight-proxy` images locally via in-cluster BuildKit (`scripts/build-zot-image.sh`) and pushes them directly to LAN Zot (`registry.timblakely.com`).

## Build and publish to LAN Zot

```bash
services/fenrir/build.sh operator
services/fenrir/build.sh moonlight-proxy
```

Pin the emitted digests in `kubernetes/apps/dreamcast/fenrir/app/helmrelease.yaml`. The `dreamcast` namespace carries `registry.cogito/pull-auth: "true"`, so `registry-pull-auth` is automatically synced there for pulling `registry.timblakely.com` images.
