# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `scripts/llm/build_llm_serving_dashboard.py`

returns data on its own. Never reuse a refId inside one panel.

