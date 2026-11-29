# Cogito child image for the OpenCode coding agent.
#
# The upstream image (ghcr.io/anomalyco/opencode) is Alpine + the single
# `opencode` binary + ripgrep, and runs as root. Two gaps make it unusable as a
# long-lived cluster service rather than a one-off `docker run`:
#
#   * No git. Filesystem snapshots — the mechanism behind /undo and /redo —
#     require a Git worktree: upstream states plainly that outside a repository
#     "it cannot restore files". A coding agent that cannot inspect, commit or
#     diff a repository is also not doing its job.
#   * No non-root user. Every cogito workload runs with runAsNonRoot and a
#     read-only-ish root filesystem; upstream has no user at all, so the UID
#     has no HOME and no writable owner for the config/state/session volume.
#
# The same image also backs the Paseo sidecar: the pod's second container
# runs `paseo daemon run` with this image, the same HOME volume and the same
# /workspace, pointing at `opencode serve` over localhost. That needs Node,
# the pinned @getpaseo/cli, and the v2 bridge plugin OpenCode loads, so this
# image ships all three.
#
# So: keep the pinned upstream binary exactly as published, add the tooling an
# agent needs, and create the uid 1000 user the HelmRelease runs as.
#
# The base is pinned by its amd64 digest (the same digest convention the rest of
# this repo uses for cluster images). Base updates are explicit; OS packages
# and npm transitive dependencies can still change between clean rebuilds.

ARG OPENCODE_IMAGE=ghcr.io/anomalyco/opencode:2.4.1@sha256:3759026602e055d93cc357dbc59a4d5c8120a4323f99573de130ba3c59fc2d52
# Static musl binary, mise 2026.11.13 (linux/amd64).
FROM ghcr.io/jdx/mise@sha256:6115f8d37719375ccd8aa0003884384182e15695dac762649586cc41754ad2a0 AS mise
FROM ${OPENCODE_IMAGE}

USER root

# Keep OS dependencies in the image; per-project versions can use mise under
# the writable HOME. coreutils also fixes Paseo's env -S launcher on Alpine.
COPY packages.txt /tmp/packages.txt
RUN xargs apk add --no-cache < /tmp/packages.txt \
    && apk info -vv > /opt/opencode-apk-packages.txt \
    && rm /tmp/packages.txt
COPY --from=mise /usr/local/bin/mise /usr/local/bin/mise

# Alpine's kubectl is newer than the cluster's supported client skew. Download
# the matching minor explicitly and verify against upstream's checksum.
ARG KUBECTL_VERSION=1.34.2
RUN curl --fail --silent --show-error --location \
      "https://dl.k8s.io/release/v${KUBECTL_VERSION}/bin/linux/amd64/kubectl" -o /tmp/kubectl \
    && curl --fail --silent --show-error --location \
      "https://dl.k8s.io/release/v${KUBECTL_VERSION}/bin/linux/amd64/kubectl.sha256" -o /tmp/kubectl.sha256 \
    && printf '%s  /tmp/kubectl\n' "$(cat /tmp/kubectl.sha256)" | sha256sum -c - \
    && install -m 0755 /tmp/kubectl /usr/local/bin/kubectl \
    && rm /tmp/kubectl /tmp/kubectl.sha256

# Keep offline Flux rendering identical to the workstation and CI version.
ARG FLATE_VERSION=0.8.0
ARG FLATE_SHA256=76940fb6ff060e09a40e1a835fc9c5cd24e18fdd29e4e79382852821e0ac01c2
RUN curl --fail --silent --show-error --location \
      "https://github.com/home-operations/flate/releases/download/v${FLATE_VERSION}/flate_${FLATE_VERSION}_linux_amd64.tar.gz" -o /tmp/flate.tar.gz \
    && printf '%s  /tmp/flate.tar.gz\n' "${FLATE_SHA256}" | sha256sum -c - \
    && tar -xzf /tmp/flate.tar.gz -C /usr/local/bin flate \
    && rm /tmp/flate.tar.gz

# Talos administration. talosctl's client must match the cluster's Talos
# minor version (the API rejects a skewed client); the cluster runs v1.14.4.
# Checksum from the release's own sha256sum.txt, same verification pattern
# as kubectl above.
ARG TALOS_VERSION=1.14.4
ARG TALOSCTL_SHA256=0a69e3f9b682c5cd844b78dae305f6056ceb86c5fcc6913dcea78c527ed97cee
RUN curl --fail --silent --show-error --location \
      "https://github.com/siderolabs/talos/releases/download/v${TALOS_VERSION}/talosctl-linux-amd64" -o /tmp/talosctl \
    && printf '%s  /tmp/talosctl\n' "${TALOSCTL_SHA256}" | sha256sum -c - \
    && install -m 0755 /tmp/talosctl /usr/local/bin/talosctl \
    && rm /tmp/talosctl

