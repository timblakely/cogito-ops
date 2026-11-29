# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/llmkube/resources/manual/maya-m/setup/bootstrap.sh`

The existing stager owns downloads and NAS preservation. Never start a second downloader.

