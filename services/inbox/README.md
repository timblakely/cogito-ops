# Tool-request inbox (`services/inbox`)

Sandbox coding sessions request catalog-pinned tooling through a restricted
inbox; nothing about an approved change is a command the sandbox can issue.

## Two processes, deliberately apart

- `INBOX_ROLE=intake` (public, least privilege): TokenReview identity (the
  namespace's one RBAC grant), schema validation, append-only submissions to
  its own intake database, status display the dispatcher mirrors in. It
  holds no evaluator key, no Paseo credential, and cannot see the
  authorization database. Full compromise of this container buys an attacker
  catalog-shaped submissions and a lying status display — never a gate
  bypass. The internal lane (`/internal/*`) accepts only the dispatcher's
  projected token (audience `inbox-internal`, verified by TokenReview), so
  intake cannot forge that lane either.
- `INBOX_ROLE=dispatcher` (privileged, unreachable from the sandbox):
  re-derives everything (canonical hash, catalog epoch, policy, evaluator
  verdict) from its own state database; holds the Paseo bearer and
  evaluator key; is the only holder of approvals, claims, sessions, and the
  append-only audit. It never serves the coding port and never calls the
  cluster API.

Flow: coding pod -> intake (`:8443`) -> dispatcher gate: deterministic
policy AND hash+epoch-bound Astra/Low approve (joint condition; either one
alone can never dispatch) -> a visible admin **Lead** task on the admin
Paseo daemon implements and verifies the change through the normal repo ->
Flux path. Holds, denials, evaluator failures, and ambiguous states create
operator escalation sessions and never execute anything. The requester's
`purpose` text never reaches any admin session; only sanitized catalog
facts do.

## Requester side

`services/opencode/inbox/` holds the sandbox-facing half: a stdlib `client.py`
(`submit`, `status`) and the `README.md` that states its contract. Both are
projected into the coding pod at `/etc/opencode/inbox/` and named in that
host's lead profile notes, so a session learns the route from its own runtime
rather than from this repository. Keep them in step with `api.py` and
`schema.py`: a route the sandbox cannot find is a route it will try to replace
with a workaround.

## Paseo contract (live-verified 2026-12-03)

`create_agent` (title 1..60, provider `opencode/cogito-sub/gpt-6.1-sol`,
labels, initialPrompt), `list_agents` with widened args for reconcile,
`get_agent_status` (`initializing|idle|running|error|closed`),
`send_agent_prompt`, and `update_agent` labels as the structured completion
channel (`inbox-completion=done|blocked:<reason>`; absent or malformed at a
terminal state holds, never completes). There is no transcript tool; prose
is never parsed for completion. The dispatcher persists launch-intent before
any remote create: a lost response reconciles by exact label match or holds
ambiguous — it never re-creates on a bounded list miss.

- Design doc: `tool-request-inbox-execution-design.md` (requester thread
  storage).
- Trust invariants live in module docstrings: joint condition, single-
  claimant claims with fencing, append-only audit, launch-intent
  reconcile-not-replay.
- `catalog/approved-sources.json` seeds the closed catalog ConfigMap; adding
  an entry is a repo change only. Digests were fetched from upstream
  (jqlang release sums, PyPI wheel digest, ripgrep release `.sha256`).

Tests: `python3 -m unittest discover -s services/inbox/tests -p 'test_*.py'`
— pure stdlib, no cluster, no network. Image builds: `services/inbox/build`.
