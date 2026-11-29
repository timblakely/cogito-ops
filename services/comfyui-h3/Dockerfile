FROM docker.io/library/python:3.13-slim-trixie

ARG COMFYUI_REF=v0.34.2
ARG COMFYUI_COMMIT=169fcf35a2fc163fec31338b816503ddac0d3fcf
ARG GGUF_COMMIT=6ea2651e7df66d7585f6ffee804b20e92fb38b8a
ARG LOADER_REV=74c7c6d5ce94826e6bff074f9c3437464179848c
ARG LOADER_SHA_INIT=e51c819e8cebcbec1aad853c049a054c18ddc7aa1aee7f571c217f182ab168b0
ARG LOADER_SHA_NODES=cf066b7191c4e223d41a46baaa0467e1eef626d01c3e196297993750db81f807
ARG NUNCHAKU_WHEEL=https://github.com/nunchux-ai/nunchaku/releases/download/v1.3.0dev20260213/nunchaku-1.3.0.dev20260213%2Bcu13.0torch2.11-cp313-cp313-linux_x86_64.whl
ARG NUNCHAKU_SHA=f9258376b63e2644723d25fc84e751d6efc1d312e164da451ff0f308b7e3e796
ARG TORCH_VERSION=2.11.0
ARG TORCHVISION_VERSION=0.26.0
ARG TORCHAUDIO_VERSION=2.11.0
ARG PYTORCH_INDEX=https://download.pytorch.org/whl/cu130

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    COMFYUI_HOME=/opt/ComfyUI \
    HF_HOME=/data/.cache/huggingface \
    TORCH_HOME=/data/.cache/torch \
    TORCH_CUDA_ARCH_LIST=12.0

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl ffmpeg git libgl1 libglib2.0-0 xz-utils \
    && rm -rf /var/lib/apt/lists/*

RUN set -eux; \
    curl -fsSL --retry 3 -o /tmp/comfy.tar.gz \
      "https://codeload.github.com/Comfy-Org/ComfyUI/tar.gz/${COMFYUI_COMMIT}"; \
    mkdir -p /opt; \
    tar -xzf /tmp/comfy.tar.gz -C /opt; \
    mv "/opt/ComfyUI-${COMFYUI_COMMIT}" "${COMFYUI_HOME}"; \
    echo "${COMFYUI_COMMIT}  ${COMFYUI_REF}" > "${COMFYUI_HOME}/COMFYUI_PIN"

RUN set -eux; \
    pip install --index-url "${PYTORCH_INDEX}" \
      "torch==${TORCH_VERSION}" "torchvision==${TORCHVISION_VERSION}" \
      "torchaudio==${TORCHAUDIO_VERSION}"; \
    pip install --extra-index-url "${PYTORCH_INDEX}" \
      -r "${COMFYUI_HOME}/requirements.txt"; \
    python -c "import torch, torchaudio, torchvision; \
assert torch.version.cuda.startswith('13'), torch.version.cuda; \
print('torch', torch.__version__, 'cuda', torch.version.cuda, \
      'torchvision', torchvision.__version__, 'torchaudio', torchaudio.__version__)"

ARG NUNCHAKU_WHL=nunchaku-1.3.0.dev20260213+cu13.0torch2.11-cp313-cp313-linux_x86_64.whl
RUN set -eux; \
    curl -fsSL --retry 3 -o "/tmp/${NUNCHAKU_WHL}" "${NUNCHAKU_WHEEL}"; \
    echo "${NUNCHAKU_SHA}  /tmp/${NUNCHAKU_WHL}" | sha256sum -c -; \
    pip install "/tmp/${NUNCHAKU_WHL}" && rm -f "/tmp/${NUNCHAKU_WHL}"

RUN set -eux; \
    mkdir -p "${COMFYUI_HOME}/custom_nodes"; \
    git -C "${COMFYUI_HOME}/custom_nodes" clone -q --no-checkout \
      https://github.com/city96/ComfyUI-GGUF comfyui-gguf; \
    git -C "${COMFYUI_HOME}/custom_nodes/comfyui-gguf" checkout -q "${GGUF_COMMIT}"; \
    git -C "${COMFYUI_HOME}/custom_nodes/comfyui-gguf" rev-parse HEAD | grep -qx "${GGUF_COMMIT}"; \
    pip install --no-deps -r "${COMFYUI_HOME}/custom_nodes/comfyui-gguf/requirements.txt"; \
    pip install --no-cache-dir "gguf>=0.13.0" sentencepiece protobuf

RUN set -eux; \
    dest="${COMFYUI_HOME}/custom_nodes/comfyui-h3-rotnvfp4"; \
    mkdir -p "$dest"; \
    base="https://huggingface.co/pottokao/H3-RotNVFP4-ComfyUI-Loader/resolve/${LOADER_REV}"; \
    curl -fsSL --retry 3 -o "$dest/__init__.py" "$base/__init__.py"; \
    curl -fsSL --retry 3 -o "$dest/nodes.py" "$base/nodes.py"; \
    curl -fsSL --retry 3 -o "$dest/README.md" "$base/README.md"; \
    echo "${LOADER_SHA_INIT}  $dest/__init__.py" | sha256sum -c -; \
    echo "${LOADER_SHA_NODES}  $dest/nodes.py" | sha256sum -c -; \
    python -c "import ast,sys; ast.parse(open('$dest/nodes.py').read()); \
print('loader nodes.py parses')"

RUN set -eux; \
    cd "${COMFYUI_HOME}"; \
    python -c "import importlib.util, sys; \
spec=importlib.util.spec_from_file_location('h3rot','custom_nodes/comfyui-h3-rotnvfp4/nodes.py'); \
mod=importlib.util.module_from_spec(spec); \
import pathlib; sys.modules['h3rot']=mod; \
src=pathlib.Path('custom_nodes/comfyui-h3-rotnvfp4/nodes.py').read_text(); \
assert 'class H3RotNVFP4Loader' in src, 'loader class missing'; \
core=pathlib.Path('comfy/sd.py').read_text(); \
assert 'MINIMAX' in core, 'core CLIPType has no MINIMAX'; \
nun=importlib.util.find_spec('nunchaku'); assert nun, 'nunchaku not installed'; \
print('contract ok:', nun.origin)"

WORKDIR ${COMFYUI_HOME}
EXPOSE 8188
ENTRYPOINT ["python", "main.py"]
