# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `talos/schematics/iggy.yaml.j2`

Stock proprietary NVIDIA image for two independent RTX 3090 workloads.
The historical patched P2P image is documented in plans/archive/2026-09-iggy-gpu-p2p.md.


## `talos/schematics/nuc-1.yaml.j2`

Covers NVMe APST (device power states PS0-PS4) only. The PCIe *link* L1.1/L1.2
substates are a separate mechanism this does NOT touch, and they dropped nuc-3's
drive off the bus entirely on 2026-09-01; those are disabled at runtime by the
nvme-l1ss DaemonSet (kubernetes/apps/cluster-infra/nvme-l1ss).


## `talos/schematics/nuc-2.yaml.j2`

Covers NVMe APST (device power states PS0-PS4) only. The PCIe *link* L1.1/L1.2
substates are a separate mechanism this does NOT touch, and they dropped nuc-3's
drive off the bus entirely on 2026-09-01; those are disabled at runtime by the
nvme-l1ss DaemonSet (kubernetes/apps/cluster-infra/nvme-l1ss).


## `talos/schematics/nuc-3.yaml.j2`

Covers NVMe APST (device power states PS0-PS4) only. The PCIe *link* L1.1/L1.2
substates are a separate mechanism this does NOT touch, and they dropped nuc-3's
drive off the bus entirely on 2026-09-01; those are disabled at runtime by the
nvme-l1ss DaemonSet (kubernetes/apps/cluster-infra/nvme-l1ss).

