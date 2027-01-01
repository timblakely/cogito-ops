# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/cluster-infra/registry/app/backup.yaml`

Own archive repository on the NAS (nuglab-storage:/volume1/nuglab/RegistryArchive)
instead of the shared VolsyncKopia repo: kopiur/ceph is for app backups, and a
bulk image archive mirrored ~6k snapshot Catalog CRs into the shared repo's
discovery. Snapshot the entire Ceph volume: tag enumeration misses
digest-only images and metadata. The subdir was created server-side
(NFS does not mkdir client-side); kopiur bootstraps the kopia repo inside it
(repository create is idempotent - it adopts if it already exists).


## `kubernetes/apps/cluster-infra/registry/app/helmrelease.yaml`

Pinned to the multi-arch index digest of v2.1.23.


## `kubernetes/apps/cluster-infra/registry/app/pvc-data.yaml`

Ceph RBD, not a node hostpath: these private images are the only copy of
things that exist nowhere else (until the snapshot backup has run), so they
get replicated storage. `ceph-block` also has a real provisioned size, and
it is the class VolSync snapshots for the NAS backup in backup.yaml.

Nothing here is a filesystem quota. The PVC size is what gets provisioned;
Zot's own maxRepoBytes is a per-repo logical limit checked when a manifest is
published, so neither one is a hard cap on bytes on disk.

## `resources/zot.json`

The `timblakely/**` policy grants read/create/update to `ci`; it retains
default read access for authenticated users. Verify the rule and cross-prefix
denials against the running registry before treating the ACL as live acceptance
evidence.

Provision `registry-template` through the assigned headless service account.
The existing `registry-build-auth` remains for trusted builders;
`registry-pull-auth` remains read-only. The registry consumes the shared
htpasswd file.

See [registry usage](../README.md).

