# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `.github/workflows/comfyui-h3-image.yaml`

The tag carries the ComfyUI pin, not just the git revision: the image is
only meaningful as "ComfyUI X + nunchaku Y", and a bare sha tag hides
which stack a pod is actually running. The immutable revision tag is
pushed too; the cluster manifest pins THAT by digest.


## `.github/workflows/opencode-image.yaml`

Images are built on kristeva and published only to LAN Zot. Hosted CI checks
the recipe; it must never build/publish a replacement image to GHCR.

