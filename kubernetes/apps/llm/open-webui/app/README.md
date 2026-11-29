# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/open-webui/app/helmrelease.yaml`

This app's LiteLLM credential is now a virtual key the operator
issues, and rotating it - or recreating the LiteLLMVirtualKey, which
is what reclaiming a key alias requires - writes a new value into
litellm-key-open-webui. A secretKeyRef is resolved once at pod
start, so without Reloader the running pod keeps presenting the
revoked key and every request 401s until someone restarts it by
hand. Reloader watches the referenced Secret and rolls the
Deployment instead.

--- RAG floor (Idle Bench S4 / plan.md Track B) ---
Embeddings go through LiteLLM's `embedder` alias (kristeva's
A380) via the in-cluster Service - never the external ingress.
RAG_OPENAI_API_KEY defaults to OPENAI_API_KEY (the open-webui
virtual key), whose scope includes `embedder`.

Hybrid search + the external reranker, pointed DIRECTLY at the
llama-server rerank Service (free lane; skipping the proxy
avoids guessing at payload translation - the alias still
exists for consumers that want /v1/rerank with accounting).

Vector store: qdrant on the Ceph-core NUCs. Switching from the
default on-disk chroma resets existing knowledge collections -
documents need re-uploading, embeddings are re-derived.

The credential is a LiteLLM virtual key, declared as a
LiteLLMVirtualKey in the litellm app: the operator asks the
proxy's admin API for it, writes it here, and a PushSecret
files it into 1Password so a rebuild recovers the same key.
The $25/30d budget and the local-tier model scope live in
that CR.


## `kubernetes/apps/llm/open-webui/app/kopiur.yaml`

One physical repo (nuglab-storage:/volume1/nuglab/VolsyncKopia), one
maintenance owner: storage/shared's managed Maintenance runs quick-6h /
full-daily for every Repository CR pointed at this backend. Enabling it
here too would fight - each CR derives a distinct lease string
(kopiur/<ns>/<name>) and they can only yield to each other.
(Volsync's KopiaMaintenance was retired 2026-11-16 when its 13
ReplicationSources were all found paused.)

