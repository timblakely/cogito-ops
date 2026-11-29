# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/open-webui/kustomization.yaml`

The proxy issues this app's API key, so the Secret it reads does not exist
until the litellm Kustomization has reconciled and the operator has called
the admin API. Without this the pod starts, fails to find the Secret, and
sits in CreateContainerConfigError until a later retry happens to win.

