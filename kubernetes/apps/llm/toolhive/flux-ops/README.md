# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/toolhive/flux-ops/mcpserver.yaml`

Flux's strict stdio session cannot multiplex independent OpenCode clients.
Native HTTP is protected by NetworkPolicy AND the tunnel admission policy.


## `kubernetes/apps/llm/toolhive/flux-ops/networkpolicy.yaml`

Native HTTP is unauthenticated. Admit only the proxy over the network.
(API-server/kubelet tunnel bypass is no longer denied separately: the
fully trusted admin track holds cluster-admin, and the tunnel policy that
restricted it was removed with the coding/admin split.)


## `kubernetes/apps/llm/toolhive/flux-ops/rbac.yaml`

Flux MCP server identity for the admin track. It acts unattended on behalf
of the trusted opencode admin deployment, so it holds explicit
cluster-admin for CLI and MCP tools alike (laptop recovery via kopiur
snapshots, RBAC and Secret administration, node and namespace operations —
the full administrative surface the operator approved). The fine-grained
roles below are fully subsumed by this grant; they are kept only while the
coding/admin split settles and other manifests still pin their names, and
the coordinator should retire them once nothing references them.

Grants what an owner-aware server dry run of the model records needs. A server-side
apply dry run authorizes through the same code path as a real apply, so `get` alone
is refused: `patch` for a record that exists, and - because v1.34.2 patch.go builds
the attributes for a missing object as Verb "create" with Name set - `create` for one
that does not exist yet. resourceNames constrains that named check, so `create` here
lets server-side apply create exactly llm/inkling-deleuze of that kind: a POST to the
collection has no name at authorization time, so a rule carrying resourceNames cannot
authorize it. Both verbs are real write rights; kubernetes has no dry-run-only
authorization.
Scope: four names in one namespace, no list/watch. `create` is on one rule only - the
record this deployment adds - while the three existing records stay get+patch. Reads
are already allowed for this identity by opencode-investigator, so this Role does not
limit enumeration; and no pod rights are granted directly, though patching an
InferenceService steers the pods its controller creates.

Capacity maintenance for Deleuze's retained model cache only. RBAC scopes
the object and verb, not patch fields; the authorized operation is capacity-only.

No direct RBAC, Secret, node, namespace, general PV, CRD, or database administration.
Workload/Flux and controller writes imply indirect credential/data authority:
this is a trusted operations identity, not a sandbox.

