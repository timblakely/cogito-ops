# syntax=docker/dockerfile:1
# Bounded diagnostic derivative of the pinned upstream Dockerfile (e3be3111, SHA256
# 6f9ef3b285145ae27df98c7d2b1b8ce4c4479e297b5e49d735f246ab820c4d57). Reference
# commands, the VOPD patch and llvm-check.sh are taken verbatim from that source;
# bases are digest-pinned, JOBS is 2, apt uses the signed HTTP mirror over IPv4,
# and each stage records logs/exits so artifacts export even on failure.
ARG UBUNTU_AMD64=sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486
ARG ROCM_AMD64=sha256:5ed1362ea542a928651e4c710b44024ebe98870f74159cb70f0265aec8ef0abe
ARG JOBS=2
ARG GPU_TARGETS=gfx1201
ARG REV=e3be3111cc8e89ad06dc19a06200b8a941b728c6
ARG FFMPEG_VERSION=8.1.3
ARG FFMPEG_SHA256=7138d28c96d9d3e3af4ee3d8cad72741f8ffb40da90c1112235dea3ecd3178a3

FROM ubuntu@${UBUNTU_AMD64} AS ubuntu-base
COPY scripts/apt-sources.sh /usr/local/bin/apt-sources.sh
RUN chmod +x /usr/local/bin/apt-sources.sh \
 && apt-sources.sh \
 && apt-get update \
 && rm -rf /var/lib/apt/lists/*

FROM ubuntu-base AS ffmpeg
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256
ARG JOBS
ENV FFMPEG_VERSION=${FFMPEG_VERSION} FFMPEG_SHA256=${FFMPEG_SHA256} JOBS=${JOBS}
COPY scripts/ /scripts/
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      build-essential nasm pkg-config ca-certificates curl xz-utils zlib1g-dev \
      libdav1d-dev libwebp-dev libopenh264-dev \
 && rm -rf /var/lib/apt/lists/*
RUN chmod +x /scripts/*.sh && /scripts/step-ffmpeg.sh

FROM rocm/dev-ubuntu-24.04:10.1.0-full@${ROCM_AMD64} AS rocm-base
COPY scripts/apt-sources.sh /usr/local/bin/apt-sources.sh
RUN chmod +x /usr/local/bin/apt-sources.sh \
 && apt-sources.sh \
 && apt-get update \
 && rm -rf /var/lib/apt/lists/*

FROM rocm-base AS llvm
ARG JOBS
ENV JOBS=${JOBS}
COPY scripts/ /scripts/
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      git cmake ninja-build ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY src/docker/llvm-vopd-pairing.patch /tmp/llvm-vopd-pairing.patch
RUN chmod +x /scripts/*.sh && /scripts/step-llvm.sh

FROM rocm-base AS build
ARG JOBS
ARG GPU_TARGETS
ENV JOBS=${JOBS} GPU_TARGETS=${GPU_TARGETS}
COPY scripts/ /scripts/
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      cmake ninja-build pkg-config g++-14 gawk libdav1d7 libwebp7 libopenh264-7 \
      busybox-static libopenblas-dev \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ffmpeg /opt/ffmpeg /opt/ffmpeg
RUN echo /opt/ffmpeg/lib > /etc/ld.so.conf.d/ffmpeg.conf \
 && echo /opt/rocm/lib > /etc/ld.so.conf.d/rocm.conf && ldconfig
ENV ROCM_PATH=/opt/rocm HIP_PATH=/opt/rocm CC=gcc-14 CXX=g++-14 \
    PKG_CONFIG_PATH=/opt/ffmpeg/lib/pkgconfig
COPY --from=llvm /out/ /tmp/llvm-out/
COPY src/ /src
RUN chmod +x /scripts/*.sh && /scripts/step-build.sh

FROM build AS test
ARG JOBS
ENV JOBS=${JOBS}
# Test-stage-only corrections: preserve the heavy stages' context and layer digests.
COPY --from=ffmpeg /artifacts/ /artifacts/ffmpeg/
COPY --from=llvm /artifacts/ /artifacts/llvm/
COPY test-scripts/step-test.sh /scripts/step-test.sh
COPY test-scripts/finalize.sh /scripts/finalize.sh
RUN chmod +x /scripts/*.sh && /scripts/step-test.sh && /scripts/finalize.sh

FROM scratch AS export
COPY --from=test /artifacts/ /artifacts/
COPY --from=test /build/ /build/
COPY --from=test /stage/ /stage/
