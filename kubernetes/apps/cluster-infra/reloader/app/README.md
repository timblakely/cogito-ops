# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/cluster-infra/reloader/app/helmrelease.yaml`

Jobs are immutable, one-shot execution records. Reloading them on a
Secret rotation deletes and recreates completed Jobs, which can replay
terminal agentic-task runs with stale executor images and inputs.

