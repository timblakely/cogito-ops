# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `services/opencode/build/build.sh`

A privileged OCI worker otherwise creates host-root /buildkit cgroups and
moves its daemon to /init, bypassing the Pod's CPU/memory limits on Talos.

Set this at daemon level: putting the Pod UID in a frontend cgroup-parent
option changes RUN cache keys and defeats cache reuse after Pod replacement.

