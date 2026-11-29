# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/toolhive/unifi-mcp/externalsecret.yaml`

Network-application API key created on the UniFi OS console and stored
by the user in the dedicated 1Password item (vault kubernetes).
NOTE: the pre-existing UNIFI_API_KEY field on the 'unifi' item is an
unrelated older key — do not wire it.


## `kubernetes/apps/llm/toolhive/unifi-mcp/mcpserver.yaml`

Toy ToolHive deployment: unifi-mcp is reachable at
  http://mcp-unifi-mcp-proxy.llm.svc.cluster.local:8080/mcp
(cluster-internal only; the ToolHive proxy runs unauthenticated because no
oidcConfigRef/authServerRef is set, and the stdio backend adds no auth of
its own -- the ClusterIP Service is the only gate, so keep everything in
this namespace unexposed until OIDC is configured on the proxy).

enuno/unifi-mcp-server v0.6.4, multi-arch index digest verified against
GHCR 2026-10-27. Third-party (Apache-2.0); no official Ubiquiti MCP
server exists.

The image speaks MCP over stdio by default; the ToolHive proxy presents
it as Streamable HTTP at /mcp. (The image can also serve HTTP natively,
but that mode requires its own bearer token; stdio keeps this toy to a
single credential -- the UniFi API key. stdio is single-client by
design, so replicas stay at 1.)

Membership in the group the search gateway aggregates (../vmcp). This only
labels membership: the direct mcp-unifi-mcp-proxy endpoint keeps working
exactly as before, and the gateway adds find_tool/call_tool on top.

Read-only: mutating tools are never registered, so they are absent
from tools/list entirely.

Console serves a self-signed cert; verification is off for this toy.
Upgrade path: mount the console CA PEM and set UNIFI_LOCAL_CA_FILE
with UNIFI_LOCAL_VERIFY_SSL=true instead.

Default profile is readOnlyRootFilesystem; the app wants
scratch space and writes (if anything) under /app/logs.

