# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/dreamcast/session-config/app/testball.yaml`

Must match steam.yaml: a game pod only reclaims Amnesia's GPU from
the inference lane by outscoring it (gaming-interactive 20000 vs the
lane's llmkube-low 1000). Test Ball's pod template had no priority
class at all - value 0, below every inference lane - so launching
Test Ball could never preempt a running server.

