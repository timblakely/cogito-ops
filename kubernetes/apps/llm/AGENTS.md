# LLM namespace conventions

- **Node tenancy and priority:** Follow
  [kubernetes/NODE-TENANCY.md](../../NODE-TENANCY.md):
  - `iggy` and `deleuze` carry `workload.cogito/dedicated=ml:NoSchedule`.
  - `amnesia` carries `workload.cogito/dedicated=gaming-ml:NoSchedule`; never
    preempt `gaming-interactive` (`20000`).
  - Never add namespace-wide tolerations.
- **Clean lane lifecycle:** When retiring or swapping an inference lane, delete
  its `InferenceService`, `Model`, retired PVCs, and one-off staging Jobs in
  the same change. Do not commit one-off preflight/smoke Jobs, `modes/`
  scratchpads, or embedded build trees under `llmkube/resources/`.
- **GSD on model changes:** Do not create paired benchmark harnesses or commit
  raw benchmark dumps unless explicitly requested.
- **MANDATORY — model changes must update live LiteLLM key scopes:** Whenever a
  model is added, renamed, or removed in LiteLLM, OpenCode, or Paseo, update
  every corresponding `LiteLLMVirtualKey.spec.models` **and** its already-issued
  live key; editing the CR alone is not enough. OpenCode/Paseo `opencode` and
  `opencode-worker` share `litellm-key-opencode` (`role-opencode`); the coding
  host uses `litellm-key-opencode-coding` (`role-opencode-coding`). Subscription
  routes use `litellm-key-opencode-subscription` (`role-opencode-subscription`)
  and `litellm-key-opencode-coding-subscription`
  (`role-opencode-coding-subscription`).
  - For an issued key, use `PROXY_MASTER_KEY` from `litellm-secrets` and the key
    Secret's `api-key` without printing them: `GET /key/list?page=1&size=100`,
    find the alias via `GET /key/info?key=<handle>`, then `POST /key/update`
    with that handle and the complete desired `models` list.
  - Verify the live scope with `/key/info` and `/v1/models` using the consumer
    key (plus a completion when practical); never expose secrets in commands,
    logs, or commits.
- **Required validation:** Run `scripts/flate.sh test` and
  `scripts/validate-llm-catalogue.py` before pushing changes to `litellm` or
  `llmkube`.
