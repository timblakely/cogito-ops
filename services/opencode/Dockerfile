
ARG OPENCODE_IMAGE=ghcr.io/anomalyco/opencode:2.4.1@sha256:3759026602e055d93cc357dbc59a4d5c8120a4323f99573de130ba3c59fc2d52
FROM ghcr.io/jdx/mise@sha256:6115f8d37719375ccd8aa0003884384182e15695dac762649586cc41754ad2a0 AS mise
FROM ${OPENCODE_IMAGE}

USER root

COPY packages.txt /tmp/packages.txt
RUN xargs apk add --no-cache < /tmp/packages.txt \
    && apk info -vv > /opt/opencode-apk-packages.txt \
    && rm /tmp/packages.txt
ARG CMAKE_VERSION=4.2.3-r0
ARG NINJA_VERSION=1.13.2-r1
RUN apk add --no-cache cmake="${CMAKE_VERSION}" ninja-build="${NINJA_VERSION}" \
    ninja-is-really-ninja="${NINJA_VERSION}"

COPY --from=mise /usr/local/bin/mise /usr/local/bin/mise

ARG KUBECTL_VERSION=1.34.2
RUN curl --fail --silent --show-error --location \
      "https://dl.k8s.io/release/v${KUBECTL_VERSION}/bin/linux/amd64/kubectl" -o /tmp/kubectl \
    && curl --fail --silent --show-error --location \
      "https://dl.k8s.io/release/v${KUBECTL_VERSION}/bin/linux/amd64/kubectl.sha256" -o /tmp/kubectl.sha256 \
    && printf '%s  /tmp/kubectl\n' "$(cat /tmp/kubectl.sha256)" | sha256sum -c - \
    && install -m 0755 /tmp/kubectl /usr/local/bin/kubectl \
    && rm /tmp/kubectl /tmp/kubectl.sha256

ARG FLATE_VERSION=0.8.0
ARG FLATE_SHA256=76940fb6ff060e09a40e1a835fc9c5cd24e18fdd29e4e79382852821e0ac01c2
RUN curl --fail --silent --show-error --location \
      "https://github.com/home-operations/flate/releases/download/v${FLATE_VERSION}/flate_${FLATE_VERSION}_linux_amd64.tar.gz" -o /tmp/flate.tar.gz \
    && printf '%s  /tmp/flate.tar.gz\n' "${FLATE_SHA256}" | sha256sum -c - \
    && tar -xzf /tmp/flate.tar.gz -C /usr/local/bin flate \
    && rm /tmp/flate.tar.gz

ARG TALOS_VERSION=1.14.4
ARG TALOSCTL_SHA256=0a69e3f9b682c5cd844b78dae305f6056ceb86c5fcc6913dcea78c527ed97cee
RUN curl --fail --silent --show-error --location \
      "https://github.com/siderolabs/talos/releases/download/v${TALOS_VERSION}/talosctl-linux-amd64" -o /tmp/talosctl \
    && printf '%s  /tmp/talosctl\n' "${TALOSCTL_SHA256}" | sha256sum -c - \
    && install -m 0755 /tmp/talosctl /usr/local/bin/talosctl \
    && rm /tmp/talosctl

ARG TALHELPER_VERSION=3.0.38
ARG TALHELPER_SHA256=4e7403dbcf9ad572eefd916ead7f567e4429c6a1bb2d189cb299ca80125d1c2b
RUN curl --fail --silent --show-error --location \
      "https://github.com/budimanjojo/talhelper/releases/download/v${TALHELPER_VERSION}/talhelper_linux_amd64.tar.gz" -o /tmp/talhelper.tar.gz \
    && printf '%s  /tmp/talhelper.tar.gz\n' "${TALHELPER_SHA256}" | sha256sum -c - \
    && tar -xzf /tmp/talhelper.tar.gz -C /usr/local/bin talhelper \
    && chmod 0755 /usr/local/bin/talhelper \
    && rm /tmp/talhelper.tar.gz

