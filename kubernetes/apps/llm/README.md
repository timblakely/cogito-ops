# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/ns.yaml`

camofox's mover runs as root (its container has no securityContext and
writes /data as uid 0), so its SnapshotPolicy requires a privileged
kopiur mover. Grants any workload in this namespace the ability to
reuse the kopiur-mover ServiceAccount at that privilege; acceptable
here since llm already runs GPU-privileged workloads.

