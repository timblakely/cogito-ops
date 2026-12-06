# Coding builds and trusted rollout handoff

Coding can build and publish candidate images without becoming a cluster
administrator. Deployment is a separate, policy-bound request executed by the
trusted administration host. These files describe the implementation, not a
record of completed deployment or isolation tests.

## Ordinary builds do not use this handoff

A normal coder-owned Dockerfile build calls `/usr/local/bin/buildctl` directly
over the mounted mTLS endpoint with `--output type=local,dest=/workspace/...`.
It needs no receipt, registry push, broker submission or admin execution; put
tests in Dockerfile `RUN` steps and interrupt the foreground client to cancel.
The full command and the executor-vs-sandbox resource distinction are in
[`services/opencode/README.md`](../README.md) under “Ordinary coder-owned
builds”. This handoff exists only for publishing a candidate image and
requesting a policy-bound rollout.

## Boundaries and components

```text
coding client -- mTLS :1234 --> dedicated rootless BuildKit pod
     |                                  |
     |                                  +-- HTTP :8080 --> Zot
     |                                                       |
     +-- bearer HTTP :8080 --> SQLite broker                  digest
                                    ^                          |
                                    |                          |
                           trusted dispatcher                  |
                                    |                          |
                           admin OpenCode session              |
                                    |                          |
                     ConfigMap-mounted admin.py <--------------+
                                    |
                   jj main publication -> Flux -> health checks
```

| Component | Responsibility and authority |
| --- | --- |
| `client.py` | Snapshots a context, invokes `buildctl`, records a receipt, submits requests and reads status. No deployment credentials. |
| `broker.py` | Authenticated submit/status API and durable SQLite journal; validates the allowed payload and serializes active requests per target. No admin OpenCode password, Kubernetes token or outbound network access. |
| `dispatcher.py` | Separate trusted deployment with the admin OpenCode password and broker admin token. Delivers a fixed command to a deterministic, dedicated admin session; it is not a general coding-to-admin prompt gateway. |
| `admin.py` | Trusted code mounted into the administration host, independently validates its mounted policy, publishes the single permitted image edit and verifies the rollout. Does not execute source-repository build scripts except the trusted repository validation entrypoint. |
| `policy.json` | Administrator-owned target grants: repository, manifest, workload, Flux owner, expected smoke path, authorization identifier and optional expiry. A receipt cannot grant or widen permission. |

Coding retains read-only GitHub credentials and receives no Kubernetes identity,
vault service account, admin password, browser profile or general administration
gateway. A narrowly scoped handoff token is not an admin API credential. Other
targets require an explicit trusted policy grant. The grants below permit the
preview and the actual coding host's image rollout through admin; they do not
permit rolling the admin host or arbitrary production workloads.

## Build execution and registry transport

The coding HelmRelease installs `buildctl` from the digest-pinned BuildKit image
into an ephemeral tools volume; it is not downloaded at runtime from an unpinned
release. The daemon runs in the separate `coding-buildkit` pod as uid 1000, using
BuildKit's own rootless user namespace. It deliberately does **not** set
`hostUsers: false`: nesting RootlessKit's mappings inside a pod user namespace
failed preflight. This does not remove the separate coding/preview pods' own
user-namespace settings.

BuildKit uses the rootless OverlayFS snapshotter and
`--oci-worker-no-process-sandbox`, with seccomp and AppArmor `Unconfined`, but no
privileged container. A dedicated live preflight on kristeva proved OverlayFS
with a real Dockerfile RUN and image export under these settings. The native
snapshotter exhausted the bounded 25Gi cache during the actual-image build;
OverlayFS avoids its per-layer full filesystem copies. The cache remains 25Gi,
with no cache deletion or storage expansion required for this configuration
change. This preflight does not establish a completed actual OpenCode image or
rollout; the end-to-end build follows publication of the new configuration.
These are explicit
isolation tradeoffs: builds share the dedicated daemon's process sandbox, not
an independently hardened sandbox for each Dockerfile. The pod has only its
configuration, its own mTLS server credentials and a dedicated 25Gi Ceph cache;
no agent home/workspace PVCs, Kubernetes token, vault or administration secrets
are mounted. CPU/memory limits are 4 CPU/8Gi. Public dependency downloads are
allowed on 80/443 with private and management ranges excluded. The finite pod
resources and dedicated cache are not permission to run unrelated workloads.

Client/server certificates come from the dedicated cert-manager CA; the daemon
accepts coding's client certificate on port 1234. Image upload uses exactly
`http://registry.cluster-infra.svc.cluster.local:8080`, allowed by namespace and
pod selector. There is no broad exception for the internal Envoy gateway on
443: that would also expose unrelated administration routes. The receipt uses
the normal `registry.timblakely.com` name for later digest pulls.

