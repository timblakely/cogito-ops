# Frigate

Video detection and recording for home cameras. This is the camera-free base install: no camera is
configured, recording is disabled, and nothing but the authenticated web UI is reachable.

## Placement

Ordinary untainted nodes, `deployment` with `Recreate` because `/config` is a single-writer RWO
volume. Intel i915 hardware acceleration is not requested yet, so decode and detection run on CPU
with the bundled OpenVINO model. See `kubernetes/NODE-TENANCY.md` for the hosts a workload may use.

## Storage

| Path | Volume | Notes |
| --- | --- | --- |
| `/config` | PVC `frigate`, `ceph-block`, 5 GiB | `frigate.db` (SQLite) plus `config.yml`; provisioned by `components/kustomize/volsync`, which also makes it restorable from Kopia |
| `/media/frigate` | PVC `frigate-media`, `ceph-block`, 20 GiB | Recordings and export output. Recording is disabled, so it stays nearly empty |
| `/tmp/cache` | tmpfs, 512 MiB | Recording segment buffer. Required to be on fast storage |
| `/dev/shm` | tmpfs, 256 MiB | Detection frame shared memory |

Both tmpfs volumes count against the container memory limit of 4 GiB. Raise the limit together with
the caches when cameras are added; upstream sizing is roughly `width * height * 1.5` bytes per
detect stream plus 50 MiB.

## Who owns `config.yml`

Git owns the first copy. The `seed-config` init container copies `configMaps.config` to
`/config/config.yml` **only when the file is absent**, so Frigate owns it from the first start
onward: the Settings UI, the camera wizard, and version migrations all rewrite that file in place.

The consequence is deliberate: UI edits survive upgrades, and they also drift away from Git. The
manifest in this directory is a starting point and a recovery reference, not the live source of
truth. Anything secret that a future config revision needs (camera passwords, MQTT credentials)
must arrive from a `Secret` projected into the pod rather than be committed here, because everything
in this directory is stored in the repository in cleartext.

## Sign-in

Two logins, by design:

1. Pocket ID, enforced by Envoy. `oidc.yaml` registers the `frigate` OIDC client and user group and
   attaches a `SecurityPolicy` to the HTTPRoute. The Pocket ID operator creates the `frigate-oidc`
   Secret, so there is no vault item to provision.
2. Frigate's own authentication, left enabled. Envoy does not pass a verified identity to the
   upstream, so Frigate cannot trust anyone else's assertion about who you are. Do not set
   `auth.enabled: false` and do not add header-based trusted identities: the Envoy gate is not a
   substitute for native auth, and port 5000 inside the pod is unauthenticated by design.

### First boot and the bootstrap credential

On a fresh database Frigate creates `admin` with a generated password and prints it in a banner in the
`-c main` log, and that value stays in the pod's log stream until the pod is replaced. Read it in your
own terminal, never into a file, ticket, or chat:

```sh
kubectl -n home-infra logs deploy/frigate -c main | grep -iE 'User: admin|Password:'
```

The first install on 2026-12-01 let that banner reach a captured artifact, so the credential was rotated
through Frigate's own API and the replacement was placed in a Secret this directory deliberately does
not manage, so that Git never carries it:

```sh
kubectl -n home-infra get secret frigate-admin-bootstrap -o jsonpath='{.data.password}' | base64 -d
```

The username is `admin`. Sign in with it, set your own password under Settings → Users, then delete the
bootstrap Secret — nothing reconciles it and nothing will recreate it:

```sh
kubectl -n home-infra delete secret frigate-admin-bootstrap
```

Rotation mechanics worth knowing before you script one: `POST /api/login` with `{"user", "password"}`
answers `200` with an empty body and sets the `frigate_token` JWT cookie; pass that value as
`Authorization: Bearer` to `PUT /api/users/admin/password` with `{"password", "old_password"}` (at least
12 characters). Both routes share the `failed_login_rate_limit` budget, so a verification script that
logs in a few times in a row gets `429` and must wait — that is the limiter, not a wrong password. The
hash lives in `/config/frigate.db`, which is in the backup set, so a restore carries your password with
it.

Two consequences of the gate-plus-native-auth design are worth stating plainly:

- Frigate accepts only its own JWTs. A Pocket ID token is worthless against Frigate, so scripts use
  `Authorization: Bearer <frigate jwt>` and Home Assistant uses a native Frigate service account.
- Envoy Gateway cannot turn Pocket ID claims into identity headers (`claimToHeaders` exists only on
  `JWTProvider`, not `OIDC`), and it does not strip client-supplied `X-Forwarded-User` or
  `X-Forwarded-Groups`. So `proxy.header_map` must stay unset in the config: pairing it with this
  gate would let any allowed user claim `admin` by sending their own headers. A true single-sign-on
  layout needs a header-setting hop such as oauth2-proxy in front of `8971`, plus header removal on
  every route that reaches the pod, and only then `auth.enabled: false`.

