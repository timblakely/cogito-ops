FROM nvidia/cuda:12.8.1-runtime-ubuntu22.04@sha256:fcbbd60a5ad3db3a1c7375bf14546b369b54064c513224310b2026df50c7a9bd

ARG TUNDRA_SHA256=9df982203601b1f9633b3a6cfc4d256e0865be8691971764c5db1162a22f2c7a

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pip python3-venv libgomp1 libssl3 curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://github.com/alesha-pro/Tundra/releases/download/v0.2.2/tundra-0.2.2-linux-x86_64-cuda12.8.tar.gz -o /tmp/tundra.tar.gz \
    && echo "$TUNDRA_SHA256  /tmp/tundra.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/tundra \
    && tar -xzf /tmp/tundra.tar.gz -C /opt/tundra \
    && rm /tmp/tundra.tar.gz

RUN sed -i 's/MODEL = "muse-glimmer"/MODEL = "muse-glimmer-1.5"/' /opt/tundra/glimmer_serve.py \
    && sed -i 's/EFFORTS = ("low", "medium", "high", "xhigh")/EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")/' /opt/tundra/glimmer_serve.py \
    && sed -i '/        text = self.template.render(/i\        if effort in ("none", "minimal"):\n            effort = "low"' /opt/tundra/glimmer_serve.py \
    && sed -i 's/tv.InterpolationMode.LANCZOS/tv.InterpolationMode.BICUBIC/' /opt/tundra/glimmer_vision.py

RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /opt/tundra/requirements.txt tokenizers==0.22.2 safetensors huggingface_hub \
    && /opt/venv/bin/pip install --no-cache-dir torch==2.11.0+cu128 torchvision==0.26.0+cu128 --index-url https://download.pytorch.org/whl/cu128 --extra-index-url https://pypi.org/simple \
    && /opt/venv/bin/python -m compileall -q /opt/tundra

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/opt/tundra" \
    HF_HUB_OFFLINE=1 \
    HF_HOME="/tmp/huggingface" \
    XDG_CACHE_HOME="/tmp/.cache" \
    TORCH_CUDA_ARCH_LIST="8.6"

WORKDIR /opt/tundra
