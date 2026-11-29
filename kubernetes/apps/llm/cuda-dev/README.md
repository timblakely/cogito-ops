# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/cuda-dev/kustomization.yaml`

The shared ks base fixes timeout at 3m, which a first reconcile cannot
meet: this app pulls a ~4GB CUDA devel image and provisions a 150Gi
hostpath volume before the Deployment can go Ready. Without the bump the
first apply reports a spurious failure and then retries only at the 30m
interval.

