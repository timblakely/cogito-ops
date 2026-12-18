# Kubernetes manifest conventions

- **Validation:** Always run `scripts/flate.sh test` before pushing. Never use
  `flux-local`.
- **App wiring:** Place apps under `kubernetes/apps/<namespace>/<app>/` with
  `<app>/kustomization.yaml` (`APP-app-vars` + `components/ks/{app,app/subdomain,app-resources}`)
  and `<app>/app/helmrelease.yaml`. Omit `app/kustomization.yaml` unless needed
  for `configMapGenerator` or local patches. Do not add namespace-level
  `kustomization.yaml` files.
- **`app-template` first:** Prefer `bjw-s` `app-template` referencing the shared
  `OCIRepository/app-template` (`flux-system`) over raw `Deployment`, `Service`,
  `HTTPRoute`, or `PVC` manifests. For non-`app-template` charts, use local
  `app/repo.yaml` (`OCIRepository` + `chartRef`; use `HelmRepository` only when
  upstream publishes no OCI chart).
- **Do not duplicate `components/hr` defaults:** Omit redundant `maxHistory`,
  `crds: CreateReplace`, and default install/upgrade remediation blocks in
  `HelmRelease` manifests.
- **Secrets and dependencies:** Use `components/kustomize/external-secret` for
  standard 1Password items (`${APP}`). When writing a bespoke
  `app/externalsecret.yaml`, add `components/kustomize/external-secret/deps`
  instead of omitting ESO dependencies. Never duplicate the same 1Password item
  across two ExternalSecrets.
- **Substitutions:** Use `${APP_URL}`, `${DOMAIN_NAME}`, `${TZ}`, and
  `cluster-settings` variables (`${UNIFI_ROUTER_IP}`, etc.). Never hardcode the
  personal domain or LAN IPs in manifests.
- **Routing and auth:** Use `app-template` `route:` targeting `envoy-internal`
  or `envoy-external` (`namespace: envoy-system`, `sectionName: https`). Use
  `components/kustomize/pocket-id` (or `/deps`) for OIDC.
- **Security and resources:** Default to `runAsNonRoot: true`, `hostUsers: false`,
  `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, and memory
  limits without CPU limits. Never add namespace-wide
  `kopiur.home-operations.com/privileged-movers: "true"` for a single app.
- **Databases and backups:** Transition CNPG apps from `cnpg/init` to
  `cnpg/restore` once initialized. Never recreate live PVCs whose
  `spec.dataSourceRef` is immutable; check Immich and `storage/garage` backups
  before any destructive storage/DB change.
- **Renovate pinning:** Pin container images as `<tag>@sha256:<digest>` (never
  `:latest`; avoid digest-only refs when upstream publishes tags).
- **No code or tests in `apps/`:** Do not commit Python microservices, pytest
  suites, startup `apt-get`/`npm install` loops, base64 tarballs, or
  per-subdirectory `README.md` files under `kubernetes/apps/`. Put custom code
  in `services/` and follow [kubernetes/NODE-TENANCY.md](NODE-TENANCY.md) for
  scheduling.
- **Monitoring and alerts:** Alertmanager is disabled; do not add new
  `PrometheusRule` manifests unless an active alerting receiver is configured.
- **UniFi / VLAN / networking:** Mirror `onedr0p/home-ops` 1:1.
- **Wolf / dreamcast:** Follow [apps/dreamcast/AGENTS.md](apps/dreamcast/AGENTS.md)
  — `nvcodec` must precede `vulkan` in Wolf's `config.toml`, and a fresh App PVC
  needs the config pre-generated before the reorder.
