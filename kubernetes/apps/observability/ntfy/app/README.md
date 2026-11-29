# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/observability/ntfy/app/externalsecret.yaml`

The auth_users template calls htpasswd, and bcrypt salts every render, so
the synced Secret's data changes on EVERY refresh even when the vault
passwords are identical. Reloader (auto=true on the ntfy Deployment) then
rolls the pod each time: at 1h that was a pointless restart every hour,
490 times over 14 months of its log. 24h keeps daily drift-correction
against 1Password while cutting the storm to one roll/day. A password
rotation in the vault therefore takes up to a day to land; force it sooner
with: kubectl -n observability annotate externalsecret ntfy-credentials
force-sync=$(date +%s) --overwrite


## `kubernetes/apps/observability/ntfy/app/kopiur.yaml`

Adopt in place - never (re)initialize. The repository must already exist.

Volsync's KopiaMaintenance CR was retired 2026-11-16 after the volsync
parallel-run window closed (all 13 ReplicationSources paused; kopiur owns
every snapshot). kopiur now owns maintenance: default quick-6h/full-daily.
One physical repo (nuglab-storage:/volume1/nuglab/VolsyncKopia), one
maintenance owner: storage/shared's managed Maintenance runs quick-6h /
full-daily for every Repository CR pointed at this backend. Enabling it
here too would fight - each CR derives a distinct lease string
(kopiur/<ns>/<name>) and they can only yield to each other.
(Volsync's KopiaMaintenance was retired 2026-11-16 when its 13
ReplicationSources were all found paused.)

Disposable Kopia cache; old local cache PVC is preserved for rollback.

