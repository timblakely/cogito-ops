# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/cluster-infra/dcgm-exporter/app/grafanadashboard.yaml`

GPU thermal & fan dashboard for iggy.
Series come from two exporters:
  DCGM_FI_*   - dcgm-exporter (GPU temp, power, SM clock, util; no fan field on GeForce)
  fanctl_*    - the fan-control daemonset (:9410; card fan %, applied curve
                duty, board pwm %, case temp sensors)
Dashboard JSON lives in dashboard/gpu-thermal.json (generator below); the
substitute-disabled annotation keeps Flux's envsubst away from the
${datasource}/${__range} Grafana tokens.

