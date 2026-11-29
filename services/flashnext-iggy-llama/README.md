# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `services/flashnext-iggy-llama/build.sh`

The planner loads metadata and reserves a graph with no_alloc; it does not
load model weights or run a second inference server.

