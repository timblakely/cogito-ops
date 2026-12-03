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
- **Required validation:** Run `scripts/flate.sh test` and
  `scripts/validate-llm-catalogue.py` before pushing changes to `litellm` or
  `llmkube`.
