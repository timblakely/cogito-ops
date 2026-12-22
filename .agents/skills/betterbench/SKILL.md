---
name: betterbench
description: Run BetterBench LLM benchmarks inside deploy/betterbench in namespace llm and summarize results with gallery links.
---

## Supported invocations

- `/betterbench <model>`: run one benchmark through `$LITELLM_ENDPOINT` (`http://litellm.llm.svc.cluster.local:4000/v1`), using the pod's `BETTERBENCH_API_KEY`.
- `/betterbench <model> --direct iggy`: use `$IGGY_ENDPOINT` (`http://muse-glimmer-15-iggy.llm.svc.cluster.local:8080/v1`).
- `/betterbench <model> --endpoint <url>`: use the explicit OpenAI-compatible `/v1` endpoint.
- `/betterbench ab <model> [extra flags]`: run `betterbench ab --endpoint-a <liteLLM-endpoint> --endpoint-b <iggy-endpoint> --model <model> [extra flags]`. Default to LiteLLM versus Iggy when endpoints are not specified.
- `/betterbench compare` or `/betterbench list`: list saved runs under `/data/runs/` and link `https://betterbench.timblakely.com`.

For different models, run `/betterbench <model-a>` and `/betterbench <model-b>` separately, then open `https://betterbench.timblakely.com/pair`.

## Safety and execution

- Confirm `deploy/betterbench` is Ready before executing anything.
- Radiance on `deleuze` uses a `one-at-a-time` exclusive group. Benchmarking a different Radiance model can evict the active agent lane `mistral-5-nano-deleuze`; confirm before switching Radiance lanes.
- Execute in namespace `llm` with `kubectl -n llm exec deploy/betterbench -- ...`. Never print `BETTERBENCH_API_KEY` or its value.
- Pass additional BetterBench CLI flags through unchanged.

## Reporting

After completion, find the new run directory under `/data/runs/`. Summarize TTFT, decode tok/s, and concurrency/prefill highlights from `results.json` or `ab.json`. Include `https://betterbench.timblakely.com/run/<slug>` and `https://betterbench.timblakely.com`.