The Docker config exposes only the `coding` Zot identity, not the `ci` builder
identity. Its read/create/update grant is under `timblakely/coding/**`, with no
delete grant and no writes outside that prefix. Zot currently also has an
authenticated default read policy under `timblakely/**`; do not describe the
coding identity as unable to read those other repositories. Upload transport is
plain HTTP inside the cluster: network policy and cluster transport are trusted
for confidentiality/integrity of the scoped registry credential and layers.
The broker's bearer-token API likewise uses cluster HTTP, not end-to-end TLS.
Neither should be exposed through a general public or admin gateway.

## Coding usage

Run the mounted client in the coding container. Keep workspaces and receipts
under persistent `/workspace`, not disposable temporary storage. From a prepared
checkout, choose the full 40-character source commit SHA and an output path
outside the build context. To build the actual coding OpenCode image, run from
the repository root with the normal `services/opencode` context, including its
lead-defaults inputs, and select the OpenCode recipe adapter:

```sh
mkdir -p /workspace/handoff-receipts
python3 /etc/opencode/coding/client.py build services/opencode \
  --recipe opencode \
  --repository opencode-cogito \
  --revision <full-source-commit-sha> \
  --output /workspace/handoff-receipts/opencode-coding.json
```

`--recipe opencode` copies `recovery/op-headless` to root `op-headless` inside
the frozen snapshot **before** hashing it, using the same helper flattening as
the existing manual builder. The unchanged Dockerfile requires that root file
for `COPY op-headless`; building the normal context without this adapter fails
at that missing input. The adapter refuses a missing, symlinked or escaping
helper and any preexisting root `op-headless`, rather than overwriting it. It
does not modify the checkout or Dockerfile. Generic builds without `--recipe`
retain their existing behavior, including preview builds. This correction is
not evidence that the retried actual-image build or rollout has succeeded.

The client builds Linux amd64 with the Dockerfile frontend, pushes a
`snapshot-<hash-prefix>` tag and writes the digest-pinned receipt:

```json
{
  "image": "registry.timblakely.com/timblakely/coding/opencode-cogito@sha256:<64-hex-digest>",
  "source_revision": "<40-hex-commit-sha>",
  "snapshot_sha256": "<64-hex-context-hash>"
}
```

Snapshot copying excludes `.git`, `.jj`, `.env`, `.env.*` and `*.pem` at all
levels, rejects symlinks escaping the context, and hashes copied paths, modes,
link targets and file contents. Dockerfile frontend processing honors
`.dockerignore`; the snapshot hash is of the copied tree after any selected
recipe adaptation and before frontend filtering. These exclusions are not
comprehensive secret scanning. Inspect the
context and Dockerfile before building; never pass administration credentials.
The supplied source SHA and snapshot hash are provenance assertions, **not
independent attestation** that a digest was built from a clean commit. The
administrator verifies registry identity/digest, not source reproducibility.

### Explicit target grants

The policy covers these two targets as standing narrow grants with no scheduled
expiry; it is not evidence that either has completed a live rollout. An absent
`expires` field means the grant stands until explicitly revoked. Temporary
grants may specify `expires`, which is enforced fail-closed when present.
Administrators revoke target authority through trusted policy changes and can
revoke submitter access by rotating the projected handoff credentials. Credential
rotation is not a rollback or proof that an already submitted write stopped;
inspect active requests before resolving their outcomes.

| Target | Authorization identifier | Candidate repository | Managed object |
| --- | --- | --- | --- |
| `opencode-coding` | `opencode-coding-iteration` | `registry.timblakely.com/timblakely/coding/opencode-cogito` | `coding/opencode-coding` HelmRelease |
| `coding-preview` | `coding-preview-iteration` | `registry.timblakely.com/timblakely/coding/preview` | `coding/coding-preview` Deployment |

The identifier is a policy selector, not a bearer secret. Obtain the exact
current desired and live image through the trusted admin/operator status path.
For the coding host, the HelmRelease's image `repository` and `tag` compose the
**full raw image**, including any `tag@sha256:digest` suffix. Pass that value
verbatim as `expected-image`; do not strip its tag, guess it or reuse stale state.
The admin checks the live HelmRelease and Deployment as well as the repository
manifest. Coding does not need Kubernetes credentials for this precondition.

The receipt intentionally has canonical `repository@sha256:digest` form, without
a tag. Build upload tags and the executor-generated HelmRelease candidate tag
are presentation details: their digest must identify the same artifact. They
need not have the same textual tag: the upload uses `snapshot-<hash-prefix>`,
while the coding HelmRelease uses `candidate-<first-12-digest-hex>@sha256:<digest>`
as its `tag` value. Do not substitute the canonical receipt image for the next
rollout's raw `expected-image`; obtain the exact current raw manifest/live value
again.

