# Recovery-track headless administration

Small, honest tooling for running the OpenCode admin host without a laptop
in the loop. Nothing here installs software, mutates the cluster, pairs
hosts, or automates failover. The recovery laptop is operator-provisioned
and deliberately unreachable from the cluster when the cluster is down;
these tools report what this host can actually do right now.

## Contents

| File | Runs on | Purpose |
| --- | --- | --- |
| `op-headless` | container + laptop | AGENTS.md service-account wrapper around the pinned `op` CLI; fail-closed, never interactive |
| `recovery-checkpoint.sh` | container | read-only PASS/WARN/FAIL inventory + one append-only JSONL journal line; `--gate` exits 1 unless everything passed |

The image installs `op-headless` at `/usr/local/bin/op-headless` (see
`../Dockerfile`). Keeping it out of `$HOME` avoids writing tool scripts onto
the shared home claim.

## `op-headless` contract (AGENTS.md synchronization point)

Service-account token sources, first non-empty wins:

1. `OP_SERVICE_ACCOUNT_TOKEN` — exported environment variable
2. `OP_SERVICE_ACCOUNT_TOKEN_FILE` — explicit file path
3. `OP_HEADLESS_TOKEN_FILE`, default `/var/run/secrets/opencode-1password/token` — projected secret file. The admin HelmRelease optionally mounts `Secret/llm/opencode-1password`; its `token` key holds the **dedicated administration service account**, and `kubernetes/apps/llm/opencode/app/onepassword-identity-externalsecret.yaml` is its only source (`op://kubernetes/opencode/COGITO-OPENCODE-ADMIN` through the existing `onepassword` ClusterSecretStore, refreshed hourly). The mount is reread per invocation and needs no restart for token rotation; the target Secret carries `reloader.stakater.com/ignore: "true"` so a refresh does not roll the running daemons. The coding deployment has no such mount and no vault identity. `onepassword-secret` in cluster-infra is 1Password Connect auth for External Secrets itself — not a service-account token, and never a substitute.
4. Laptop Secret Service keyring: `secret-tool lookup service=1password-service-account account=codex` (host attribute omitted per AGENTS.md). Requires `DBUS_SESSION_BUS_ADDRESS`, so containers never enter this branch.

`op` binary resolution, first existing: `OP_HEADLESS_OP_BIN`,
`/usr/local/bin/op` (image pin), `/usr/bin/op` (laptop), then PATH.

Guarantees, pinned by `../test_recovery_tooling.py`:

- the token reaches `op` only through the child process environment — never
  argv, never printed;
- `OP_BIOMETRIC_UNLOCK_ENABLED=false` is always set for the child;
- `op signin` is refused (exit 2);
- with no usable source or no `op` binary the helper exits 3 listing exactly
  what is missing — there is no desktop, biometric, personal-account, or
  interactive fallback, and it never installs anything.

Exit codes: `2` usage/signin refusal, `3` source or binary missing (fail
closed), otherwise `op`'s own status.

## `recovery-checkpoint.sh`

Run inside the pod:

```sh
services/opencode/recovery/recovery-checkpoint.sh          # record honestly
services/opencode/recovery/recovery-checkpoint.sh --gate   # fail closed if not ready
```

Sections: admin binaries (image pins), actual `op-headless whoami` authentication
(identity output discarded, not a token-presence or version-only check),
OpenCode server answer on loopback, Paseo loopback daemon host view
(informational — an empty registered-host list is the expected steady
state because the recovery laptop is not a cluster-connected runner),
kubeconfig presence without exporting anything, and durable-storage
writability. Journal: one JSON object per run appended to
`RECOVERY_JOURNAL` (default `$HOME/.local/state/opencode-recovery/recovery-journal.jsonl`,
on the persistent home claim). `--gate` exits non-zero while any section
FAILs, so no future automation can claim readiness this tool did not
observe. A planned handoff must cite journal entries, not conversation
memory. Deliberately absent: takeover logic, lock brokers, auto-restart,
laptop bootstrap.

## Credential provisioning

The admin host has its own 1Password service account, declared in
`kubernetes/apps/llm/opencode/app/onepassword-identity-externalsecret.yaml`:
External Secrets reads `op://kubernetes/opencode/COGITO-OPENCODE-ADMIN` through
the existing `onepassword` ClusterSecretStore and writes
`Secret/llm/opencode-1password` key `token`, which the admin deployment already
projects read-only at `/var/run/secrets/opencode-1password/token`. No token
value, and no other vault field, is in this repository.

Source delivery and account access are separate checks: the ExternalSecret must
report `Synced`, the `token` file must exist, and `op-headless whoami` must
authenticate. Verify vault access too. Before initial delivery the optional mount
is empty; an invalid or revoked token must also fail authentication without a
fallback. The credential stays admin-only: `coding` declares no ExternalSecret
for it, no mount, and no vault identity of its own.

Alternatively, provide the documented environment or file source. No account,
token value, or unknown vault item path is invented here, and Connect
authentication is not a substitute.

