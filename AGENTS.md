# Repository agent instructions

Use Jujutsu (`jj`) for all version-control operations in this repository. Do not
invoke Git directly for status, diffs, commits, branches, merges, or pushes.
`jj git fetch` and `jj git push` are the intended GitHub transport commands.

Before changing or publishing repository content, read and follow
[the jj workflow](.claude/skills/jj-workflow/SKILL.md). These instructions apply
to every agent, including delegated agents.

- Sync before decomposing overlapping work; preserve unrelated user changes.
- Make coherent changes with descriptive `vibe(<scope>): <outcome>` titles.
- Repair a failed deployment in the existing task change and repush it through
  jj, rather than accumulating separate retry commits.
- Push and reconcile when authorized by the task. Do not create a PR unless
  requested. Check the deployed revision and health before reporting success.

# Operator priorities and engineering style

- **Simplicity and maintainability first:** Prefer the simplest working
  solution over clever abstractions, custom frameworks, or multi-layer
  indirection.
- **Upstream over de-novo:** Prefer maintained upstream Helm charts and
  container images over custom code, forks, sidecars, or bespoke wrappers.
  Before inventing a pattern, check `onedr0p/home-ops` and
  `aclerici38/home-ops` for established home-ops prior art.
- **Tie-breaker (`onedr0p` vs. `aclerici38`):** When those two repos differ,
  choose less churn and higher maintainability. **Exception:** For UniFi,
  Ubiquiti, VLANs, and cluster networking, mirror `onedr0p/home-ops` 1:1.
- **Pragmatic DRY:** Reuse shared components (`app-template`, `kopiur`, `cnpg`,
  `external-secret`) when they genuinely reduce boilerplate; do not force rigid
  Kustomize patch gymnastics when a simpler manifest is easier to maintain.
- **GSD over ceremony (not mission-critical):** Do not introduce unsolicited
  soak periods, time-delayed dual-running migrations, one-off preflight/smoke
  Job manifests, canary pipelines, or benchmark harnesses. Validate offline
  with Flate (`scripts/flate.sh test` — never `flux-local`), push, reconcile,
  confirm pods come up Ready, and move on.
- **Crown jewel — Immich:** Personal photos, videos, and DB metadata in
  `home-infra/immich` (including its CNPG backups stored in `storage/garage`)
  are the only irreplaceable data in this cluster (ML/embedding data is
  expendable). Always verify backups and take explicit care before any
  destructive storage or database change touching Immich or `storage/garage`.
- **Custom image builds (40 Mbit WAN constraint):** Prefer upstream images or
  GitHub Actions runners (zero workstation WAN upload) over custom local builds.
  Use in-cluster BuildKit → LAN Zot (`registry.${DOMAIN_NAME}`) only under
  specific circumstances where a large custom image genuinely must be built
  locally. Never upload images from a workstation over WAN or deploy `:latest`.
- **Clean retirement:** When retiring a workload, lane, or service, remove its
  manifests, PVCs, Jobs, workflows, empty directories, and helper scripts in
  the same change.

# Zero comments by default

Write **zero comments** in source code, scripts, and Kubernetes/Talos YAML by
default. Do not narrate what code or YAML does, do not add section-divider
banners, do not record change history or reasoning inline, and do not restate
field names or defaults.

- **Sole prose exception:** When something is genuinely opaque and unintuitive
  (a hardware quirk, kernel/upstream bug workaround, or non-obvious invariant),
  write **1–2 terse lines**, and prefer linking to a Markdown doc for longer
  exposition when warranted (the link line does not count toward the 1–2 line
  limit).
- **Keep external references in sync:** Whenever code or YAML couples to an
  external doc or another file, bracket the coupled block with
  `# LINT.IfChange` and `# LINT.ThenChange(<repo-relative-path>)` so agents and
  CI update every linked location in the same change.
- **Allowed tool directives (not prose):** `# yaml-language-server: $schema=...`,
  `# renovate: ...`, `# LINT.IfChange`, `# LINT.ThenChange(...)`,
  `# shellcheck disable=...`, `# type: ignore`, `# nolint`, license headers,
  and generated-file banners.
