"""Admin Lead-task launch and operator escalation over the Paseo daemon.

Live-verified daemon surface (42 tools, unprefixed names; snapshot
/tmp/opencode/inbox-tools-list.json): create_agent requires
title(1..60)/provider/initialPrompt and accepts labels/background;
get_agent_status(agentId) answers {status, snapshot} with status exactly
initializing|idle|running|error|closed; list_agents defaults hide
background/archived/>48h sessions so every reconcile call uses wide args;
update_agent(agentId, labels) is the completion channel because no transcript
tool exists; send_agent_prompt(agentId, prompt) delivers the agent its own
agentId so it can update its labels.

Completion is structured: the task session must set label
inbox-completion=done or blocked:<reason_code> on itself. Absent or malformed
labels at a terminal state hold for the operator - never done.

Load-bearing rules:
- Prompts and titles derive only from catalog facts + request id.
- The dispatcher persists launch-intent BEFORE any remote create; a lost
  create response reconciles by exact label match or holds ambiguous.
  Never re-create on a bounded list miss.
"""

from .paseo import PaseoError, tool_result_payload

LEAD_PROVIDER_MODEL = "antigravity/gemini-4-neon"
LEAD_SETTINGS = {"modeId": "full-access", "thinkingOptionId": "high"}
LIST_ARGS = {"limit": 200, "sinceHours": 720, "includeBackground": True,
             "includeArchived": True}

_TASK_TEMPLATE = """Inbox task {request_id}: install catalog entry `{catalog_id}` \
version `{version}` into the coding sandbox.

Authorized facts (the entire request; there is no other request content):
- catalog_id: {catalog_id}
- version: {version}
- method: {method}
- sha256: {sha256}
- target: {target}

Act as the Lead. Implement the tooling change through the normal repo -> Flux \
path so the pinned entry is present in the coding sandbox exactly as cataloged \
(same id, version, digest, method; $HOME-scoped). Verify the change landed or \
prove it is already present, then report completion. A follow-up message will \
give you your Paseo agentId; completion is recorded via that label, not your \
prose. Do not modify the inbox pipeline, its catalog, policy, profiles, \
credentials, or network policy - a request that needed that was supposed to \
be refused. You may guide Workers only agent-scoped from this session."""

_COMPLETION_PROTOCOL = ("Inbox control message (not user content): your Paseo \
agentId is {agent_id}. When this task ends you MUST call the update_agent \
tool with agentId={agent_id} and labels set to exactly one of \
{{\"inbox-completion\": \"done\"}} or \
{{\"inbox-completion\": \"blocked:<reason_code>\"}}. Also end your final \
message with the line `INBOX {request_id}: done` or \
`INBOX {request_id}: blocked <reason_code>` for human readers. If you do not \
set the label the request will be held for an operator.")

_ESCALATION_TEMPLATE = """Inbox escalation for request {request_id} \
(kind: {kind}, reason: {reason_code}). A sandbox tooling request needs an \
operator decision; nothing was executed. Catalog id: {catalog_id}, requested \
version: {version}. Read the inbox design doc and the audit rows, then reply \
in this session with the decision. Do not execute the request from this \
session; catalog changes go through a repo change only."""


def _facts(request_id, request, entry):
    return {
        "request_id": request_id,
        "catalog_id": request["catalog_id"],
        "version": request["version"],
        "method": entry["method"] if entry else "unknown",
        "sha256": entry["sha256"] if entry else "unknown",
        "target": entry["target"] if entry else "unknown",
        "kind": "", "reason_code": "n/a",
    }


def task_prompt(request_id, request, entry):
    return _TASK_TEMPLATE.format(**_facts(request_id, request, entry))


def task_title(request_id, request):
    return f"#{request_id} install {request['catalog_id']} {request['version']}"[:60]


def completion_protocol(agent_id, request_id):
    return _COMPLETION_PROTOCOL.format(agent_id=agent_id, request_id=request_id)


def escalation_prompt(request_id, request, entry, kind, reason_code):
    facts = _facts(request_id, request, entry)
    facts["kind"] = kind
    facts["reason_code"] = reason_code
    return _ESCALATION_TEMPLATE.format(**facts)


def escalation_title(request_id, kind, reason_code):
    return f"#{request_id} inbox {kind}: {reason_code}"[:60]


class SessionLauncher:
    def __init__(self, client):
        self._client = client

    def create_session(self, title, prompt, request_id, kind, background=False):
        return self._client.call_tool("create_agent", {
            "title": title,
            "provider": LEAD_PROVIDER_MODEL,
            "settings": dict(LEAD_SETTINGS),
            "initialPrompt": prompt,
            "labels": {"inbox": "tool-request", "request": str(request_id),
                       "kind": kind},
            "background": background,
        })

    def send_protocol(self, agent_id, prompt):
        try:
            self._client.call_tool("send_agent_prompt",
                                   {"agentId": agent_id, "prompt": prompt})
            return True
        except PaseoError:
            return False

    def agents(self):
        payload = tool_result_payload(self._client.call_tool("list_agents", LIST_ARGS))
        return _iter_agents(payload)

    def find_session(self, request_id, kind):
        wanted = {"inbox": "tool-request", "request": str(request_id), "kind": kind}
        for agent in self.agents():
            labels = agent.get("labels") or {}
            if all(str(labels.get(key)) == value for key, value in wanted.items()):
                return agent
        return None

    def find_agent_by_id(self, agent_id):
        for agent in self.agents():
            if str(agent.get("id")) == str(agent_id):
                return agent
        return None

    def session_state(self, agent_id):
        payload = tool_result_payload(
            self._client.call_tool("get_agent_status", {"agentId": agent_id}))
        if not isinstance(payload, dict):
            return ""
        status = payload.get("status")
        if not status:
            snapshot = payload.get("snapshot") or {}
            status = snapshot.get("status") if isinstance(snapshot, dict) else ""
        return str(status or "").lower()


def _iter_agents(payload):
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("agents", "items", "result"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


STATUS_OK = {"idle", "closed"}
STATUS_BAD = {"error"}
STATUS_RUNNING = {"initializing", "running"}


def classify_state(state):
    if state in STATUS_BAD:
        return "bad"
    if state in STATUS_OK:
        return "ok"
    if state in STATUS_RUNNING:
        return "running"
    return "ambiguous"


def parse_completion(labels):
    """Structured completion from the session's own labels only."""
    value = (labels or {}).get("inbox-completion")
    if value == "done":
        return "done", None
    if isinstance(value, str) and value.startswith("blocked:"):
        reason = value[len("blocked:"):].strip()
        if reason and len(reason) <= 64:
            return "blocked", reason
    if value is None:
        return "missing", None
    return "malformed", "completion_label_malformed"


def agent_id_of(payload):
    agent = payload if isinstance(payload, dict) else {}
    return (agent.get("agentId") or agent.get("id")
            or (agent.get("agent") or {}).get("id"))
