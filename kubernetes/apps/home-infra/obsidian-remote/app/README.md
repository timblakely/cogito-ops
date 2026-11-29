# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/home-infra/obsidian-remote/app/kopiur.yaml`

One physical repo (nuglab-storage:/volume1/nuglab/VolsyncKopia), one
maintenance owner: storage/shared's managed Maintenance runs quick-6h /
full-daily for every Repository CR pointed at this backend. Enabling it
here too would fight - each CR derives a distinct lease string
(kopiur/<ns>/<name>) and they can only yield to each other.
(Volsync's KopiaMaintenance was retired 2026-11-16 when its 13
ReplicationSources were all found paused.)

