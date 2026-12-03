# Talos conventions

- **Workflow:** Always render, apply, and upgrade nodes via `just talos ...`
  ([talos/mod.just](mod.just)) using `op-headless`, never plain `op`.
- **Node safety:** **Never shut down `iggy` or use Talos `powercycle` mode**;
  use `reboot` only. Upgrade `nuc-1`, `nuc-2`, and `nuc-3` one at a time while
  verifying Rook-Ceph `HEALTH_OK` and Immich CNPG health between nodes.
- **Schematic parity:** Keep `talos/schematics/<node>.yaml.j2` aligned with
  `talos/machineconfig/<node>.yaml.j2`. For nodes with external custom
  extensions (e.g., `amnesia`), pair the schematic and machineconfig with
  `# LINT.IfChange` / `# LINT.ThenChange(...)`.
- **Clean retirement:** Delete superseded custom Talos image builders, kernel
  patches, and one-off hardware test scripts once a node has moved to stock
  factory images.