A bearer client that must cross the HTTPRoute also needs `passThroughAuthHeader` on the Envoy OIDC
config, otherwise the gate intercepts it before Frigate sees the token; an in-cluster client can
instead use `http://frigate.home-infra.svc.cluster.local:8971` with an exception added to the
policy below.

What a deploy can prove without a user is one thing: every unauthenticated path, `/` and `/login`
included, gets a `302` to Pocket ID. The full roundtrip — passkey at Pocket ID, callback, then Envoy
forwarding to `8971` where Frigate asks for its own sign-in — belongs to the operator and is the first
thing to do after a fresh install.

## Network reach

Only port `8971` is published, through `envoy-internal`. `networkpolicy.yaml` narrows ingress to the
`envoy-internal` data-plane pods and denies everything else inbound, including:

| Port | What it is | Why it stays closed |
| --- | --- | --- |
| 5000 | Frigate's internal UI and API, **no authentication** | Any pod that could reach it would own Frigate |
| 1984 | go2rtc web UI and REST API, no authentication | Same reason, plus it can pull camera streams |
| 8554, 8555 | RTSP restream and WebRTC | No L4 address exists yet and no consumer is defined |

The single `from` element ANDs the namespace selector with the Envoy pod labels, so same-namespace
pods are denied as well; on the first deploy a probe pod in `default` and one in `home-infra` both
timed out against `5000`, `1984`, and `8971` on the pod IP and on the Service.

Kubelet probes reach port 5000 from the node, which is outside NetworkPolicy scope. That port is
deliberate for probes: `8971` answers `/api/version` only for an authenticated session (it returns
`401` otherwise), so probing it would keep the pod permanently unready. A future Home Assistant or
in-cluster integration needs an explicit exception in this policy **and** native Frigate credentials on
the caller; nothing is opened in advance. Egress is unrestricted, which the MQTT publisher to
`mosquitto.database` needs.

## Rollout budget

The image unpacks to 2.1 GiB. On a node with no cached copy the pull alone measured 2 m 46 s
(`kristeva`, first install 2026-12-01), and Frigate then runs its SQLite migrations before
`/api/version` answers. The HelmRelease install and upgrade timeouts are 10 m, and the app
Kustomization raises the component's 3 m Kustomization timeout — which also bounds its health check
on the HelmRelease — to 15 m. With the component defaults the first install reported
`Helm install failed ... context deadline exceeded` and the app Kustomization reported a failed
health check while the pod was still pulling, even though the pod came up healthy. On a warm node the
pod is Ready in under a minute.

## Backup

`kopiur.yaml` snapshots PVC `frigate` hourly (keep 24 hourly, 7 daily) into the shared Kopia
repository on `nuglab`. `frigate-media` is intentionally not a source: recordings are large,
re-creatable, and would dominate the repository. `KOPIA_PASSWORD` comes from the shared
`volsync-template` item through `components/kustomize/volsync`, which also creates the `frigate`
claim itself; `camofox` shows this single-claim shape binds on a first install whose Kopia
repository does not exist yet, with `frigate-dst` never triggered.

`maintenance.enabled: false` and `create.enabled: false` are required, not stylistic: one Kopia
backend has one maintenance owner, and `storage/shared` already holds it
(`kubernetes/apps/home-infra/obsidian-remote/app/README.md`). The native `ReplicationSource` is
carried `paused: true` because Kopiur took over snapshotting cluster-wide on 2026-11-16.

No restore runbook is committed in this repository, and none of these snapshots has been restored
for this app. Treat the first recovery as a test, the same way
`kubernetes/apps/cluster-infra/registry/README.md` frames its own snapshots.

## Deferred

- Cameras, their RTSP credentials (a 1Password `ExternalSecret` when the time comes), and any
  detection zones.
- i915 acceleration: VAAPI decode and an OpenVINO `device: GPU` detector need
  `gpu.intel.com/i915: 1` plus a `gpu-type` node selector, following
  `kubernetes/apps/home-infra/immich/app/helmrelease.yaml`.
- go2rtc/WebRTC live view from outside the cluster, which needs a LAN address from the Cilium
  `192.168.69.0/24` pool and go2rtc address configuration.
- Enabling recording, which should be reviewed together with Ceph OSD load on the NUCs.
- A `ServiceMonitor` for `/api/metrics`, which requires authentication and therefore bearer
  credentials in observability.
- Camera-VLAN reachability. No workload here uses the unused `iot` network attachment yet, so
  pod-to-camera RTSP egress is untested.
