# Scripts conventions

- **Placement:** Put cluster operational tasks in `.justfile` / `mod.just`,
  reusable validators and CLI helpers in `scripts/`, and long-running services
  in `services/`. Do not commit one-off throwaway or benchmark scripts here.
- **Style:** Use kebab-case filenames, explicit shebangs with
  `set -euo pipefail` for shell scripts, pass `shellcheck`, and follow the root
  zero-comments-by-default rule.
- **1Password:** Always invoke `op-headless` (never plain `op`).
- **CI wiring:** Wire any new validator script into
  `.github/workflows/repo-lint.yaml` (with a unit test or `--self-test` where
  practical) so it stays green automatically.
