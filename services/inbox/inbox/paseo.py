"""Minimal MCP-over-HTTP client for the admin Paseo daemon.

Live-verified (2026-12-03): streamable-HTTP at /mcp/agents, Bearer server
password, SSE `data:` bodies, NO Mcp-Session-Id header, Service-DNS Host
header accepted (PASEO_HOSTNAMES). Tool names are unprefixed and fixed:
create_agent, list_agents, get_agent_status, update_agent, send_agent_prompt.
call_tool raises PaseoDefinitive when the daemon rejected or mishandled the
call (no state change possible) and plain PaseoError for timeouts/transport
failures where the outcome is unknown - the dispatcher must never assume a
create failed in that second case.
"""

import json
import urllib.error
import urllib.request


class PaseoError(Exception):
    """Outcome unknown: timeout/transport. Callers must reconcile, not retry."""


class PaseoDefinitive(PaseoError):
    """The daemon processed the call and refused it: no side effect happened."""


class PaseoClient:
    def __init__(self, url, bearer, timeout=30):
        self._url = url
        self._bearer = bearer
        self._timeout = timeout
        self._initialized = False
        self._session_id = None
        self._tools = None

    def _post(self, payload, method=None):
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + self._bearer,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        req = urllib.request.Request(self._url, data=json.dumps(payload).encode("utf-8"),
                                     headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                if method == "notifications/initialized":
                    return {}
                sid = resp.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                return _decode_body(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")[:400]
            if 400 <= error.code < 500:
                raise PaseoDefinitive(
                    f"paseo daemon http {error.code}: {body}") from error
            raise PaseoError(f"paseo daemon http {error.code}: {body}") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise PaseoError(f"paseo daemon unreachable: {error}") from error

    def _rpc(self, method, params=None, notify=False):
        payload = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            payload["params"] = params
        if notify:
            del payload["id"]
        response = self._post(payload, method=method)
        if "error" in response:
            code = (response["error"] or {}).get("code")
            if code in (-32600, -32601, -32602):
                raise PaseoDefinitive(f"paseo {method} rejected: {response['error']}")
            raise PaseoError(f"paseo {method} error: {response['error']}")
        return response.get("result", {})

    def initialize(self):
        if self._initialized:
            return
        self._rpc("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "inbox-dispatcher", "version": "1"},
        })
        self._rpc("notifications/initialized", notify=True)
        listed = self._rpc("tools/list")
        self._tools = {tool["name"]: tool for tool in listed.get("tools", [])}
        self._initialized = True

    def call_tool(self, name, arguments):
        self.initialize()
        if name not in self._tools:
            raise PaseoDefinitive(f"paseo daemon does not expose tool {name!r}; "
                                  f"available: {sorted(self._tools)[:24]}")
        return self._rpc("tools/call", {"name": name, "arguments": arguments})


def _decode_body(body):
    body = body.strip()
    if body.startswith("{"):
        return json.loads(body)
    for line in body.splitlines():
        if line.startswith("data:"):
            chunk = line[5:].strip()
            if chunk:
                return json.loads(chunk)
    raise PaseoError("paseo daemon returned an undecodable body")


def tool_result_payload(result):
    if result.get("isError"):
        raise PaseoError(f"paseo tool returned an error: {str(result)[:300]}")
    content = result.get("structuredContent")
    if content is not None:
        return content
    for part in result.get("content", []):
        if part.get("type") == "text":
            try:
                return json.loads(part["text"])
            except json.JSONDecodeError:
                return {"text": part["text"]}
    return {}
