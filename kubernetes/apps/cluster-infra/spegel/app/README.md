# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/cluster-infra/spegel/app/helmrelease.yaml`

Mutable development tags must be resolved against their upstream registry
instead of returning the first digest Spegel observed in the cluster.

