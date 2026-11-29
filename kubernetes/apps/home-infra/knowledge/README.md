# Knowledge corpus

`knowledge` is the shared RAG service for workstation agents and Open WebUI. It no longer
keeps the GPU LLM deployment untouched: the standalone CPU
`knowledge-embeddings` vLLM lane was retired in October 2026 pending a RAG
redesign, so `EMBEDDING_URL` must be repointed (for example at the `llm`
namespace BGE-M3 lane) before embedding operations work again - until then
ingestion succeeds and embedding-dependent queries fail. Text extraction runs on
its own CPU sidecar, `knowledge-tika` (`http://knowledge-tika:9998/tika`,
apache/tika 3.2.2), which is unaffected by the embedding retirement.

## Sources

Add approved web roots to `app/sources.yaml`; the scheduled ingestion job uses
the internal Firecrawl API and updates only changed content. Do not commit large
documents. Place them in the OpenCloud **RAG Inbox** and configure the
`knowledge` 1Password item with the OpenCloud WebDAV credentials before enabling
file ingestion.

## Required 1Password item

Create an item named `knowledge` containing the OpenCloud WebDAV URL, username,
and password/token. The service also requires Pocket ID to issue tokens with a
`knowledge-readers` or `knowledge-admins` group claim.

## Workstation agent wiring

Configure a workstation agent to use the self-hosted web stack for live research.
The examples below are the workstation Hermes client's config files, kept as the
worked example; the in-cluster OpenCode deployment reaches the same stack through
its own MCP tooling.

```yaml
# ~/.hermes/config.yaml
web:
  search_backend: searxng
  extract_backend: firecrawl
```

```sh
# ~/.hermes/.env
FIRECRAWL_API_URL=https://firecrawl.<internal-domain>
```

Then add the persistent knowledge corpus as an OAuth-protected MCP server. Use
the client ID created for `knowledge-mcp` in Pocket ID; the fixed callback port
must remain `37949` because it is registered with Pocket ID.

```yaml
# ~/.hermes/config.yaml
mcp_servers:
  knowledge:
    url: https://knowledge.<internal-domain>/mcp
    auth: oauth
    oauth:
      client_id: "<Pocket-ID knowledge-mcp client ID>"
      redirect_port: 37949
      scope: "openid profile email groups knowledge.read"
```

Complete the initial browser login, then verify the connection:

```sh
# workstation Hermes client; any agent with an MCP client does the same dance
hermes mcp login knowledge
hermes mcp test knowledge
```

The agent can then use `knowledge_search` for the persistent corpus, while
`web_search` and `web_extract` continue to use SearXNG and Firecrawl for live
web research.
