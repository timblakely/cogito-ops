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

Chezmoi secret templates must use the same headless helper (or inline its
source before the helper exists on a fresh restore). The LiteLLM API key must
be fetched from `op://kubernetes/litellm/LITELLM_HERMES_API_KEY` on apply and
must never be stored in the chezmoi repository, even encrypted.

# Code documentation

Do not add explanatory comments to source code. Prefer self-documenting code
(names, small functions, types). When an explanation is genuinely needed
(architecture, a tricky algorithm, a workaround, setup steps), write it in a
Markdown document instead: the nearest component `README.md`, a file under
`docs/`, or the relevant `kubernetes/apps/<app>/README.md`. Keep it updated in
the same change as the code it documents.

Accepted exceptions are directives, not prose: license headers, generated-file
banners, lint/tool directives (`eslint-disable`, `# type: ignore`, `# nolint`),
and comments inside code blocks in Markdown documents. Do not strip or migrate
pre-existing comments unless the change is explicitly about that.
