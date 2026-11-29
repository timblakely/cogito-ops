# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/llmkube/resources/runtime/qwen38-vllm-029/start.sh`

Flux creates the artifact-export Job and this workload in one apply. Wait for
the digest-pinned exporter to finish rather than racing it into CrashLoopBackOff.

These anchor-checked overlays are the exact club-3090 v0.29.0 profile set.
Every script is idempotent and refuses startup if the vLLM source has drifted.

Iggy's cards have no NVLink. Enable NCCL PCIe peer transfers only when the
driver reports every off-diagonal read path as OK; custom all-reduce stays
disabled, matching the validated profile.

