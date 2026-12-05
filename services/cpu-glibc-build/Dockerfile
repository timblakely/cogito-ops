# syntax=docker/dockerfile:1
# Diagnostic CPU/glibc build of RadianceHy4Flash at a pinned commit. No HIP, no
# model, no GPU, no push. The last stage exports artifacts with a local output.
ARG UBUNTU_AMD64=sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486
FROM ubuntu@${UBUNTU_AMD64} AS build
ARG JOBS=2
ARG REV=e3be3111cc8e89ad06dc19a06200b8a941b728c6
ENV DEBIAN_FRONTEND=noninteractive

RUN rm -f /etc/apt/sources.list \
 && printf 'Acquire::ForceIPv4 "true";\n' > /etc/apt/apt.conf.d/99force-ipv4 \
 && printf '%s\n' \
      'Types: deb' \
      'URIs: http://mirrors.edge.kernel.org/ubuntu/' \
      'Suites: noble noble-updates' \
      'Components: main universe' \
      'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg' \
      > /etc/apt/sources.list.d/ubuntu.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      cmake=3.28.3-1build7 cmake-data=3.28.3-1build7 \
      ninja-build=1.11.1-2 \
      g++-14=14.2.0-4ubuntu2~24.04.1 \
      build-essential=12.10ubuntu1 \
      git=1:2.43.0-1ubuntu7.5 \
      ca-certificates=20261130ubuntu0.24.04.1 \
 && rm -rf /var/lib/apt/lists/*

RUN git init -q /src \
 && cd /src \
 && git remote add origin https://github.com/Code000-211/RadianceHy4Flash.git \
 && git fetch -q --depth 1 origin "${REV}" \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${REV}" \
 && test -z "$(git status --porcelain)"

RUN mkdir -p /artifacts \
 && cd /src \
 && set +e \
 && cmake -S . -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
      -DRAD_WITH_HIP=OFF -DRAD_WITH_FFMPEG=OFF \
      > /artifacts/configure.log 2>&1; echo $? > /artifacts/configure.exit \
 && if [ "$(cat /artifacts/configure.exit)" = 0 ]; then \
      cmake --build /build --parallel "${JOBS}" > /artifacts/build.log 2>&1; \
      echo $? > /artifacts/build.exit; \
    else echo 99 > /artifacts/build.exit; fi \
 && if [ "$(cat /artifacts/build.exit)" = 0 ]; then \
      ctest --test-dir /build -LE 'gpu|oot' --output-on-failure \
        --output-junit /artifacts/ctest-junit.xml > /artifacts/ctest.log 2>&1; \
      echo $? > /artifacts/ctest.exit; \
    else echo 99 > /artifacts/ctest.exit; fi \
 && set -e \
 && cmake --version > /artifacts/toolchain.txt \
 && ctest --version >> /artifacts/toolchain.txt \
 && ninja --version >> /artifacts/toolchain.txt \
 && g++-14 --version >> /artifacts/toolchain.txt \
 && ldd --version >> /artifacts/toolchain.txt 2>&1 \
 && dpkg-query -W -f='${Package} ${Version}\n' \
      cmake cmake-data ninja-build g++-14 gcc-14 libstdc++-14-dev \
      build-essential git ca-certificates > /artifacts/packages.txt 2>&1 \
 && git -C /src rev-parse HEAD > /artifacts/source.txt \
 && printf 'RAD_WITH_HIP=OFF\nRAD_WITH_FFMPEG=OFF\nJOBS=%s\n' "${JOBS}" > /artifacts/flags.txt

FROM scratch AS export
COPY --from=build /artifacts/ /artifacts/
