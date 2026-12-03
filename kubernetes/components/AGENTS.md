# Kustomize component conventions

- **Two-stage model:**
  - Stage 1 (`<app>/kustomization.yaml`): declares `APP-app-vars` and includes
    `components/ks/*` plus `components/kustomize/*` to generate Flux
    `Kustomization` resources.
  - Stage 2 (`<app>/app/`): reconciled by the generated Flux `Kustomization`,
    automatically injecting `components/hr` plus any manifest-layer component
    appended by Stage 1.
- **Scope Stage-1 patches cleanly:** Target
  `labelSelector: components.autoreiv/ks=app` when patching Flux
  `Kustomization`s so apps using `components/ks/app-resources` are not
  double-patched onto `<app>-<resources>`.
- **Dependency-only overlays:** Every stateful infrastructure component
  provides a `*/deps` overlay (`external-secret/deps`, `pocket-id/deps`,
  `kopiur/deps`, `cnpg/deps`, `dragonfly/deps`) so apps with bespoke manifests
  still declare proper `spec.dependsOn`.
- **Keep components minimal and pragmatic:** Prefer small, readable components
  modeled on `onedr0p/home-ops` over complex multi-stage replacement chains.
- **Validation:** Any edit under `kubernetes/components/` affects the whole
  cluster; always run `scripts/flate.sh test` and inspect
  `scripts/flate.sh diff ks` and `scripts/flate.sh diff hr`.
