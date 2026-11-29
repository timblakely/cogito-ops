# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `services/iggy-radiance-rccl/compat.cpp`

// Radiance 0.9.3's PyTorch 2.11 links seven symbols that ROCm 7.1.1 RCCL
// does not export. The collective path does not use the six APIs below.
// Make an unexpected call fail visibly instead of silently pretending it ran.

