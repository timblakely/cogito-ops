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

## `resources/zot.json` and coding credentials

The specific `timblakely/coding/**` policy grants read/create/update to both
`coding` and `ci`; neither gets delete. The broader `timblakely/**` policy gives
write authority only to `ci`. Both retain authenticated default read access, so
coding's writes are isolated by prefix but its reads are not restricted to its
own prefix. Verify the more specific rule and cross-prefix denials against the
running registry before treating the ACL as live acceptance evidence.

Provision `registry-template/CODING_PASSWORD` and the matching `coding` bcrypt
entry in `HTPASSWD` through the assigned headless service account. Coding's own
ExternalSecret projects only that identity, never `CI_PASSWORD`. The existing
`registry-build-auth` remains for trusted builders; `registry-pull-auth` remains
read-only. No new coding push credential needs to be mounted into Zot: the
registry consumes the shared htpasswd file.

The coding client uploads over direct cluster HTTP to the exact Zot Service
on 8080. This avoids granting access to the shared internal Envoy:443 gateway,
but relies on cluster transport trust for scoped credentials and image layers;
do not describe it as end-to-end TLS. See [registry usage](../README.md) and
[the build/handoff guide](../../../../../services/opencode/handoff/README.md).
