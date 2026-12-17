---
name: radiance-image-gen
description: Generate or edit images on Radiance with Flux 3 Klein or Krea 2 turbo. Use whenever the user asks to generate, draw, create, or edit an image, or wants the result displayed in a Paseo chat.
---

# Radiance image generation

Call Radiance directly. There is no LiteLLM route and no Paseo image plugin.

- Generations: `http://radiance.llm.svc.cluster.local:8080/v1/images/generations`
- Edits: `http://radiance.llm.svc.cluster.local:8080/v1/images/edits`
- Auth: `Authorization: Bearer $RADIANCE_API_KEY`. Never print or log the key.
- Models: `flux-3-klein` (alias `flux`, default) and `krea-2-turbo` (aliases `krea2`, `krea-2`, faster). Both answer only on the images API; chat/completions return 501.
- Both have `ttl: 15m`, so a parked model adds roughly 5–8 s cold-load time to the first request.

```sh
mkdir -p "$BB_THREAD_STORAGE"
OUT="$BB_THREAD_STORAGE/cat-bicycle.png"
STATUS=$(curl -sS --max-time 300 -o "$BB_THREAD_STORAGE/radiance-images.json" -w '%{http_code}' \
  -X POST 'http://radiance.llm.svc.cluster.local:8080/v1/images/generations' \
  -H "Authorization: Bearer $RADIANCE_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"flux-3-klein","prompt":"A cat riding a bicycle, whimsical illustration","size":"1024x1024","response_format":"b64_json"}')
[ "$STATUS" = 200 ] || { echo "Radiance HTTP $STATUS"; exit 1; }
python3 - "$BB_THREAD_STORAGE/radiance-images.json" "$OUT" <<'PY'
import base64, json, sys
data = json.load(open(sys.argv[1]))
open(sys.argv[2], "wb").write(base64.b64decode(data["data"][0]["b64_json"]))
PY
```

For edits, POST multipart form fields `image`, `prompt`, `model`, and optional `mask` to `/v1/images/edits`; decode `data[0].b64_json` the same way.

Save images under `$BB_THREAD_STORAGE`, which lives on the shared `/home/opencode` PVC. Do not use `/tmp`: Paseo's GenUI renderer runs in another container and cannot see it.

Display the result in a Paseo chat:

```ui
Card("Generated image", [Image("$BB_THREAD_STORAGE/cat-bicycle.png", alt: "A cat riding a bicycle, whimsical illustration")])
```