# talhelper renders the repository's talos/ machine configs; pinned to the
# same version aqua uses on the workstation (.mise.toml).
ARG TALHELPER_VERSION=3.0.38
ARG TALHELPER_SHA256=4e7403dbcf9ad572eefd916ead7f567e4429c6a1bb2d189cb299ca80125d1c2b
RUN curl --fail --silent --show-error --location \
      "https://github.com/budimanjojo/talhelper/releases/download/v${TALHELPER_VERSION}/talhelper_linux_amd64.tar.gz" -o /tmp/talhelper.tar.gz \
    && printf '%s  /tmp/talhelper.tar.gz\n' "${TALHELPER_SHA256}" | sha256sum -c - \
    && tar -xzf /tmp/talhelper.tar.gz -C /usr/local/bin talhelper \
    && chmod 0755 /usr/local/bin/talhelper \
    && rm /tmp/talhelper.tar.gz

# 1Password CLI: no Alpine package exists, so take the vendor CDN zip and
# verify it before unpacking. The headless wrapper below enforces the
# AGENTS.md service-account contract; no credentials are baked in.
ARG OP_VERSION=2.42.0
ARG OP_SHA256=261fe3844a43e7e83a3d85e8a9f36411729436a1d3add1dc7dd46cbbceebe9e5
RUN curl --fail --silent --show-error --location \
      "https://cache.agilebits.com/dist/1P/op2/pkg/v${OP_VERSION}/op_linux_amd64_v${OP_VERSION}.zip" -o /tmp/op.zip \
    && printf '%s  /tmp/op.zip\n' "${OP_SHA256}" | sha256sum -c - \
    && unzip -qq /tmp/op.zip op -d /tmp \
    && install -m 0755 /tmp/op /usr/local/bin/op \
    && rm -f /tmp/op /tmp/op.zip

# Shared container/laptop 1Password wrapper (see recovery/README.md for the
# token-source order). Installing it image-side keeps the shared HOME claim
# free of tool scripts.
COPY op-headless /usr/local/bin/op-headless
RUN chmod 0755 /usr/local/bin/op-headless

RUN npm install --global --omit=dev @getpaseo/cli@0.17.3 \
    && npm cache clean --force

# GenUI is immutable image content, not a package patched on the home claim.
# Unexpected upstream changes must fail compatibility checks before publication.
COPY genui-package.json /opt/paseo-genui/package.json
COPY genui-package-lock.json /opt/paseo-genui/package-lock.json
COPY patch-genui.py configure-paseo.py test_genui_compat.mjs test_genui_bootstrap.py /opt/paseo-compat/
RUN npm ci --prefix /opt/paseo-genui --omit=dev --ignore-scripts --no-audit --no-fund \
    && python3 /opt/paseo-compat/patch-genui.py /opt/paseo-genui/node_modules/paseo-plugin-genui \
    && GENUI_PACKAGE_ROOT=/opt/paseo-genui/node_modules/paseo-plugin-genui \
       PASEO_AGENT_ROOT=/usr/local/lib/node_modules/@getpaseo/cli/node_modules/@getpaseo/server/dist/server/server/agent \
       node --test /opt/paseo-compat/test_genui_compat.mjs \
    && GENUI_PACKAGE_ROOT=/opt/paseo-genui/node_modules/paseo-plugin-genui \
       python3 -m unittest discover -s /opt/paseo-compat -p test_genui_bootstrap.py -v \
    && npm cache clean --force

# uid/gid 1000 is what the HelmRelease pod securityContext runs as; the PVCs
# mounted over /home/opencode and /workspace are chowned by fsGroup.
RUN adduser -D -u 1000 -h /home/opencode opencode \
    && mkdir -p /workspace \
    && chown -R opencode:opencode /home/opencode /workspace

# The OpenCode v2 bridge plugin, generated at build time by the installed
# server package's own materializeOpenCodeV2Plugin() — never a copy of
# developer-laptop files. The pod's initContainer seeds /opt/paseo-bridge
# into the OpenCode plugins directory on the shared HOME volume, where
# `opencode serve` loads it.
COPY materialize-bridge.mjs /tmp/materialize-bridge.mjs
RUN node /tmp/materialize-bridge.mjs "$(npm root -g)/@getpaseo/cli" /opt/paseo-bridge \
    && rm /tmp/materialize-bridge.mjs \
    && chown -R opencode:opencode /opt/paseo-bridge

COPY smoke.sh /usr/local/bin/opencode-image-check
RUN chmod 0755 /usr/local/bin/opencode-image-check

USER 1000
ENV HOME=/home/opencode
WORKDIR /workspace
RUN opencode-image-check

# Entrypoint is inherited from upstream (`opencode`); the HelmRelease supplies
# the `serve --hostname ... --port ...` arguments, and the Paseo sidecar
# overrides the command with `paseo daemon run`.
