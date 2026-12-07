# Talos conventions

- **Workflow:** Always render, apply, and upgrade nodes via `just talos ...`
  ([talos/mod.just](mod.just)) using `op-headless`, never plain `op`.
- **Node safety:** **Never shut down `iggy` or use Talos `powercycle` mode**;
  use `reboot` only. Upgrade `nuc-1`, `nuc-2`, and `nuc-3` one at a time while
  verifying Rook-Ceph `HEALTH_OK` and Immich CNPG health between nodes.
- **Schematic parity:** Keep `talos/schematics/<node>.yaml.j2` aligned with
  `talos/machineconfig/<node>.yaml.j2`. Exception: `amnesia` uses an out-of-repo
  custom installer (`ghcr.io/timblakely/installer-amd64`, NVIDIA 615.78.08) and
  intentionally has no `talos/schematics/amnesia.yaml.j2`; do not replace its
  image with a stock Talos Factory schematic.
- **Clean retirement:** Delete superseded custom Talos image builders, kernel
  patches, and one-off hardware test scripts once a node has moved to stock
  factory images.