Talos uses the separate declarative signer in
`kubernetes/apps/llm/opencode/app/talos-client-cronjob.yaml`. External Secrets
retrieves the documented `talos/MACHINE_CA_CRT` and `MACHINE_CA_KEY` fields;
the signing CA is mounted only in the bounded signer. Daily renewal produces
a seven-day client in `Secret/llm/opencode-talos-admin`, mounted at
`~/.talos/config` by the admin deployment. A new client must authenticate to
a real Talos endpoint before replacing the existing output Secret. The coding
deployment receives neither the CA nor the client.

The image contains binaries, not credentials. Rebuild through the existing
LAN-only builder, verify the digest and fresh-pull smoke, then update image
pins when changing the toolchain. A missing service-account source remains a
real provisioning gap, not a reason to try interactive or personal login.

## Verification

From the repository root, with PyYAML 6.0.3 available:

```sh
python3 -m unittest services.opencode.test_recovery_tooling -v
python3 -m unittest services.opencode.test_onepassword_admin -v
python3 -m unittest discover -s services/opencode -p 'test_*.py' -v
shellcheck -S warning services/opencode/recovery/*.sh services/opencode/smoke.sh
```

`test_onepassword_admin.py` pins the identity wiring statically: the exact vault
reference and ClusterSecretStore, the `token` key the mount projects, the
Reloader opt-out, the unchanged optional admin mount, and the absence of any
part of this identity from `coding`. It needs no cluster and no credentials.

`test_image.py` pins the recipe checksums (talosctl 1.14.4 = cluster
version via the release `sha256sum.txt`; talhelper 3.0.38 = `.mise.toml`;
op 2.42.0 = vendor CDN zip). All tests use fake `op`/`secret-tool`/`curl`
stubs — they pass with no credentials and no network.

## `services/opencode/recovery/op-headless`

Headless 1Password CLI wrapper shared by the cluster container and the
laptop (AGENTS.md service-account contract, recovery track).

Exactly one existing service-account source may supply the token; the first
non-empty one wins, in this order:
  1. OP_SERVICE_ACCOUNT_TOKEN                      exported environment
  2. OP_SERVICE_ACCOUNT_TOKEN_FILE                 explicit file path
  3. OP_HEADLESS_TOKEN_FILE, defaulting to
     /var/run/secrets/opencode-1password/token     projected secret file
  4. laptop Secret Service keyring via
     secret-tool lookup service=1password-service-account account=codex
     (host attribute intentionally omitted per AGENTS.md; requires
     DBUS_SESSION_BUS_ADDRESS, so container sessions never hit it)

op binary resolution, first existing: OP_HEADLESS_OP_BIN,
/usr/local/bin/op (image pin), /usr/bin/op (laptop layout), then PATH `op`.

Hard rules: the token travels only in the child process environment (never
argv, never printed); biometric/desktop unlock is disabled; `op signin` is
refused. If no source supplies a token the helper fails closed with exit 3
and the exact remediation - it never falls back to interactive, desktop,
or personal-account authentication.

Exit codes: 2 usage error, 3 required source missing (fail closed),
otherwise the op CLI's own status.

Laptop path only: a Secret Service session bus plus the pinned keyring
entry. The lookup writes the secret to stdout; capture, never echo.

Token reaches op only through the child environment; OP_BIOMETRIC_UNLOCK_ENABLED
keeps desktop prompts impossible even if op behaves unexpectedly.
Use shell builtins: passing the token through `env NAME=value` would briefly
expose it in that process's argv before exec.


## `services/opencode/recovery/recovery-checkpoint.sh`

Truthful recovery checkpoint for the cluster side of the OpenCode admin
host. Run inside the OpenCode pod. It records what a future recovery or
handoff could actually rely on RIGHT NOW - binaries, credential sources,
daemons, storage - as one PASS/WARN/FAIL block plus a JSONL journal entry.

Read-only by construction: it probes versions, parses a loopback Paseo
host list, checks file presence, and writes only its own journal. It
registers/pairs nothing, restarts nothing, and performs no cluster
mutation. The laptop is operator-provisioned for recovery and is
deliberately unreachable from here when the cluster is down; this tool
does not pretend otherwise and offers no failover automation.

--gate: exit 1 unless every section passed (fail closed). Default mode
records the honest state and exits 0 even on FAIL.

Env: RECOVERY_JOURNAL  journal path, default
       $HOME/.local/state/opencode-recovery/recovery-journal.jsonl
     OPENCODE_URL      default http://127.0.0.1:4096
     PASEO_DAEMON_ENDPOINT default 127.0.0.1:6767

2. Verify authentication, not just that a token-shaped value was supplied.
Identity output is discarded: the journal records no account details.

3. The OpenCode server this pod's agent stack depends on (auth may reject
   an unauthenticated probe; any HTTP answer still proves it is serving).

4. Paseo daemon (loopback) and its runner-host view. An empty list is the
   expected steady state: the recovery laptop is operator-provisioned and
   is not a connected cluster runner. Informational only.

5. Reader identity and durable paths the journal itself relies on. The
shell tool environment does not always inherit KUBECONFIG, so probe the
documented locations instead of exporting anything here.