### Submit and track the coding-host rollout

Rolling `opencode-coding` restarts the coding OpenCode/Paseo pod that may be
hosting the submitting session. Before submitting, checkpoint the receipt,
complete request payload and deterministic request ID on persistent storage.
The ID is SHA-256 of the exact payload serialized as sorted-key, compact JSON,
matching the broker; this lets another session query a request even if the
submission response is lost. For example, prepare the checkpoint without any
credential data:

```sh
EXPECTED_IMAGE='<current full raw image including tag@sha256:digest>'
python3 - "$EXPECTED_IMAGE" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

directory = Path('/workspace/handoff-receipts')
payload = dict(json.loads((directory / 'opencode-coding.json').read_text()),
               target='opencode-coding', authorization='opencode-coding-iteration',
               expected_image=sys.argv[1])
request_id = hashlib.sha256(json.dumps(payload, sort_keys=True,
                                      separators=(',', ':')).encode()).hexdigest()
(directory / 'opencode-coding-request.json').write_text(
    json.dumps({'id': request_id, 'payload': payload}, indent=2) + '\n')
print(request_id)
PY
```

Keep the request ID in the task checkpoint available to the admin as well, then
submit the same receipt and precondition:

```sh
python3 /etc/opencode/coding/client.py rollout \
  /workspace/handoff-receipts/opencode-coding.json \
  --target opencode-coding \
  --authorization opencode-coding-iteration \
  --expected-image "$EXPECTED_IMAGE"
python3 /etc/opencode/coding/client.py status <request-id>
```

The durable broker and trusted executor run independently of the coding pod.
Its restart does not erase the journal or imply a failed rollout. Resume status
tracking with the saved ID from a new coding session after it becomes available,
or have the admin inspect the authenticated broker status. The admin performs
the decisive verification outside the restarting coding pod; a coding session
disconnect or reconnect is not deployment evidence. If submit times out, query
the checkpointed ID before considering another submission or any write retry.

Identical payloads have identical request IDs and return the existing row; an
active request, including `needs-inspection`, blocks a different request for
that target. Expired or unauthorized requests are rejected. There is no coding
client operation to clear a failed/ambiguous execution.

### Image-edit and verification scope

For `opencode-coding`, the sole editable resource is
`kubernetes/apps/coding/opencode-coding/app/helmrelease.yaml`, controller
`spec.values.controllers.opencode-coding`. The shared image anchor covers the
`configure-paseo` init container and runtime `main` and `paseo` containers. The
executor changes only the authorized image `repository`/`tag` semantically and
preserves the shared-image relationship and all non-image settings;
`install-buildctl` retains its separately pinned BuildKit image. This is not
permission to edit credentials,
commands, volumes, networking or the admin HelmRelease.

Success requires current-image preconditions for both live HelmRelease and
Deployment, reconciliation to the exact published Flux revision, HelmRelease
Ready with its current generation observed, and the requested digest for **all**
selected init/runtime images, not just the first runtime container. After the
coding pod is ready, the admin port-forwards 4096 and uses trusted `urllib` to
authenticate `/api/info` with the exact coding Secret
`coding/opencode-coding-server` key `server-password`. The password and auth
header stay in admin process memory, never logs, shell arguments, receipts or
the broker. This does not use or reveal the admin OpenCode password to coding.

### Retained preview target

To use `coding-preview`, build a prepared preview context with
`--repository preview`, then submit that receipt with `--target coding-preview`,
`--authorization coding-preview-iteration` and the preview's exact current raw
`--expected-image`. This target remains distinct from actual OpenCode rollout.

The preview is one container with no mounted secrets, service-account token or
writable root filesystem, running nonroot with ingress and egress denied. Its
pull secret is used by kubelet, not mounted in the application. The fixed
Deployment command uses `/bin/busybox httpd` on port 8080 serving `/tmp`; the
candidate must retain `/bin/busybox` and provide `/tmp/index.html` so `/` returns
a successful response without runtime writes. The trusted admin smoke check
uses its own Python `urllib` through `kubectl port-forward` to pod port 8080,
not an HTTP client supplied by the candidate. There is no candidate `wget`
requirement. The handoff changes only the image, not command, security context,
networking or credentials.

## Trusted execution and outcomes

The dispatcher revalidates policy, uses deterministic session/message IDs and
checks delivery before sending its fixed prompt. It passes only the request ID
to `python3 /etc/opencode/handoff/admin.py`; repository text, receipt fields and
image contents are never incorporated as free-form execution instructions.
It connects to `http://opencode-main.llm.svc.cluster.local:4096`; session model
references use `Model.Ref` fields `providerID` and `id`, not `modelID`. This
admin-password-authenticated HTTP connection also relies on trusted cluster
transport; its URL is not a coding-accessible general administration gateway.
The dispatcher remains privileged because it holds the admin API password;
its separate deployment, fixed protocol and narrow network routes are part of
the trust boundary, not proof of an unprivileged router.

