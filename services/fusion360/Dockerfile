# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE=ghcr.io/games-on-whales/xfce:edge@sha256:86cd31f99ba29b951e38841415004f0fcc8ecee33ecfe6f975ff786e06156887
ARG WINE_VERSION=11.18
ARG WINE_STAGING_VERSION=11.18
ARG WINETRICKS_REV=f3890f670867b5ffbc3938726db45c0f7d16c8ba

FROM ${BASE_IMAGE} AS wine-builder

ARG WINE_VERSION
ARG WINE_STAGING_VERSION
ARG WINE_BUILD_JOBS=4
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl xz-utils tar patch git python3 perl autoconf automake gettext \
      build-essential flex bison pkg-config gcc-mingw-w64 g++-mingw-w64 \
      libx11-dev libxext-dev libxrender-dev libxrandr-dev libxinerama-dev \
      libxcursor-dev libxi-dev libxcomposite-dev libxfixes-dev libxkbregistry-dev \
      libxxf86vm-dev libfreetype-dev libfontconfig1-dev libgl-dev libegl-dev \
      libvulkan-dev libgnutls28-dev libjpeg-dev libpng-dev libtiff-dev \
      libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev libasound2-dev libpulse-dev \
      libdbus-1-dev libudev-dev libusb-1.0-0-dev libkrb5-dev libpcap-dev \
    && rm -rf /var/lib/apt/lists/*

COPY patches/apply-wine-fusion.py /tmp/apply-wine-fusion.py

RUN --mount=type=cache,id=fusion360-wine-source,target=/var/cache/fusion360-wine,sharing=locked \
    set -eu; \
    wine_tar=/var/cache/fusion360-wine/wine-${WINE_VERSION}.tar.xz; \
    staging_tar=/var/cache/fusion360-wine/wine-staging-${WINE_STAGING_VERSION}.tar.gz; \
    curl -fL --retry 8 --retry-all-errors --connect-timeout 20 --speed-limit 1024 --speed-time 60 \
      "https://dl.winehq.org/wine/source/11.x/wine-${WINE_VERSION}.tar.xz" -o "$wine_tar"; \
    curl -fL --retry 8 --retry-all-errors --connect-timeout 20 --speed-limit 1024 --speed-time 60 \
      "https://github.com/wine-staging/wine-staging/archive/refs/tags/v${WINE_STAGING_VERSION}.tar.gz" -o "$staging_tar"; \
    rm -rf /src /build/wine /wine-install; \
    mkdir -p /src /build/wine /wine-install; \
    tar -C /src -xf "$wine_tar"; \
    tar -C /src -xzf "$staging_tar"; \
    python3 "/src/wine-staging-${WINE_STAGING_VERSION}/staging/patchinstall.py" --all -d "/src/wine-${WINE_VERSION}"; \
    python3 /tmp/apply-wine-fusion.py "/src/wine-${WINE_VERSION}"; \
    cd /build/wine; \
    "/src/wine-${WINE_VERSION}/configure" --prefix=/opt/wine-fusion --enable-archs=i386,x86_64 --disable-tests; \
    make -j"${WINE_BUILD_JOBS}"; \
    make install DESTDIR=/wine-install; \
    test -x /wine-install/opt/wine-fusion/bin/wine

FROM ${BASE_IMAGE} AS runtime

ARG WINETRICKS_REV
ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/home/retro \
    UNAME=retro \
    FUSION_WINE_BIN=/opt/wine-fusion/bin/wine \
    PATH=/opt/wine-fusion/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games

RUN install -d -m 0755 /etc/apt/keyrings \
    && curl -fsSL https://packages.mozilla.org/apt/repo-signing-key.gpg -o /etc/apt/keyrings/packages.mozilla.org.asc \
    && printf 'deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main\n' > /etc/apt/sources.list.d/mozilla.list \
    && printf 'Package: *\nPin: origin packages.mozilla.org\nPin-Priority: 1000\n' > /etc/apt/preferences.d/mozilla \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
      ca-certificates curl wget gnupg cabextract unzip p7zip-full xz-utils file python3 passwd util-linux \
      winbind mesa-utils vulkan-tools xvfb xauth x11-utils xdg-utils zenity desktop-file-utils dbus-x11 \
      fonts-liberation firefox \
      libgl1-mesa-dri libvulkan1 mesa-vulkan-drivers libgl1 libegl1 libosmesa6 \
      libfaudio0 libvkd3d1 libopenal1 libasound2t64 libpulse0 libdbus-1-3 \
      libudev1 libusb-1.0-0 libkrb5-3 libpcap0.8t64 libgnutls30t64 \
      libgtk-3-0t64 libwebkit2gtk-4.1-0 libsecret-1-0 libmspack0t64 \
      libglu1-mesa libwayland-server0 libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 \
      gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav gstreamer1.0-gl \
      libfontconfig1 libfreetype6 libjpeg-turbo8 libpng16-16t64 libtiff6 libxml2 \
      libx11-6 libxext6 libxrender1 libxrandr2 libxinerama1 libxcursor1 libxi6 \
      libxcomposite1 libxfixes3 libxxf86vm1 libxkbcommon0 \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL "https://raw.githubusercontent.com/Winetricks/winetricks/${WINETRICKS_REV}/src/winetricks" -o /usr/local/bin/winetricks \
    && chmod +x /usr/local/bin/winetricks

COPY --from=wine-builder /wine-install/opt/wine-fusion/ /opt/wine-fusion/
RUN /opt/wine-fusion/bin/wine --version

RUN if id -u 1000 >/dev/null 2>&1; then userdel -r "$(id -nu 1000)" || true; fi \
    && groupadd -f -g 1000 retro \
    && useradd -m -d /home/retro -u 1000 -g retro -s /bin/bash retro \
    && mkdir -p /home/retro/Desktop /opt/fusion/bin /opt/fusion/config /opt/fusion-seed /opt/gow/startup.d \
    && chown -R retro:retro /home/retro

COPY config/OpenGL.xml /opt/fusion/config/OpenGL.xml
COPY scripts/fusion-install.sh /opt/fusion/bin/
COPY scripts/50-fusion360.sh /opt/gow/startup.d/50-fusion360.sh
COPY desktop/fusion360.desktop /etc/xdg/autostart/fusion360.desktop
COPY desktop/fusion360.desktop /etc/skel/Desktop/fusion360.desktop
RUN chmod +x /opt/fusion/bin/*.sh /opt/gow/startup.d/*.sh \
    && install -o retro -g retro -m 0644 /etc/skel/Desktop/fusion360.desktop /home/retro/Desktop/fusion360.desktop

RUN install -d -o retro -g retro -m 0700 /tmp/runtime-retro \
    && chown -R retro:retro /home/retro /opt/fusion-seed \
    && runuser -u retro -- env HOME=/home/retro XDG_RUNTIME_DIR=/tmp/runtime-retro PATH="$PATH" \
      xvfb-run -a -s '-screen 0 1920x1080x24 -nolisten tcp' \
      dbus-run-session -- /opt/fusion/bin/fusion-install.sh \
    && chown -R root:root /opt/fusion-seed \
    && rm -rf /home/retro/.autodesk_fusion /home/retro/.cache/winetricks

LABEL org.opencontainers.image.source=https://github.com/skabrits/fusion360 \
      org.opencontainers.image.description="Autodesk Fusion 360 on Games on Whales XFCE"

ENV LANG=C.UTF-8 LC_ALL=C.UTF-8
COPY scripts/fusion-init.sh scripts/fusion-launch.sh scripts/fusion-login.sh /opt/fusion/bin/
RUN chmod +x /opt/fusion/bin/*.sh
RUN userdel -r retro 2>/dev/null || true && groupdel retro 2>/dev/null || true
