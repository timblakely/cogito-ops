# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/toolhive/paseo/externalsecret.yaml`

The gateway sends this header verbatim, and the agent host's daemon accepts
only "Authorization: Bearer <password>" -- measured: a bare token, a lowercase
"bearer" scheme and no header at all each answer 401. So the "Bearer " prefix
has to live in the credential itself, and this is the cheapest place that does
not touch anything load-bearing.

WHY A SEPARATE SECRET AND NOT A SECOND KEY ON paseo-server: the agent host's
pod takes PASEO_PASSWORD from paseo-server/server-password by secretKeyRef
(../opencode/app/helmrelease.yaml), that Deployment carries
reloader.stakater.com/auto: "true", and Reloader hashes referenced Secrets into
a pod-template annotation. Adding a key to paseo-server would therefore roll the
agent host and end every live agent session -- for a header prefix. Derived
here instead, so the credential the daemon reads is never written by anything in
this app.

WHERE THE VALUE REALLY COMES FROM (measured, and it is the opposite of the
obvious guess): Secret paseo-server is GENERATED in-cluster by
ClusterGenerator `cnpg-pass-generator` (../opencode/app/paseo-externalsecret.yaml)
and a PushSecret copies it INTO 1Password item `paseo`, field
`server-password`. 1Password is the backup, not the source. Reading it here
works because the in-cluster value is authoritative and PushSecret
(updatePolicy: Replace, refreshInterval 1h) keeps the vault tracking it, so
normally both are the same bytes. The consequence to remember during a
rotation: after regenerating the daemon password, the derived value only catches
up after the PushSecret (<=1h) plus this refreshInterval (1h), and the gateway
reads the credential at process start -- so a rotation also needs the vMCP pods
restarted (the vendor documents the same restart requirement for header
injection). Verify with `find_tool`/`call_tool paseo_*`, not by hoping.

Nothing pushes this Secret anywhere: there is deliberately no PushSecret for it,
and nothing in 1Password is written or read back by it beyond the single field
above.

The only store in this cluster (ClusterSecretStore `onepassword`, Valid +
ReadWrite). It is cluster-scoped, so the store reference resolves from this
app even though the sibling ExternalSecrets live in ../opencode/app; the
target namespace is llm either way (the owning Kustomization sets
targetNamespace), which is what the MCPExternalAuthConfig needs.

Periodic rather than OnChange: this value has no generator to stabilise, it
must track a value that changes elsewhere.

Default, written down because it is the point: reverting this feature must
take the duplicated credential with it rather than leaving a bearer token
lying around for a gateway that no longer references it.

Quoted scalar, deliberately not a block scalar: a block ends in a
newline and the runtime injects this string as the header value
verbatim. engineVersion v2 keys the template context by secretKey.

Same item and field the PushSecret in ../opencode/app/paseo-externalsecret.yaml
writes. Only read from here on.


## `kubernetes/apps/llm/toolhive/paseo/kustomization.yaml`

Derives the Authorization header value the auth config above points at. It is
a sibling of the entry, not part of the opencode app, because the gateway is
its only consumer -- the ClusterSecretStore is cluster-scoped, so the store
reference resolves from this namespace the same as there.

That same credential is why the gateway's audience is narrowed in the network
layer: it authenticates nobody, so only reachability says who may use it.


## `kubernetes/apps/llm/toolhive/paseo/mcpexternalauthconfig.yaml`

How the agents gateway authenticates to the agent host's MCP endpoint.

WHAT THIS IS NOT: `type: bearerToken` looks like the right field and the CRD
advertises it (`spec.type` enumerates bearerToken, and
bearerToken.tokenSecretRef{key,name} is a required pair), so admission accepted
ours and reported Valid=True. The runtime never had a handler for it. Measured on
v0.58.0:

  ERROR failed to discover auth config for MCPServerEntry entry=paseo
        error="failed to get converter for auth type bearerToken: unsupported auth type: bearerToken"
  WARN  skipping server entry due to conversion failure entry=paseo

