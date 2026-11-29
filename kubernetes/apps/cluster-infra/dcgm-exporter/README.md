# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/cluster-infra/dcgm-exporter/kustomization.yaml`

Load-bearing. The dashboard JSON is full of ${datasource}/${__range}
Grafana tokens that this app's Flux Kustomization would otherwise try
to envsubst away in strict mode.

