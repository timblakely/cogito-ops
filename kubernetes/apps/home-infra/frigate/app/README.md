# Frigate

[Frigate](https://frigate.video) is an NVR that performs real-time object detection
on camera streams. It runs CPU-only detection (OpenVINO) so a camera can be
added without retuning a detector. Camera configuration is runtime-owned; see
Camera streams for how the first camera (`g6_turret`, a UniFi G6 Turret) gets
its stream credentials.

## Access model

Authentication is handled by an [oauth2-proxy](https://oauth2-proxy.github.io)
sidecar in the same Pod, federated to Pocket ID; Frigate's own login is disabled.

```text
browser ──HTTPS──▶ Envoy (envoy-internal) ──▶ oauth2-proxy :4180
                                                 │  OIDC login (Pocket ID)
                                                 │  allowed_groups: frigate, frigate-admins
                                                 │  strips client identity headers, then sets
                                                 │  X-Forwarded-User / -Preferred-Username /
                                                 │  -Groups / -Email and X-Proxy-Secret
                                                 ▼
                                           Frigate 127.0.0.1:8971
```

- Only port **4180** is published (Service, HTTPRoute, NetworkPolicy). Frigate's
  `8971`, its internal `5000` and go2rtc's `1984` have no Service port or route,
  and the NetworkPolicy allows no traffic to them from other namespaces.
- The HTTPRoute removes 16 client headers before they can reach the pod:
  `X-Proxy-Secret`, `Remote-User/Groups/Email/Name/Role`, `X-Forwarded-Groups`,
  all four `X-Auth-Request-*` and all five `X-authentik-*` names — every identity
  header Frigate's nginx copies from the client except
  `X-Forwarded-User/Email/Preferred-Username`. Those three are omitted only
  because the Gateway API caps one remove list at 16 entries, and
  oauth2-proxy itself strips-and-replaces them on every proxied request
  (all four `X-Forwarded-*` claim headers and `X-Proxy-Secret` are injected with
  `preserveRequestValue: false` → the strip middleware deletes any client
  value before injection, `pkg/middleware/headers.go`).
- The proxy sets `X-Forwarded-Preferred-Username` (Pocket ID username) and
  `X-Forwarded-Groups` (Pocket ID groups); Frigate maps them in `proxy.header_map`
  with `role_map.admin: [frigate-admins]` and `default_role: viewer`.
- **`X-Proxy-Secret` backstop.** Frigate's nginx copies client identity headers
  verbatim, so a request that reaches `8971` without that header is refused with
  401 by Frigate (`proxy.auth_secret`) even if the NetworkPolicy were ever
  bypassed. The header value is injected by the proxy from a file
  (`injectRequestHeaders` + `secretSource.fromFile` in the alpha config);
  Frigate receives the same value via `{FRIGATE_PROXY_AUTH_SECRET}` env
  substitution, and the client copy is stripped by the proxy first. Both
  containers fail closed at startup unless the two secret files are exact,
  byte-identical, newline-free and 32 bytes (cookie) / non-empty and matching
  the env (trust); the `proxy-config-test` initContainer runs the proxy's own
  `--config-test` against the mounted configs on every rollout.

### Email verification is deliberately not asserted

`oidcConfig.insecureAllowUnverifiedEmail: true` is required: Pocket ID ships
`email_verified: false` for every provisioned user (its optional email-verification flow is off
cluster-wide), and oauth2-proxy's default rejects such ID tokens during code redemption — every
login 403s without this flag. This asserts nothing about mailbox ownership, which this app never
uses: users are admin-provisioned in a private trusted Pocket ID, and both identity and roles come
from the signed ID token's `preferred_username` and `groups` claims (`allowedGroups` plus Pocket
ID's per-client allowed groups). No Frigate role is ever derived from an email address.

### oauth2-proxy configuration layout

oauth2-proxy is configured with the stable TOML file **plus** `alpha.yaml`.
When `--alpha-config` is used, every option that has migrated to the alpha
format (`providers`, `upstreams`, `server`, header injection) **must be removed
from the TOML** — the loader rejects leftover keys (verified against
`v7.15.6` with `--config-test`). So `alpha.yaml` carries the provider, upstream
and listen configuration, and the TOML keeps only `cookie_*`, `redirect_url`,
`email_domains` and `skip_provider_button`. The image is pinned from
**quay.io** (`ghcr.io` has no `v7.15.6` tag; the pull fails `not found`).
`clientID`/`clientSecret` live in alpha as `${CLIENT_ID}`/`${CLIENT_SECRET}`
resolved by oauth2-proxy's own envsubst from Secret-populated env; they are
written `$${CLIENT_ID}` in Git so Flux's post-build substitution passes them
through literally (this cluster runs `StrictPostBuildSubstitutions=true`).
- Pocket ID admin role is unrelated to Frigate's admin role; `frigate-admins` is
  the only group mapped to Frigate admin.
- An Envoy `SecurityPolicy` for this host existed during the interim
  gate-only setup and is removed by this rollout so only one OIDC flow applies.

## Sessions

- `cookie_expire = 1h` is the hard bound; `cookie_refresh = 15m` re-validates and
  refreshes the token, and a refreshed ID token replaces the cached user, groups
  and claims (oauth2-proxy `OIDCProvider.RefreshSession`).
- Pocket ID (running v2.5.0, which includes the v1.11.0 refresh-ID-token and
  v1.12.0 refresh-groups fixes) also checks on every refresh that the user still
  exists, is enabled and is still in an allowed group.
- Net effect: full access loss takes at most ~15 minutes; an admin↔viewer role
  change takes at most 1h (a new login applies it immediately).

## Secrets

| Secret | Source | Notes |
| --- | --- | --- |
| `frigate-oidc` | Pocket ID (`PocketIDOIDCClient`) | client id/secret |
| `frigate-proxy-cookie` | ESO `Password` generator, `refreshPolicy: CreatedOnce` | raw 32 bytes, no newline |
| `frigate-proxy-trust` | ESO `Password` generator, `CreatedOnce` | shared by proxy (file) and Frigate (env) |
| `frigate-admin-bootstrap` | created by hand, not Flux-managed | break-glass local admin; valid only while `auth.enabled` is true |
| `frigate-protect` | Two `file/…` attachment references into the 1Password item `frigate-protect` via the `onepassword` ClusterSecretStore | `FRIGATE_PROTECT_MAIN_URL` / `FRIGATE_PROTECT_SUB_URL` stream URLs for `g6_turret`, delivered to the main container as env only, templated (`mergePolicy: Replace`) into go2rtc-ready form. The item also holds the Protect API key, but the Secret maps only the two attachments — the API key never reaches Frigate |

Generated secrets live only in the cluster. If both are lost (namespace and ESO
state destroyed) the generators produce new values: every user must log in again
and the migration rewrites `proxy.auth_secret` on the next rollout. That is an
availability event, not an authentication bypass: the new values are never
published in Git, logs or events, and old cookies or headers stop validating.
The break-glass admin account is usable only while native auth is enabled;
after the cutover it is disabled and the database remains the source of truth.

## Config migration

`/config/config.yml` is owned by the Frigate UI after first start, so Git never
overwrites it. The `seed-config` initContainer copies the Git config only when
the file is absent; the `migrate-auth` initContainer then applies auth/proxy keys
with a targeted, idempotent merge (backup to `config.yml.pre-<revision>` first,
atomic write, reload-and-verify, explicit fail on any ambiguity or secret
mismatch). A marker file `/config/.auth-schema` gates the revision:

- `frigate-sso-1` — records the marker only; no auth keys change (auth stays on).
- `frigate-sso-2` — requires the trust secret and logout URL, disables native
  auth, enables the proxy trust block. This is the cutover.

`proxy.auth_secret` is written as the env reference `{FRIGATE_PROXY_AUTH_SECRET}`,
never a literal, and the script refuses to write any file containing the secret
value. The deployment strategy is `Recreate`: a failing initContainer leaves the
service **down** (the old pod is already gone) rather than running with an
unverified auth state — fail-closed means refusing to serve, not continuing to
serve. Rollback after the cutover restores `config.yml.pre-frigate-sso-2` and
repoints the route to the old gate path; until then no rollback is needed.

> `kustomize` `prune: true` deletes PVC `frigate` (SQLite DB + config.yml). Do
> not apply a Kustomization whose inventory lacks that PVC.

## Storage

| Volume | Where | Notes |
| --- | --- | --- |
| `/media/frigate` | `nuglab-storage.internal:/volume1/nuglab`, kubelet `subPath: Frigate` | Recordings archive on the NAS. No PV object means the volume lifecycle can never auto-delete it; workloads that mount the share can still modify or remove data. NAS-side quota and backup status are unverified. |
| `/tmp/cache` | tmpfs `emptyDir` (512 Mi) | Segment cache; completed segments are transferred from RAM to `/media/frigate`. |
| `/config` | PVC `frigate` (Ceph `ceph-block`, 5 Gi) | SQLite DB + `config.yml`; volsync/kopia-backed (see `kopiur.yaml`). Unchanged by the NFS move. |
| — (kept alive, unmounted) | PVC `frigate-media` (Ceph `ceph-block`, 20 Gi) | Rollback anchor from the pre-NFS layout, held by the `media-legacy` persistence key with the original spec and `forceRename`; `advancedMounts: frigate: {}` keeps it rendered by the release (so Helm cannot delete it) while attaching it to nothing. |

- Removing the `media-legacy` persistence key makes Helm **delete** `frigate-media`
  (it is release-owned); keep it until the operator has explicitly retired the
  rollback anchor and verified the NAS path holds what must survive.
- The NAS child path `/volume1/nuglab/Frigate` is provisioned and preflighted:
  created empty; the export root-squashes root to `uid 1024/gid 100` and full
  write/read/sync/rename/delete semantics were verified; `mountOptions` are
  deliberately left unset, matching the known-good native NFS behavior on these
  nodes (preflight observed NFSv4.1 with the client's default options).
- Recording retention (approved: 14 days continuous) uses the installed-0.18.3
  keys,
  `record.enabled: true` with `record.continuous.days: 14` — the Git seed carries
  them for fresh config volumes; the live runtime file gets the same keys via
  `GET /api/config/raw` → `POST /api/config/save?save_option=restart` (validates
  before write) as an operator action. `alerts`/`detections` keep their 10-day
  defaults, `motion.days` defaults to `0`, and continuous coverage is
  `max(continuous, motion)`; review-item holds and exports persist beyond the
  window as Frigate exceptions. No per-camera retain overrides are configured;
  a commissioned camera inherits this global window (see Camera streams).
  Measured capacity sizing is pending the first camera's recording data.
- `kopiur` backs up only the config PVC; NAS-side backup of the recordings
  archive is unverified.

## Camera streams

The standard repo flow: the ExternalSecret (`externalsecret-protect.yaml`)
reads the two stream-URL **file attachments** of the 1Password item
`frigate-protect` through explicit `remoteRef`s (`property:
file/<attachment-name>`, which must equal the attachment names exactly —
`dataFrom.extract` maps item *fields* only and cannot read attachments) and
`frigate-protect` with `mergePolicy: Replace`. The Protect API key lives in
the same item but is not one of the two referenced attachments, so it never
enters the Secret or the pod. The template converts Protect's
shared links per the official
[0.18 UniFi Protect camera page](https://docs.frigate.video/configuration/camera_specific/#unifi-protect-cameras)
— trim, `rtsps://` → `rtspx://`, drop the trailing `?enableSrtp` — leaving
the raw attachment untouched in the vault. The main container receives
`FRIGATE_PROTECT_MAIN_URL` / `FRIGATE_PROTECT_SUB_URL` via `secretKeyRef`,
and the runtime config references them with Frigate's native `{FRIGATE_*}`
environment substitution (documented for camera and go2rtc stream URLs,
resolved from the container environment).

Camera configuration is runtime-owned: the Git seed keeps `cameras: {}` and
nothing in Git enforces or overwrites cameras. The runtime block below (per
the official 0.18 UniFi Protect camera page) is applied through the Frigate UI
or the validated `GET /api/config/raw` →
`POST /api/config/save?save_option=restart` path. Measured streams: main HEVC
3840x2160@30 ≈ 6.6 Mbps, sub HEVC 640x360@30 ≈ 0.28 Mbps; recording inherits
the global 14-day continuous window on the main stream ≈ 998 GB decimal
(≈ 930 GiB, 0.91 TiB):

```yaml
go2rtc:
  streams:
    g6_turret: ["{FRIGATE_PROTECT_MAIN_URL}"]
    g6_turret_sub: ["{FRIGATE_PROTECT_SUB_URL}"]
cameras:
  g6_turret:
    detect:
      width: 640
      height: 360
      fps: 5
    ffmpeg:
      input_args: preset-rtsp-restream
      output_args:
        record: preset-record-ubiquiti
      inputs:
        - path: rtsp://127.0.0.1:8554/g6_turret
          roles: [record]
        - path: rtsp://127.0.0.1:8554/g6_turret_sub
          roles: [detect]
```

Publication order (`Recreate`, the env requires the Secret to exist): store
the attachment URLs on the item → apply the reviewed `frigate-protect`
ExternalSecret standalone, confirm Ready and both keys non-empty without
printing values:
`kubectl -n home-infra get secret frigate-protect -o jsonpath='{.data}' | jq -r 'to_entries[] | "\(.key) bytes=\(.value | @base64d | length)"'`
→ publish the Git change (Flux adopts the identical ExternalSecret). Without
the Secret in place first, the recreated pod waits on missing env. Verify
live streams via the Settings UI or `/api/go2rtc/streams`.

## Verification

| Check | Command | Expected |
| --- | --- | --- |
| Migration pre-cutover | `kubectl -n home-infra logs deploy/frigate -c migrate-auth` | `no auth keys changed` (rev 1) / `applied keys` (rev 2) |
| Preflight | same, line `proxy secrets ok` | `byte_identical=True` |
| Proxy config | `kubectl -n home-infra logs deploy/frigate -c proxy-config-test` | `configuration is valid` |
| Unauthenticated app | `curl -sSI https://frigate.timblakely.com/` | single `302` to Pocket ID authorize with `code_challenge_method=S256` and `nonce` |
| Missing trust header | `kubectl -n home-infra exec deploy/frigate -c main -- curl -s -o /dev/null -w '%{http_code}' -H 'X-Forwarded-Preferred-Username: spoof' http://127.0.0.1:8971/` | `401` (auth_secret) |
| Signed-in viewer/member | browser as a `frigate`-only user | 200, viewer role |
| Signed-in admin | browser as `frigate-admins` | 200, admin role, config UI |
| Group revoked | remove user from groups, wait ~15 min | next request re-logs in |

## Maintenance

- Camera onboarding and storage live in the Frigate UI under Settings; the DB
  keeps them and Git will not overwrite them (see migration above).
- `kopiur backup create -n home-infra frigate` is a pre-start hook on the
  `frigate` Kustomization.
- Logs: `kubectl -n home-infra logs deploy/frigate -c main` (Frigate) or
  `-c proxy` (oauth2-proxy).
