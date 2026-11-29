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
3. `OP_HEADLESS_TOKEN_FILE`, default `/var/run/secrets/opencode-1password/token` — projected secret file. The admin HelmRelease optionally mounts `Secret/llm/opencode-1password`; its `token` key must hold the existing service-account token. The mount is reread per invocation and does not require a restart for token rotation. There is no vault source for this token yet (`onepassword-secret` is 1Password Connect auth, NOT a service-account token; do not repurpose it), and this repo deliberately does not guess one.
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

Direct 1Password CLI access still needs the **existing** service-account token.
The admin HelmRelease optionally mounts `Secret/llm/opencode-1password`;
its `token` key projects read-only at
`/var/run/secrets/opencode-1password/token`. Alternatively, provide the
documented environment or file source. No account, token value, or unknown
vault item path is invented here, and Connect authentication is not a substitute.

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
python3 -m unittest discover -s services/opencode -p 'test_*.py' -v
shellcheck -S warning services/opencode/recovery/*.sh services/opencode/smoke.sh
```

`test_image.py` pins the recipe checksums (talosctl 1.14.4 = cluster
version via the release `sha256sum.txt`; talhelper 3.0.38 = `.mise.toml`;
op 2.42.0 = vendor CDN zip). All tests use fake `op`/`secret-tool`/`curl`
stubs — they pass with no credentials and no network.
