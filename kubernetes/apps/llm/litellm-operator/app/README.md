# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/litellm-operator/app/helmrelease.yaml`

The chart ships its six CRDs under crds/, which plain Helm installs once
and then never touches again. On a v1alpha1 API that churns, that would
silently strand the cluster on the first version's schema while the
controller expects a newer one. CreateReplace makes Flux reapply them on
every release, matching what llmkube does for the same reason.

Pointless at one replica, but it costs one Lease object and means a
scale-up cannot produce two controllers writing the same ConfigMap.

Kept on, for the same reason LLMKube's are and the homegrown ones were
not: it ships pre-built and self-certifying. The operator issues its own
serving certificate and patches the CA bundle into the
ValidatingWebhookConfiguration, so there is no PKI to operate.

failurePolicy is hardcoded Fail in the chart with no values knob, which
for a single-replica controller means writes are rejected while it
restarts. Acceptable here where it was not for LLMKube: these rules
match only litellm.home-operations.com resources, so the blast radius
is a Flux reconcile of this one app failing and retrying, not
cluster-wide admission.

MUST STAY FALSE. Projection names models after the InferenceService,
so the Hugging Face-style alias clients are configured against would
change, and one projected entry per backend cannot express the
catalogue's shape - several role aliases over one backend, each with
its own pinned effort, timeout and context budget. Jory adopted
projection upstream and recorded the cost in the same commit: "model
names are now deployment names, so swapping what backs a lane renames
the model and moves every caller with it."

cogito writes its LiteLLMModels by hand instead (see litellm/app/models).

Live RSS sat at ~105Mi against the old 128Mi limit with an OOMKill on
2026-11-13 - doubled for headroom.


## `kubernetes/apps/llm/litellm-operator/app/repo.yaml`

litellm-operator 0.0.13. Pinned by digest rather than tag - the version
number says how young this is (v1alpha1 API, first release six weeks
ago), so a floating tag would let an API-breaking chart land during an
unattended reconcile. The chart also digest-pins the controller image
itself in its default values, so the whole thing is immutable.