The API/runtime mismatch is the trap: nothing fails until the gateway quietly
drops the backend, so the symptom is a missing tool set rather than an error.
bearerToken is implemented only in the operator's proxy runner (it becomes
--bearer-token <secret>,target=bearer_token on MCPServer/MCPRemoteProxy pods),
not in the aggregator's dial-out, whose strategy set is unauthenticated,
header_injection, token_exchange, upstream_inject, aws_sts, obo, xaa.

WHAT THIS IS: the documented static-bearer path. headerInjection sends
`headerName: Authorization` with the Secret's value **verbatim**, which is why
the value in ./externalsecret.yaml already contains the `Bearer ` prefix -- the
daemon rejects a bare token, a lowercase scheme and a missing header alike (all
measured 401). The value must come from a Secret; an inline plaintext value is
refused at the CRD layer. Rotating the credential needs the vMCP pods restarted,
because the aggregator resolves it at process start.

Both wirings of a backend credential are supported: this one, attached to the
backend's own externalAuthConfigRef with the gateway's outgoingAuth.source left
at `discovered`, or an inline `outgoingAuth.backends.<name>` override on the
VirtualMCPServer. Discovered is used here so the credential stays next to the
backend it belongs to and the gateway CR keeps no copy to drift.

Derived Secret (./externalsecret.yaml): "Bearer " + the daemon password,
which is paseo-server/server-password by another route. Deliberately not a
key on paseo-server itself -- see the comment there for the Reloader
reason.


## `kubernetes/apps/llm/toolhive/paseo/mcpserverentry.yaml`

Paseo's own MCP endpoint, registered as a member of the `agents` group so the
search gateway (../vmcp) can index its 42 agent-control tools and hand agents
a shortlist instead of the whole catalog.

WHY AN ENTRY AND NOT AN MCPSERVER: an MCPServer runs a container with a
ToolHive proxy in front of it. Paseo already speaks Streamable HTTP, so there
is nothing to run -- an MCPServerEntry is a registration the vMCP runtime dials
directly (its operator-created Role grants get/list/watch on mcpserverentries
and mcpexternalauthconfigs, which is how discovery and the backend credential
reach it).
The alternative is MCPRemoteProxy, which does run a proxy Deployment and is the
kind to reach for only if this hop ever needs its own incoming OIDC/Cedar: an
entry carries no incoming auth, so the gateway is the only caller.

The workload key the gateway prefixes with is this name: tools are advertised
as paseo_<tool>, which is what ../vmcp/virtualmcpserver.yaml's filter keys on.
MEASURED 2026-11-26: the daemon's Vite-style Host allowlist (server/server/
hostnames.js) admits localhost, *.localhost, every IP literal, and the
names in PASEO_HOSTNAMES -- here paseo.timblakely.com (helmrelease.yaml:180).
Every cluster DNS name for the Service is refused with
  403 {"error":"Invalid Host header"}
including opencode-paseo.llm.svc.cluster.local:6767, so the in-cluster URL
cannot be used while that allowlist stands. headerForward cannot patch it
either: Go's transport ignores a Host header set on the request's Header
map (it is taken from Request.Host, which no CRD field sets).

THIS URL AND PASEO_HOSTNAMES ARE ONE SWITCH, NOT TWO. The cluster-internal
alternative is
  remoteUrl: http://opencode-paseo.llm.svc.cluster.local:6767/_internal/mcp/agents
and it works only together with PASEO_HOSTNAMES gaining `.cluster.local`
(hostnames.js treats a leading-dot pattern as a suffix match). Flipping one
without the other is a 403 and an empty backend. Both halves move together in
the local, restart-gated change that also adds the OpenCode gateway entry --
PASEO_HOSTNAMES lives in the pod template, so applying it restarts the agent
host and ends every live session. See the app README.

remoteUrl AND the daemon's PASEO_HOSTNAMES are one switch, applied together
or not at all. This value is accepted by the daemon's Host allowlist; the
Service DNS name below is refused until PASEO_HOSTNAMES
(kubernetes/apps/llm/opencode/app/helmrelease.yaml) lists it. Half a flip is
a permanent 403 {"error":"Invalid Host header"} and this workload silently
disappears from find_tool.