ARG OP_VERSION=2.42.0
ARG OP_SHA256=261fe3844a43e7e83a3d85e8a9f36411729436a1d3add1dc7dd46cbbceebe9e5
RUN curl --fail --silent --show-error --location \
      "https://cache.agilebits.com/dist/1P/op2/pkg/v${OP_VERSION}/op_linux_amd64_v${OP_VERSION}.zip" -o /tmp/op.zip \
    && printf '%s  /tmp/op.zip\n' "${OP_SHA256}" | sha256sum -c - \
    && unzip -qq /tmp/op.zip op -d /tmp \
    && install -m 0755 /tmp/op /usr/local/bin/op \
    && rm -f /tmp/op /tmp/op.zip

COPY op-headless /usr/local/bin/op-headless
RUN chmod 0755 /usr/local/bin/op-headless

ARG AGY_VERSION=1.5.25
ARG AGY_BUILD=4542227695927296
ARG AGY_SHA512=2b61481376d21aae1bd1f940b23b10a84aa7c123e7fd6c07983b9de1899969eabdc1a19a480d4aa94a30eed02ab7f4a6eefae5922c67f486aea93fb8b5f8820a
RUN curl --fail --silent --show-error --location \
      "https://storage.googleapis.com/antigravity-public/antigravity-cli/${AGY_VERSION}-${AGY_BUILD}/linux-x64-musl/cli_linux_x64_musl.tar.gz" -o /tmp/agy.tar.gz \
    && printf '%s  /tmp/agy.tar.gz\n' "${AGY_SHA512}" | sha512sum -c - \
    && tar -xzf /tmp/agy.tar.gz -C /tmp antigravity \
    && install -m 0755 /tmp/antigravity /usr/local/bin/agy \
    && rm -f /tmp/antigravity /tmp/agy.tar.gz

RUN npm install --global --omit=dev @getpaseo/cli@0.17.3 \
    && npm cache clean --force

COPY genui-package.json /opt/paseo-genui/package.json
COPY genui-package-lock.json /opt/paseo-genui/package-lock.json
COPY patch-genui.py configure-paseo.py test_genui_compat.mjs test_genui_bootstrap.py /opt/paseo-compat/
COPY test_lead_defaults.mjs test_lead_default_plugin.mjs /opt/paseo-compat/
COPY lead-defaults /opt/paseo-lead-defaults/lead-defaults
RUN npm ci --prefix /opt/paseo-genui --omit=dev --ignore-scripts --no-audit --no-fund \
    && python3 /opt/paseo-compat/patch-genui.py /opt/paseo-genui/node_modules/paseo-plugin-genui \
    && GENUI_PACKAGE_ROOT=/opt/paseo-genui/node_modules/paseo-plugin-genui \
       PASEO_AGENT_ROOT=/usr/local/lib/node_modules/@getpaseo/cli/node_modules/@getpaseo/server/dist/server/server/agent \
       node --test /opt/paseo-compat/test_genui_compat.mjs \
    && GENUI_PACKAGE_ROOT=/opt/paseo-genui/node_modules/paseo-plugin-genui \
       python3 -m unittest discover -s /opt/paseo-compat -p test_genui_bootstrap.py -v \
    && npm cache clean --force

RUN LEAD_DEFAULTS_ROOT=/opt/paseo-lead-defaults/lead-defaults \
    GENUI_PACKAGE_ROOT=/opt/paseo-genui/node_modules/paseo-plugin-genui \
    PASEO_AGENT_ROOT=/usr/local/lib/node_modules/@getpaseo/cli/node_modules/@getpaseo/server/dist/server/server/agent \
    node --test /opt/paseo-compat/test_lead_defaults.mjs /opt/paseo-compat/test_lead_default_plugin.mjs

RUN adduser -D -u 1000 -h /home/opencode opencode \
    && mkdir -p /workspace \
    && chown -R opencode:opencode /home/opencode /workspace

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

