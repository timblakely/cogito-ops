# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/litellm/kustomization.yaml`

LiteLLM's schema is small - virtual keys, teams, and the spend ledger -
so the cluster default of 3 replicas is overkill. It cannot go to 1,
though: the shared CNPG base template now hardcodes synchronous
replication with number: 1, and CNPG rejects a Cluster whose
synchronous replica count is not strictly less than its instance count.
(knowledge-db runs at 1 only because it predates that block.) 2 is the
minimum the template allows, and gives the spend ledger a standby.

ks/app, not ks/app-resources: the app-resources component makes the
resources Kustomization depend on the app one, but LiteLLM's ExternalSecrets
must exist before its HelmRelease can start a pod. Keeping them in the same
Kustomization removes the ordering inversion entirely.

Provisions the per-app CNPG Cluster (litellm-db) from the shared component
and injects dependsOn: [cloudnative-pg, plugin-barman-cloud]. Note this is
NOT clustergenerator.yaml, which is an unrelated password generator.

restore, not init, because this app moved namespaces (litellm -> llm) and a
CNPG Cluster does not move with it - the old namespace's Cluster and its
PVCs are pruned, so an `init` overlay would hand LiteLLM an empty database
and lose every virtual key, team and spend row.

`init` would also simply fail to bootstrap here. The barman destinationPath
(s3://cnpg) and serverName (litellm-db) are both namespace-independent, so
the archive the old Cluster wrote is still sitting at s3://cnpg/litellm-db
and CNPG refuses to initdb a WAL-archiving cluster over a non-empty
archive. The restore overlay both recovers from that archive and carries
the cnpg.io/skipEmptyWalArchiveCheck annotation that lets the recovered
cluster keep writing to the same serverName on a new timeline.

This also matches what every other CNPG app here does (open-webui, immich,
pocket-id, atuin all sit on restore permanently), so it is the steady state
rather than a one-off migration overlay to be reverted later.

The catalogue is now custom resources, so this Kustomization cannot be
applied at all until litellm.home-operations.com exists. The HelmRelease
this replaced carried its own dependsOn: [llmkube]; that is gone with it.
A model backend is only a URL in a LiteLLMModel and therefore is not an
apply-time dependency: an unavailable model is a failed request, not a
failed catalogue reconcile. In particular, experimental model-staging Jobs
in llmkube-resources must not block an unrelated credential or role update.

