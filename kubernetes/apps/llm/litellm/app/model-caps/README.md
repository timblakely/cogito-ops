# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/litellm/app/model-caps/test_server.py`

Do not start the HTTP server or refresh thread while importing its functions.

The caps.json scalar must stay parseable even when the comment block grows.

