# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `docker/wolf-held-modifiers.Dockerfile`

Rebuild only Wolf's C++ binary; retain the tested compositor, GStreamer,
fake-udev, audio supervisor and runtime from Shrinedogg's pinned image.

