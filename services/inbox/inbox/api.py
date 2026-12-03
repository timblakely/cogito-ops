"""Public intake API. The only coding-reachable surface, and the least
privileged process in the pipeline.

It authenticates via TokenReview (one RBAC grant), validates the schema, and
appends submissions to its own intake database. It holds no evaluator key, no
Paseo credential, no approval state: an attacker with full control of this
container can at most submit catalog-shaped requests and lie about the status
display. The internal lane (/internal/*) is shared only with the dispatcher
via a cluster-internal token; it exposes submissions and accepts status
mirrors, nothing else.
"""

import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .intake import IntakeStore
from .schema import RequestError, parse_request

MAX_BODY = 4096


class TokenReviewAuth:
    def __init__(self, token_file, allowlist, api_server="https://kubernetes.default.svc",
                 audience="toolbridge", timeout=5, ca_file=None):
        self._token_file = token_file
        self._allowlist = dict(allowlist)
        self._api_server = api_server.rstrip("/")
        self._audience = audience
        self._timeout = timeout
        self._ssl = (ssl.create_default_context(cafile=ca_file)
                     if ca_file else ssl.create_default_context())

    def principal(self, bearer):
        if not bearer:
            return None
        body = json.dumps({
            "apiVersion": "authentication.k8s.io/v1",
            "kind": "TokenReview",
            "spec": {"token": bearer, "audiences": [self._audience]},
        }).encode("utf-8")
        try:
            with open(self._token_file, "r", encoding="utf-8") as handle:
                sa_token = handle.read().strip()
        except OSError:
            return None
        req = urllib.request.Request(
            self._api_server + "/apis/authentication.k8s.io/v1/tokenreviews",
            data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + sa_token})
        try:
            with urllib.request.urlopen(req, timeout=self._timeout,
                                        context=self._ssl) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            return None
        status = payload.get("status") or {}
        if not status.get("authenticated"):
            return None
        username = (status.get("user") or {}).get("username") or status.get("username")
        return self._allowlist.get(username)


class RateLimiter:
    def __init__(self, rate_per_minute, burst):
        self._rate = rate_per_minute / 60.0
        self._burst = burst
        self._buckets = {}
        self._lock = threading.Lock()

    def allow(self, principal):
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(principal, (self._burst, now))
            tokens = min(self._burst, tokens + (now - last) * self._rate)
            allowed = tokens >= 1
            self._buckets[principal] = (tokens - 1 if allowed else tokens, now)
            return allowed


def make_handler(intake, auth, limiter, internal_auth, internal_user):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "inbox-intake"

        def log_message(self, fmt, *args):
            return

        def _send(self, code, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _bearer(self):
            header = self.headers.get("Authorization", "")
            return header[7:] if header.startswith("Bearer ") else ""

        def _principal(self):
            return auth.principal(self._bearer())

        def _internal(self):
            return internal_auth.principal(self._bearer()) == internal_user

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return None
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self):
            if self.path == "/healthz":
                self._send(200, {"ok": True})
                return
            if self.path == "/internal/pending":
                if not self._internal():
                    self._send(401, {"error": "unauthenticated"})
                    return
                self._send(200, {"requests": [dict(row) for row in intake.pending()]})
                return
            principal = self._principal()
            if principal is None:
                self._send(401, {"error": "unauthenticated"})
                return
            if not limiter.allow(principal):
                self._send(429, {"error": "rate_limited"})
                return
            prefix = "/v1/requests/"
            if not self.path.startswith(prefix) or not self.path[len(prefix):].isdigit():
                self._send(404, {"error": "not_found"})
                return
            row = intake.get_for_principal(int(self.path[len(prefix):]), principal)
            if row is None:
                self._send(404, {"error": "not_found"})
                return
            self._send(200, {
                "request_id": row["id"],
                "status": row["status"],
                "reason_code": row["reason_code"],
                "catalog_id": row["catalog_id"],
                "version": row["version"],
            })

        def do_POST(self):
            if self.path == "/internal/status":
                if not self._internal():
                    self._send(401, {"error": "unauthenticated"})
                    return
                try:
                    body = self._read_json()
                    intake.mirror_status(int(body["request_id"]),
                                         str(body["status"])[:40],
                                         str(body["reason_code"])[:64])
                except (TypeError, ValueError, KeyError, json.JSONDecodeError):
                    self._send(400, {"error": "bad_body"})
                    return
                self._send(200, {"ok": True})
                return
            if self.path != "/v1/requests":
                self._send(404, {"error": "not_found"})
                return
            principal = self._principal()
            if principal is None:
                self._send(401, {"error": "unauthenticated"})
                return
            if not limiter.allow(principal):
                self._send(429, {"error": "rate_limited"})
                return
            try:
                payload = self._read_json()
                if payload is None:
                    self._send(400, {"error": "bad_body"})
                    return
                request = parse_request(payload)
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send(400, {"error": "invalid_json"})
                return
            except RequestError as error:
                self._send(422, {"error": str(error.code)})
                return
            request_id, _, replay = intake.submit(principal, request)
            self._send(200 if replay else 201, {
                "request_id": request_id,
                "status": "submitted",
                "deduplicated": replay,
            })

    return Handler


def serve(intake, auth, internal_auth, internal_user, host="0.0.0.0", port=8443,
          rate_per_minute=6, burst=3):
    state = RateLimiter(rate_per_minute, burst)
    handler = make_handler(intake, auth, state, internal_auth, internal_user)
    return ThreadingHTTPServer((host, port), handler)