The mounted admin helper:

1. Revalidates the receipt against its own policy and claims the request under
   a per-target filesystem lock.
2. Confirms the requested digest by authenticated registry HEAD/readback.
3. Uses `jj git clone --colocate` to create a request-private repository and jj
   store under `/workspace/worktrees/rollout-<request-id>`, based on remote main.
   It does not share the admin checkout's store or main bookmark.
4. Checks the target-specific manifest identity and current-image preconditions.
   Preview permits its single Deployment image; the coding host permits only
   the HelmRelease shared image's repository/tag, with live HelmRelease and
   Deployment checks and no change to `install-buildctl`.
5. Runs the full `scripts/flate.sh test`, renders the target, performs server
   dry-run/diff, and rejects changes outside the authorized manifest. Validation
   and publication use exactly the same tree in that request-private repository;
   there is no separate overlay validation clone.
6. Verifies upstream has not moved, describes the change, publishes `main`
   through that private repository's jj bookmark and reconciles the configured
   Flux Kustomization with source. No shared main bookmark is moved.
7. Requires the exact published Flux revision, a Ready rollout, the selected
   pod's required init/runtime digests, and the configured HTTP smoke check using
   trusted admin `urllib` over `kubectl port-forward`. For the coding host this
   also requires current-generation HelmRelease Ready and authenticated
   `/api/info` on 4096; preview checks `/` on 8080. Only then records `succeeded`
   with revision/image/log evidence.

The journal normally advances `queued -> dispatching -> dispatched -> running
-> succeeded`; the admin can claim directly from `dispatching` if delivery and
execution overlap. Claimed execution failures become sticky `needs-inspection`.
Invalid queued grants are marked `failed`. If a temporary grant expires or any
grant is revoked
after delivery has begun (`dispatching` or `dispatched`), the request becomes
`needs-inspection` instead: its target stays blocked, but unrelated queue entries
can proceed. Policy invalidation is not evidence that execution never started.
If a crash or journal outage prevents recording the outcome, `running` or a
delivery state may remain: absence of success is not proof no write happened.
Do not automatically replay publication, reconciliation or writes. Inspect
remote `main`, Flux revision, live image and durable logs first. Deterministic
delivery IDs and a lock do not establish distributed exactly-once execution.

Only an explicit administrator inspection can resolve `needs-inspection`. Using
the broker admin credential, POST `/admin/requests/<request-id>` with this typed
body (choose `failed` or `succeeded` based on observed evidence):

```json
{
  "expected": "needs-inspection",
  "status": "failed",
  "result": {
    "inspection_evidence": "<nonblank account of observed remote main, Flux revision, live image and write outcome>"
  }
}
```

The broker requires nonblank `result.inspection_evidence`; neither coding nor
an automatic timeout/retry resolves the request. Record what actually happened
before releasing the target, including any ambiguous publication or rollout.
Administrative resolution records an inspected outcome; it does not replay a
write or independently prove deployment success.

The broker retains `/state/requests.sqlite3` on the 1Gi
`opencode-handoff-journal` PVC (pruning disabled) and rejects new rows once the
journal reaches 10,000 entries. Trusted logs and rendered manifests are under
`/workspace/handoff-results/<request-id>.log` and `.yaml`. Preserve them before
manual recovery/retention work; durable PVC storage is not a tested backup or
an externally fenced failover protocol.

## Provisioning and acceptance

Administrators provision `registry-template/CODING_PASSWORD` with a matching
`coding` bcrypt entry in `HTPASSWD`, and separate
`opencode-handoff/CODING_TOKEN` and `ADMIN_TOKEN` values. External Secrets projects
only the required scopes into coding, broker, dispatcher and admin. Automated
vault work must use the assigned `op-headless` service account; never give
coding a vault identity to repair provisioning. cert-manager provisions build
transport certificates. Source and policy are mounted from ConfigMaps rather
than trusted from a coding checkout.

Before reporting deployment success, record actual evidence for authenticated
build/status, denied admin/API/gateway access from coding, registry cross-prefix
write/delete denials, revocation/target/precondition rejection and optional
temporary-grant expiry enforcement, successful
digest publication, full validation, exact Flux revision/pod digest and HTTP
smoke. For actual coding-host rollout, also record HelmRelease observedGeneration
and Ready, all selected init/runtime digests, authenticated `/api/info`, and
status tracking after the coding pod restarts. Preview success alone does not
prove an OpenCode rollout. Exercise interruption/duplicate submission without
blindly retrying writes. The user-approved real build-and-roll end-to-end test
must supply its own observed evidence; no such live acceptance is claimed by
this document. Static tests and renders alone do not establish these results.
