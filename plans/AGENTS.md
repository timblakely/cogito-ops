# Plans and documentation conventions

- **Concise Markdown only:** Store active design docs and short benchmark
  summaries here. Never commit raw pod JSONs, container/runtime logs, `.jsonl`
  traces, HTML bundles, or throwaway `.py` benchmark scripts — offload raw run
  artifacts to NAS deep storage instead.
- **Archive lifecycle:** Follow [plans/archive/README.md](archive/README.md) —
  move executed or superseded plans into `plans/archive/` with a dated
  supersession banner at the top rather than leaving stale living plans.
- **External references:** When a plan documents a live manifest or script
  invariant, pair it with `# LINT.IfChange` / `# LINT.ThenChange(...)` so docs
  do not silently drift.