- **Do not trade comment spam for README spam:** Do not create per-subdirectory
  `README.md` files to relocate deleted comments. At most one concise
  `<app>/README.md` (or a file under `plans/`) should exist, and only when
  non-obvious operational context is genuinely needed.

# Repository layout and safety invariants

- `kubernetes/` — Flux GitOps manifests and reusable components. Read
  [kubernetes/AGENTS.md](kubernetes/AGENTS.md) (and
  [kubernetes/components/AGENTS.md](kubernetes/components/AGENTS.md) /
  [kubernetes/apps/llm/AGENTS.md](kubernetes/apps/llm/AGENTS.md)) before
  editing manifests.
- `services/` — All custom Dockerfiles, patches, and container test harnesses
  (no new top-level `docker/`, `patches/`, or code directories). Read
  [services/AGENTS.md](services/AGENTS.md).
- `talos/` — Talos machine configs and schematics. Read
  [talos/AGENTS.md](talos/AGENTS.md). **Never shut down `iggy` or use Talos
  `powercycle` mode; restart only.**
- `plans/` — Concise Markdown design docs and benchmark summaries only. Read
  [plans/AGENTS.md](plans/AGENTS.md).
- `scripts/` — Reusable operational and validation scripts. Read
  [scripts/AGENTS.md](scripts/AGENTS.md).
- Respect GPU node taints, `gaming-interactive` priority on `amnesia`, and node
  tenancy rules in [kubernetes/NODE-TENANCY.md](kubernetes/NODE-TENANCY.md).
- Always validate Kubernetes/Flux changes with `scripts/flate.sh test` before
  publishing. Never use `flux-local`.

# Execution environments

The existing cluster OpenCode host is the trusted admin environment; the coding
host has separate state and no cluster credentials. In the admin container use
the mounted `/etc/opencode/kube/config` or standard `~/.kube/config`, not an
assumed git-ignored repository-local kubeconfig. Project tool-manager defaults
can override `KUBECONFIG`; correct that in the agent process rather than asking
the operator to run the command on a laptop. Missing admin credentials on the
coding host are an intentional trust boundary, not a reason to copy privileged
credentials into it. Laptop recovery is initiated independently by the operator.

# 1Password authentication for every agent session

All automated 1Password operations MUST use the environment's assigned service
account through `op-headless`, never a different identity or plain `op`.
On the workstation the
helper is `~/.local/bin/op-headless`; the administration image provides its own
headless helper on PATH. The container helper accepts provisioned service-account
credentials without requiring a desktop keyring: `OP_SERVICE_ACCOUNT_TOKEN`,
`OP_SERVICE_ACCOUNT_TOKEN_FILE`, or the projected
`/var/run/secrets/opencode-1password/token` (overridable with
`OP_HEADLESS_TOKEN_FILE`). That projected file is the administration host's own
service account, `op://kubernetes/opencode/COGITO-OPENCODE-ADMIN`, delivered by
`kubernetes/apps/llm/opencode/app/onepassword-identity-externalsecret.yaml` and
refreshed hourly; the vault value and the service account's own access remain
the operator's provisioning, and an unauthenticated helper still means the
credential is not available here. It is an administration credential: the
coding host has no vault identity, no such mount, and must never gain either.
It fails closed when none is available; installing
the helper does not provision a credential. On the workstation, load
`OP_SERVICE_ACCOUNT_TOKEN` from Secret Service using
`service=1password-service-account` and `account=codex`. Omit the keyring `host`
attribute: its stored value may predate a hostname change.

Do not assume a login shell or the shell snapshot sources `.bashrc` or
inherits the token. On the workstation, if the helper is absent, load the token
explicitly into the child process environment using `secret-tool lookup service
1password-service-account account codex`, then run `/usr/bin/op` with
`OP_SERVICE_ACCOUNT_TOKEN` set and `OP_BIOMETRIC_UNLOCK_ENABLED=false`.
Never print the token, put it in command arguments, store it in a repository,
or turn on shell tracing while handling credentials.

NEVER fall back to desktop, biometric, personal-account, or interactive
1Password authentication for automation. If the service account is missing or
lacks access, stop the credential-dependent operation and report the exact
missing access. Do not retry with plain `op`, `op-me`, or `op signin`, and do
not create repeated approval prompts. Personal-account authentication is
allowed only when the user explicitly requests it for that operation.
