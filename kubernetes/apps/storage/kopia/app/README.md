# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/storage/kopia/app/repository.yaml`

A dedicated, app-agnostic connection to the same NFS-backed repository
every migrated app's per-app Repository already points at (see e.g.
kubernetes/apps/llm/opencode/app/kopiur.yaml). This one exists only to
host the browsing web UI (spec.server below) - it has no SnapshotPolicy
of its own and backs up nothing. Lives in this app (not the kopiur
operator's own app, and not any one migrated app's directory) because
the repository - and its UI - is shared infrastructure that outlives
any single app. This app slot previously ran a standalone kopia UI on
an abandoned Volsync-compatible fork image; retired in favor of
kopiur's native server feature, which stays correct automatically since
it reads the same repository kopiur itself writes to.

Sole maintenance owner for the shared physical repo: every other Repository
CR pointed at this backend keeps maintenance disabled (see their comments),
because each CR would derive a distinct lease and only fight. Default
quick-6h / full-daily schedule.
takeoverPolicy is back at Never: the one-time Force claim from the retired
volsync mover's `maintenance@volsync` lease succeeded 2026-11-16 23:31 UTC
(Full run, action=Claim). Keep Never from here on.

