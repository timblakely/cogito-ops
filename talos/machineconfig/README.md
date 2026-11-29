# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `talos/machineconfig/amnesia.yaml.j2`

Custom-kernel installer (NVIDIA 615.78.08 on Talos v1.14.2), built by
https://github.com/timblakely/talos-nvidia-open-extension
(hack/rebase-amnesia.sh there). The public factory kernel rejects these
signed modules; do not revert this image to factory.talos.dev.
Includes the driver-matched DLSS bridges and modeset device fix.

Wine needs access to its own game processes; Talos defaults to admin-only.
Keep ptrace restricted to descendants or explicitly permitted tracers.


## `talos/machineconfig/base.yaml.j2`

NVIDIA's DRA DeviceClass maps nvidia.com/gpu for legacy consumers
while the LLM lanes use explicit UUID-selecting ResourceClaims.


## `talos/machineconfig/kristeva.yaml.j2`

Kopia memory-maps one repository index per pack; the default 65,530
mappings is insufficient for the shared VolSync repository.

