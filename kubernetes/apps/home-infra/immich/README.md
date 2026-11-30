# Immich operations

## Data and recovery

The server stores media at `/photos`, backed by
`nuglab-storage.internal:/volume1/Media/Photos/Immich`. The `immich` PVC is
only the machine-learning model cache, not the photo library. Preserve the NFS
mount and container-visible paths across upgrades.

The application database is the CNPG cluster `home-infra/immich-db`.
CNPG archives database backups and WAL to the `immich` Barman ObjectStore.
Immich also writes scheduled SQL backups under `/photos/backups`.
Neither database backup mechanism backs up original photographs.

Before an upgrade, verify a current, restorable database backup. Prefer stopping
server writers while capturing it. Photograph and video coverage is the
operator's own 3-2-1 arrangement outside this repository, so nothing here
re-verifies it, obtains NAS credentials, or creates a second media copy: the
fresh database-only recovery point is the upgrade gate, because the database is
the state an irreversible migration changes. The media root is still the thing
that matters most, including `library`, `upload`, `profile`, `encoded-video`,
`thumbs`, and `backups`, plus any external libraries. The pre-upgrade database
contains 2,784 assets whose `originalPath` points into `encoded-video`; do not
treat that directory as disposable derived data. Preserve mount-marker files and
the configuration as well.

Record asset and association counts and hashes of a sample of original files
from every original directory before an upgrade, and repeat the same reads
afterwards. Matching digests show the upgrade left identities, memberships and
original bytes intact, which is the outcome that makes a media restore
unnecessary.

Database migrations can be irreversible. Rolling an image back against an
already-migrated database is not a recovery procedure. Restore the pre-upgrade
database into a fresh database with application writers stopped, use its matching
application version, and recover the corresponding files when necessary.
Do not overwrite or delete the live database or media as an upgrade step.

## Application upgrades

Update the server and machine-learning images together and keep the existing
`-openvino` variant. Do not combine an application upgrade with a PostgreSQL
major upgrade, extension changes, storage-template migration, or ML reset unless
the upstream release explicitly requires it.

The machine-learning image is built once per accelerator variant, and the
OpenVINO build runs on a self-hosted runner, so a release can ship without its
`-openvino` tag when that build fails. Check
`ghcr.io/immich-app/immich-machine-learning` for the exact tag before pinning a
release; `v3.4.2-openvino` was never published. The machine-learning HTTP
interface is only `/ping` and `/predict` and reports no version, so pairing the
v3.4.2 server with `v3.4.1-openvino` is supported: the only change in that
release's machine-learning tree was its version string. Move the machine-learning
pin back to the server's release as soon as a published `-openvino` tag matches.

The v3.1.0 to v3.4.2 upgrade is supported without an intermediate release. It
includes face/person schema migrations and index creation. Allow sufficient
startup time and free database disk space; do not repeatedly interrupt an
active migration. Existing PostgreSQL 18.1, pgvector 0.8.1, and VectorChord 0.5.3
satisfy the target release's documented requirements.

The server uses `Recreate` so old and new application versions do not run
against the same database during rollout. Its startup probe permits 30 minutes
for migrations and the Helm upgrade timeout is 35 minutes. Flux uses
`RetryOnFailure` instead of automatic rollback: a health-check timeout must not
restart an old application against a migrated database. Investigate any failed
upgrade before considering a database restore.

The owning Flux Kustomization repeats the upgrade-strategy override in
`patch.yaml` because the shared HelmRelease component otherwise replaces the
application's strategy with `RemediateOnFailure` during rendering. Check the
fully rendered HelmRelease, not just the application values, before deployment.

The current storage template uses dates and filenames, not the EXIF variables
whose sanitization changed in v3.4. No photo-directory rename or bulk template
migration is required. ML model revision v2 remains opt-in for this custom
deployment; an upgrade alone does not require reprocessing photos or faces.

References:

- <https://docs.immich.app/install/upgrading>
- <https://docs.immich.app/administration/backup-and-restore>
- <https://docs.immich.app/administration/postgres-standalone>
- <https://github.com/immich-app/immich/releases/tag/v3.4.2>
