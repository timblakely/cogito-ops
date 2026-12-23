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
  image with a stock Talos Factory schematic. `iggy` also intentionally uses a
  LAN Zot custom P2P installer
  (`registry.timblakely.com/timblakely/iggy-p2p-installer`, NVIDIA 595.91.07)
  and must not be replaced with a stock Talos Factory installer; its schematic
  is retained only as a factory rollback reference, not as the P2P image definition.
- **Clean retirement:** Delete superseded custom Talos image builders, kernel
  patches, and one-off hardware test scripts once a node has moved to stock
  factory images.
