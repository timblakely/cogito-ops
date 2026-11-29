# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/litellm-operator/kustomization.yaml`

ks/app only. The operator is the CRDs plus one controller Deployment; the
LiteLLM custom resources it reconciles live in the litellm app alongside
the proxy they configure, not here, so there is no resources/ half.

