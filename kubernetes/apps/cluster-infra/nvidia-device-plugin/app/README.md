# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/cluster-infra/nvidia-device-plugin/app/fan-control.yaml`

Fan controller for iggy (2x RTX 3090 + NCT6797 board fans).
Card fans: NVML MANUAL policy, driven by a curve of the hottest GPU temp.
Board fans pwm3-7: pinned to FULL SPEED (pwm=255, pwm_enable=0) every poll and on
clean stop, for two measured reasons. (1) The old GPU-keyed curve could never pass
~87% (CEIL needs an 85C GPU and the cards stay under ~77C) and never read CPU
temperature: iggy tripped its internal thermal limit on 2026-11-17 with the CPU at
93-95C while these headers sat at 83%. (2) Writing pwm_enable=5 ("auto", which is
what the old clean-stop path wrote) parks pwm7 at duty 0 and stops the chassis
exhaust outright -- measured 2026-11-18, fan7 5133 RPM -> 0 RPM. AUTO is therefore
never written by this script. pwm1 (AIO pump, already 255) and pwm2 are left exactly
as firmware leaves them. Script lives in fanctl.py (content-hashed ConfigMap via
configMapGenerator, so script edits roll the pod). Exposes :9410/metrics (applied
duty, card fan %, board pwm duty and enable, case temps, CPU temp) for the
gpu-thermal dashboard; DCGM covers temp/power/clock but has no fan-speed field on
GeForce.
On clean stop: restores GPU AUTO policy and leaves the board headers at full speed.


## `kubernetes/apps/cluster-infra/nvidia-device-plugin/app/fanctl.py`

   measured 2026-11-18, fan7 5133 RPM -> 0 RPM. AUTO is never safe here.

   the cards never pass ~77C) and never read CPU temperature, so iggy cooked

these headers at full speed, so this only ever matches that intent, never undercuts

Deliberately not AUTO: full speed is the state we leave behind for firmware.

unused ones (PCH, DIMM); real board temps never run below 10C.

Independent of GPU telemetry: board headers stay pinned at full speed


## `kubernetes/apps/cluster-infra/nvidia-device-plugin/app/helmrelease.yaml`

Never roll GPU agents out from under an active Fenrir session.
Replace these pods explicitly in a gaming-idle maintenance window.

This chart bundles node-feature-discovery as a subchart and turns it on by
default alongside gfd, but cluster-infra already runs a standalone NFD
HelmRelease. Leaving both enabled installed two complete NFD stacks (two
masters, two gcs, ten workers across five nodes) with two consequences:

  1. The NFD chart names the *master* ServiceAccount after the chart
     rather than the release, so both releases rendered an identical
     ServiceAccount/cluster-infra/node-feature-discovery. Each release's
     drift detection saw the other's meta.helm.sh/release-name annotation
     and app.kubernetes.io/instance label and stamped them back, so both
     HelmReleases reported DriftDetected on every reconcile, forever.

  2. More seriously, both worker DaemonSets wrote the same per-node
     NodeFeature object, overwriting each other every few seconds with
     different label sources.

gfd publishes GPU labels through NodeFeature objects that the standalone
NFD master consumes, so it does not need this subchart.

