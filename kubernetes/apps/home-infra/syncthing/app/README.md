# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/home-infra/syncthing/app/kopiur.yaml`

One physical repo (nuglab-storage:/volume1/nuglab/VolsyncKopia), one
maintenance owner: storage/shared's managed Maintenance runs quick-6h /
full-daily for every Repository CR pointed at this backend. Enabling it
here too would fight - each CR derives a distinct lease string
(kopiur/<ns>/<name>) and they can only yield to each other.
(Volsync's KopiaMaintenance was retired 2026-11-16 when its 13
ReplicationSources were all found paused.)


## `kubernetes/apps/home-infra/syncthing/app/usergroup.yaml`

Required by components/kustomize/pocket-id, which generates a
PocketIDOIDCClient named ${APP} whose allowedUserGroups points at a
PocketIDUserGroup of the same name. Without this the client never
reconciles ("get user group syncthing: ... not found") and the syncthing
Kustomization's health check fails on every pass.

