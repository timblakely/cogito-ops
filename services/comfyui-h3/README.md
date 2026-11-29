# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `services/comfyui-h3/Dockerfile`

ComfyUI with the rotated-NVFP4 MiniMax-H3 loader, built for ONE card:
amnesia's RTX 5070 Ti (sm_120 Blackwell, 16 GiB) in cogito's gaming box.
Every pin here is load-bearing. The three facts that decide the whole stack:

 1. Python 3.13. The nunchaku kernel wheel that makes the 16 GiB budget work
    ships cp310-cp313 builds; 3.13 is what the upstream ComfyUI images use.
 2. torch on the cu130 index. ComfyUI only enables its optimized CUDA
    quantisation kernels on CUDA 13+, and the 16 GiB H3 residency numbers
    quoted by the quant author are measured on cu130.
 3. torch 2.11.0, the newest release PyTorch still ships a *matching*
    torchvision + torchaudio pair for on cu130 (torchaudio stops at 2.11.0;
    its 2.9.1 metadata pins `torch==2.9.1`, so 2.11.0 is the 2.11 pair).
    torchaudio is not optional here: `comfy_extras/nodes_minimax_h3.py`
    imports it for the audio VAE path, and losing it silently costs H3's
    native audio track. pip WILL happily pair torchaudio 2.11.0 with a
    torch 2.12 core (verified with `pip install --dry-run` against this
    index) - it just cannot verify the C extension still imports across that
    version gap. The quant author's numbers come from torch 2.12.1 on
    Windows, where torch and torchaudio move together. So: 2.11 is the
    self-consistent pin, and torch 2.12.1 + the matching nunchaku
    cu13.0torch2.12 wheel is the documented first lever if the loader
    reports an nunchaku API mismatch - re-testing `import torchaudio` then.

Custom nodes are baked in at pinned revisions rather than installed at
container start: a pod that pip-installs from the internet on boot cannot
start while gaming holds the GPU offline, and it makes every restart a
different environment.

Build:  .github/workflows/comfyui-h3-image.yaml
Runtime contract: kubernetes/apps/llm/comfyui/README.md

Pinned inputs. Revise deliberately and rebuild; nothing here auto-updates.
renovate: datasource=github-releases depName=Comfy-Org/ComfyUI

city96/ComfyUI-GGUF - provides CLIPLoaderGGUF, which the H3 workflow uses to
load the Qwen3-VL text encoder as a GGUF. Its `type` list is taken from core
ComfyUI's CLIPLoader, so `minimax` resolves once core is >= v0.34.2.
renovate: datasource=github-commits depName=city96/ComfyUI-GGUF

nunchaku (org `nunchux-ai`, shown as nunchaku-tech in the API) cu13.0 build
for torch 2.11 / cp313 - the wheel that carries the
native NVFP4 W4A4 kernel the rotated file is built for. It is a rolling dev
tag, so the sha256 below (from the GitHub release asset digest) is the real
pin; the latest dev (20260306) is built for torch 2.12 and does not match.
The org in this URL looks like a typo of "nunchaku-ai" and is not: GitHub
resolves nunchaku-ai, nunchaku-tech and nunchux-ai to one repository, and
nunchux-ai is the name the API returns as canonical (3961 stars, the ICLR-2025
SVDQuant project). All three serve the identical asset - verified by comparing
the release asset digest for this exact filename across all three names:
sha256 f9258376b63e..., 138633136 bytes, published 2026-02-13. Pinned below by
sha256 anyway, which is the only part that has to be right.

ffmpeg: ComfyUI's SaveVideo/LoadVideo shell out to it for some codec paths.
libgl1/libglib2.0-0: spandrel and kornia pull cv2, which needs them at import.
git: pinned checkouts of the GGUF node.

--- core ComfyUI, by commit, over the tarball's sha256 ---------------
v0.34.2 is the revision the quant author measured on this exact card
(13.6 GiB peak, 5.7 s/step); it is also the oldest release whose CLIPType
carries MINIMAX and whose CLIPLoader offers the `minimax` type. Bumping it is
a legitimate experiment - newer trees bring async-offload work - but the VRAM
ceiling must be re-measured, not assumed: the H3 thread has a history of a
~1.1 GiB peak-VRAM regression hiding in an unrelated refactor.

--- torch trio from the cu130 index, then ComfyUI's own requirements --
Order matters: the trio lands first so `-r requirements.txt` (which lists
bare `torch`) sees it satisfied and does not pull a non-CUDA build off PyPI.

There is deliberately no sm_120 assertion in here. torch.cuda.get_arch_list()
returns an EMPTY list when the build container has no driver - measured on the
first build of this file, on a correct CUDA 13 wheel - so the assert could only
ever fail. Blackwell coverage is a property of the cu130 wheels and is checked
on the pod, where a driver exists (README, first-run checks).

--- nunchaku: the NVFP4 W4A4 kernel H3 runs on ------------------------
Verified by sha256 because this wheel is an unversioned dev build and is the
single piece of the image that can silently be a different binary.
The output name is spelled out rather than taken from the URL: the URL carries
%2B, and pip rejects a file whose name it cannot parse a tag from (the first
build of this line failed with "Invalid wheel filename (wrong number of
parts): 'nunchaku'" even though the download and the sha256 both passed).

The loader is two files, not a repo - fetched by revision, verified by hash.
`--enable-manager` is deliberately NOT used anywhere: the node manager would
let the running pod change this environment from the browser.

--- build-time contract check -----------------------------------------
Both custom node trees must be importable against the installed ComfyUI, and
the H3 loader must expose the class the staged workflow references. This is
the cheapest place to discover an API break: the pod cannot start while the
GPU is held by a gaming session, so a runtime discovery costs a debugging
window on the gaming card.

Entrypoint, not CMD with flags baked in: the cluster manifest owns the flags
so they stay visible in `kubectl get deploy -o yaml` and in Git.

NVIDIA_VISIBLE_DEVICES is deliberately NOT set here. The nvidia device plugin
injects the assigned IDs; an image-level `all` (which the upstream CUDA images
carry) hands the container every card on the node the moment it is scheduled
with zero GPUs - the trap already documented in kubernetes/apps/llm/cuda-dev.

