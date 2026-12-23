# Tool-request inbox (coding side)

This pod cannot install tooling itself. It asks for it, and an administration
session makes the change through the normal repository path. Everything here is
available without any administration credential.

## Submit and read

```shell
python3 /etc/opencode/inbox/client.py submit \
  --catalog-id jq --version 1.7.1 \
  --purpose 'Parse JSON build metadata in the CI gate.'
```

```json
{"request_id": 2, "status": "submitted", "deduplicated": false}
```

```shell
python3 /etc/opencode/inbox/client.py status 2
```

The client is the supported path because it keeps the identity out of command
arguments, output, and logs.

## Endpoint

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/requests` | submit one catalog request |
| `GET` | `/v1/requests/<id>` | read your own request back |
| `GET` | `/healthz` | liveness, no identity needed |

Base URL `http://inbox.inbox.svc.cluster.local:8443`, plain HTTP inside the
cluster, no TLS and no DNS alternative. Identity is the projected file
`/var/run/secrets/inbox/token`, sent as `Authorization: Bearer <token>`; it is
scoped to this inbox only and rotates every hour, so read it per call rather
than caching it. Two non-secret overrides exist: `INBOX_URL` and
`INBOX_TOKEN_FILE`.

If you hand-roll a call, keep the token out of process arguments — read it from
the file into a curl config on a file descriptor rather than pasting it into
`--header`. Redirects are refused: a `3xx` is a failure, not a hop.

## What you may ask for

Exactly three fields, and nothing else: `catalog_id`, `version`, `purpose`.
`catalog_id` is a lowercase slug, `version` is a pinned version, `purpose` is
one line of up to 280 printable characters. Anything wider — a script, a
callback, an approval, a requester name — is rejected with `422`.

Only entries in the approved catalog can ever be released. The mounted catalog is
`/etc/opencode/inbox/approved-sources.json` (repository source:
`services/inbox/catalog/approved-sources.json`). Off-catalog requests are held
for operator escalation; check the mounted catalog first and cite the same `id`
and `version`. `purpose` is quoted to the
evaluator and never reaches an administration session, so keep it factual.

## Reading the answer

| `status` | Meaning |
| --- | --- |
| `submitted` | queued for the gate |
| `eligible` | policy passed, waiting on the evaluator |
| `released` | policy and evaluator both agreed; an administration session will act |
| `dispatched` | that session has been launched |
| `done` | the change went through the repository path |
| `policy-deny` / `evaluator-deny` | refused; `reason_code` says which rule |
| `operator-held` / `expired-hold` | stopped for a human, nothing will run |

A hold is not a failure to retry around: resubmitting the same three fields
returns the same `request_id` with `"deduplicated": true`. Only a genuinely
different request (different slug, version, or purpose) creates a new row.
The endpoint admits six submissions a minute with a burst of three; `429`
means stop and read the status instead of trying again.

## What this is not

There is no administration session, gateway, or shell to reach from this pod,
and no leader to address: you submit, and the inbox launcher decides whether an
administration session acts. If you find yourself looking for one, that is the
signal to write the request instead.
