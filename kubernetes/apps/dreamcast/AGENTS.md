# Dreamcast / Wolf manifest conventions

- **nvcodec before vulkan (mandatory):** Wolf on `amnesia` (RTX 5070 Ti) MUST
  prioritize `nvcodec` ahead of `vulkan` in `/mnt/data/wolf/cfg/config.toml`.
  Wolf v2026.12 otherwise selects `vulkanh265enc` with empty `video_params`,
  producing `waylanddisplaysrc … ! , width=…` GStreamer syntax errors, no video,
  and no `wayland-1` socket. The reorder lives in
  `session-config/app/wolf-entrypoint.yaml`; see README §6 and §12.
- **Fresh App PVC:** `config.toml` does not exist until Wolf's first boot. The
  entrypoint must pre-generate it (create the `cfg` directory and set
  `WOLF_CFG_FILE` to the same path) BEFORE the Python `nvcodec > vulkan` reorder;
  otherwise the reorder is a no-op and the first Session fails. The alternative
  is to bounce the first Session once `config.toml` has been written.
- **envsubst-safe shell:** the `session-config` Kustomization runs Flux envsubst
  over rendered objects, so write shell variables as `$${name}`, never
  `${name}` (README §3).