Rollback, in case the in-cluster hop ever has to be undone:
remoteUrl: https://paseo.timblakely.com/mcp/agents

Applied here as the Service name, paired with the PASEO_HOSTNAMES entry in
the same change. Expect a short 403 window during that rollout: the
toolhive-paseo and opencode Kustomizations are deliberately not ordered, so
the gateway may dial the new name a few seconds before the restarted daemon
starts accepting it. best_effort absorbs it and discovery recovers.

Streamable HTTP, and stateless in practice: the daemon issues no
Mcp-Session-Id, so a gateway that reconnects per call still works.

Paseo 0.22.4 uses `/_internal/mcp/agents` for the internal MCP cutover. Older
`/mcp/agents` examples below are historical measurements or pre-0.22.4
rollback guidance, not the current `remoteUrl`. Revalidate MCP protocol negotiation
after rollout as well.

Needed for either value: RFC 1918 addresses and *.cluster.local hostnames are
blocked without it. Loopback and kubernetes.default stay blocked regardless.

The daemon password, sent as `Authorization: Bearer <password>` by the
gateway. See ./mcpexternalauthconfig.yaml for why the credential is a
headerInjection rather than the bearerToken the CRD appears to offer, and
./externalsecret.yaml for where the prefixed value comes from.

headerForward is deliberately absent: on an MCPServerEntry consumed as a vMCP
static backend it is defined in the CRD and accepted at admission but never
sent on outbound requests (upstream stacklok/toolhive#4996); only
MCPRemoteProxy wires it. So "let the caller bring its own credential" is not a
shape this resource can express.

No caBundleRef: the certificate is issued for *.timblakely.com by a public CA
and verifies against a stock trust store (measured from this pod). If the
gateway's trust store ever disagrees, mount a ConfigMap CA bundle here rather
than disabling verification.


## `kubernetes/apps/llm/toolhive/paseo/networkpolicy.yaml`

The agents gateway answers with no credential at all (`incomingAuth: anonymous`),
so on the network side the only thing that says who may drive it is this policy.
OpenCode is its sole consumer: the `agents` MCP server in
kubernetes/apps/llm/opencode/app/opencode-config.yaml is the only client in the
repo, and no HTTPRoute or Ingress anywhere has a backendRef to a
virtualmcpserver Service. The Paseo app's own route (HTTPRoute paseo, parent
envoy-system/envoy-internal) points at opencode-paseo:6767, so remote clients
reach the daemon directly and never pass through the pod selected here; that was
checked before applying, by fingerprinting the live public endpoint (both / and
/mcp/agents answer from the daemon, `x-powered-by: Express`, 401 on the MCP path)
and by listing every pod the selector below matches (exactly one, the gateway).
Before it landed the gateway answered 406 in 5 ms from an unrelated pod.

Deliberately absent, so that adding them later is a decision and not an accident:

No rule for kubelet probes, and none is needed. This pod is probed over httpGet
/readyz and /health on the very port restricted above, from the node address.
The same shape has run for days on `flux-ops-backend`, whose pod is admitted only
from its proxy yet keeps httpGet readiness, liveness and startup probes passing
with ready=True and zero restarts -- so node-sourced probe traffic is admitted
here too. Re-check that reading before reusing this file on a cluster whose CNI
enforces differently.

No rule for metrics. No ServiceMonitor or PodMonitor selects a
`app=virtualmcpserver` pod, so nothing is scraped on 4483 and no monitor breaks.

No rule for the gateway operator: it reconciles CRs and does not call the proxy.

What this still does NOT contain: a process inside the opencode pod can dial the
daemon on 127.0.0.1:6767 with `PASEO_PASSWORD` and see all 42 tools, filtered or
not. Confining 6767 needs a second policy on the opencode pod, which default-denies
that pod's other port 4096 as well -- a port HTTPRoute opencode publishes to the
same envoy gateway -- plus a decision on kubelet probe sources. See
kubernetes/apps/llm/toolhive/README.md, "Exposure, and why the narrowing steps are
load-bearing".

