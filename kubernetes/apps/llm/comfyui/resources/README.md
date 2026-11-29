# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/comfyui/resources/kustomization.yaml`

The one-shot weight stager is deliberately NOT listed: it finished on
Nov 2 (every pinned file verified on /data/models plus the job's own
/data/.weights-v1.promoted marker, re-checked 2026-11-19) and a Failed
Job in this Kustomization's inventory keeps Healthy=False forever, which
made every unrelated comfyui change look stuck. The manifest stays here
for re-runs; rotate metadata.name before re-registering it.


## `kubernetes/apps/llm/comfyui/resources/weights-job.yaml`

HELD OUT of comfyui/resources/kustomization.yaml since 2026-11-19 so its
Failed state stops holding that Kustomization's health check red (the Nov 17
recreate ran the full 3 h deadline and returned DeadlineExceeded). Nothing is
lost: the set below was verified complete on the volume that day - all eleven
pinned files present under /data/models with zero leftover .partial files and
the job's own /data/.weights-v1.promoted marker dated Nov 2. Pruning the Job
object cannot delete them: this manifest creates no PVC or PV, only mounts the
comfyui-data claim the app owns. Re-run by applying this file out-of-band, or
re-register it after rotating metadata.name.

Stage the ComfyUI model set onto amnesia's NVMe, once, verified.

Every file is pinned by repo revision AND sha256. This is not ceremony: the
encoder repo and the quant repo are both moving targets on Hugging Face, and
a silently-replaced 12 GB blob shows up as "the renders got worse", which is
an extremely unpleasant thing to debug over a weekend.

WHAT IS STAGED, AND WHY THESE

Video (MiniMax H3, the NVFP4-rotated line the owner picked):
  diffusion_models/h3_base_T1.safetensors   11.68 GiB  the DiT; the whole
                                             point is that this is one file
                                             that sits resident on a 16 GiB
                                             Blackwell card on the native
                                             W4A4 kernel. 8-step quality
                                             line - the FastH3 4-step
                                             sibling flickers on neon/water.
  text_encoders/...Q3_K_S_vis.gguf          11.78 GiB  Qwen3-VL 32B encoder
                                             as one GGUF with the vision
                                             tower merged in, so
                                             CLIPLoaderGGUF needs no sidecar
                                             mmproj file. The `_vis` variant
                                             because image-conditioned runs
                                             are a goal of this experiment.
  vae/minimax_h3_video_vae_fp16.safetensors  4.85 GiB
  vae/minimax_h3_audio_vae_fp32.safetensors  0.56 GiB  H3 generates audio in
                                             the same denoising pass; without
                                             this VAE the latents decode to
                                             silent video.
  loras/...turbo_4step...bf16.safetensors    1.82 GiB  optional 4-step
                                             distillation for production
                                             passes. Never stacked with
                                             EasyCache/TeaCache: the caches
                                             skip steps the LoRA already
                                             removed (measured 0/8 skipped).
  embeddings/minimaxh3_kiss_camera.safetensors 1 MiB   the "Camera" control
                                             embeddings; tiny, and a headline
                                             H3 feature.

Image, two lines on purpose:
  checkpoints/RealVisXL_V5.0_fp16.safetensors  6.46 GiB  SDXL. Chosen for the
  vae/sdxl_vae.safetensors                     0.31 GiB  thing the owner
                                             actually asked for: realistic
                                             humans plus the depth of the
                                             Civitai LoRA library. Nothing
                                             else is close on the second
                                             half of that sentence.
  diffusion_models/flux-2-klein-4b.safetensors 7.22 GiB  FLUX.2 Klein 4B
  text_encoders/qwen_3_4b_fp4_flux2.safetensors 3.58 GiB (FP4 encoder cut)
  vae/flux2-vae.safetensors                    0.31 GiB  The current-
                                             generation side: newer
                                             architecture, better prompt
                                             following and text rendering,
                                             ~11 GiB resident so it can run
                                             while the card is otherwise
                                             idle. Its LoRA library does NOT
                                             accept FLUX.1 LoRAs - FLUX.2
                                             retrained the latent space, VAE
                                             and text encoder - which is
                                             exactly why the SDXL line above
                                             stays in the set.

Civitai LoRAs are NOT staged here: they need an account token and manual
terms acceptance. Drop them into the `loras/` directory of the comfyui-data
volume (kubectl cp, or the UI's upload) - see README.md.

Job pod templates are immutable and Flux prunes the old Job when the rendered
object changes: rotate metadata.name when changing this file, and note that
YAML comments are stripped, so comment-only edits do not recreate it.

Never-preempt, lowest class: a weight download must not be the reason
an inference lane loses its pod, and on this node that is a hard rule.
The Job waits instead. It asks for no GPU.

sha256sum is streaming; the ceiling is for the hf client's
parallel range buffers, not for the models.

