# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/mod.just`

The split/dark/normal mutation recipes are retired. They suspended Flux and
overwrote the old shared service, which is unsafe with direct UUID ownership.
Serving state now changes only through Git; this command is read-only.

