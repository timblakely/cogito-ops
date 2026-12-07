# Custom services and image build conventions

- **Upstream-first gate:** Do not add a new directory under `services/` if a
  maintained upstream image or Helm chart solves the problem. Never place
  Dockerfiles, patches, or container source under top-level `docker/`,
  `patches/`, or inside `kubernetes/apps/`.
- **Build strategy (40 Mbit WAN constraint):** Do not reach for BuildKit by
  default. Prefer upstream images, GitHub Actions runners (no workstation WAN
  upload), or native builds in the coding sandbox. Use in-cluster BuildKit →
  LAN Zot (`registry.${DOMAIN_NAME}/timblakely/<image>`) only under specific
  circumstances where a large custom image genuinely requires local building.
  Never push custom images from a workstation over WAN and never deploy `:latest`.
- **Pin by tag + digest:** Deploy built images using
  `registry.${DOMAIN_NAME}/timblakely/<image>:<tag>@sha256:<digest>` verified
  against Zot before updating manifests.
- **CI scope:** Keep GitHub Actions workflows for `services/` focused on fast
  source/unit tests (`unittest`, `node --test`, `sh -n`, `kubectl kustomize`),
  not heavy image builds pushed to GHCR.
- **Clean retirement:** Remove unused service directories, build jobs, cache
  PVCs, and workflows in the same change that retires the consuming workload.
