#!/usr/bin/env python3
from datetime import datetime, timezone
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3


ACTIVE = ("queued", "dispatching", "dispatched", "running", "needs-inspection")
FIELDS = {"target", "authorization", "image", "source_revision", "snapshot_sha256", "expected_image"}


def policy():
    return json.loads(Path(os.environ.get("HANDOFF_POLICY", "/config/policy.json")).read_text())


def validate(payload, rules=None):
    rules = rules if rules is not None else policy()
    if set(payload) != FIELDS or not all(isinstance(v, str) for v in payload.values()):
        raise ValueError("expected exactly the typed rollout fields")
    target = rules["targets"].get(payload["target"])
    if not target or payload["authorization"] != target["authorization"]:
        raise ValueError("target is not authorized")
    if "expires" in target:
        expiration = target["expires"]
        if not isinstance(expiration, str) or not expiration:
            raise ValueError("target expiry must be a timezone-aware timestamp")
        try:
            expiration = datetime.fromisoformat(expiration)
        except ValueError:
            raise ValueError("target expiry must be a timezone-aware timestamp") from None
        if expiration.tzinfo is None or expiration.utcoffset() is None:
            raise ValueError("target expiry must be a timezone-aware timestamp")
        if datetime.now(timezone.utc) >= expiration:
            raise ValueError("target authorization has expired")
    if not re.fullmatch(re.escape(target["repository"]) + r"@sha256:[a-f0-9]{64}", payload["image"]):
        raise ValueError("image must be a digest in the target's authorized repository")
    if not re.fullmatch(r"[a-f0-9]{40}", payload["source_revision"]):
        raise ValueError("source revision must be a full commit SHA")
    if not re.fullmatch(r"[a-f0-9]{64}", payload["snapshot_sha256"]):
        raise ValueError("snapshot SHA256 is required")
    if not re.fullmatch(r"[a-z0-9./:_-]+@sha256:[a-f0-9]{64}", payload["expected_image"]):
        raise ValueError("expected image must be digest-pinned")
    return target


class Queue:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, target TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, session TEXT, result TEXT, created TEXT NOT NULL)")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def decode(row):
        if row is None:
            return None
        row = dict(row)
        row["payload"] = json.loads(row["payload"])
        row["result"] = json.loads(row["result"]) if row["result"] else None
        return row

    def get(self, id):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM requests WHERE id=?", (id,)).fetchone())

    def submit(self, payload):
        validate(payload)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        id = hashlib.sha256(canonical.encode()).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM requests WHERE id=?", (id,)).fetchone()
            if row:
                return self.decode(row)
            busy = db.execute("SELECT id FROM requests WHERE target=? AND status IN (?,?,?,?,?)", (payload["target"], *ACTIVE)).fetchone()
            if busy:
                raise ValueError("target already has an active request: " + busy["id"])
            if db.execute("SELECT count(*) FROM requests").fetchone()[0] >= 10000:
                raise ValueError("request journal is full; administrator maintenance required")
            db.execute("INSERT INTO requests VALUES (?,?,?,?,NULL,NULL,?)", (id, payload["target"], canonical, "queued", datetime.now(timezone.utc).isoformat()))
        return self.get(id)

    def next(self):
        with self.connect() as db:
            return self.decode(db.execute("SELECT * FROM requests WHERE status IN ('queued','dispatching') ORDER BY created LIMIT 1").fetchone())

    def transition(self, id, expected, status, result=None, session=None):
        allowed = {("queued", "dispatching"), ("dispatching", "dispatched"),
                   ("dispatched", "running"), ("dispatching", "running"), ("running", "succeeded"),
                   ("running", "needs-inspection"), ("dispatching", "failed"), ("queued", "failed"),
                   ("dispatching", "needs-inspection"), ("dispatched", "needs-inspection"),
                   ("needs-inspection", "failed"), ("needs-inspection", "succeeded")}
        if (expected, status) not in allowed:
            raise ValueError("invalid request transition")
        if expected == "needs-inspection" and not (isinstance(result, dict) and isinstance(result.get("inspection_evidence"), str) and result["inspection_evidence"].strip()):
            raise ValueError("resolving an ambiguous request requires administrator inspection evidence")
        with self.connect() as db:
            changed = db.execute("UPDATE requests SET status=?, result=?, session=COALESCE(?,session) WHERE id=? AND status=?",
                                 (status, json.dumps(result) if result is not None else None, session, id, expected)).rowcount
            if changed != 1:
                raise ValueError("request already claimed or state changed; inspect before retrying")
        return self.get(id)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def respond(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self):
        if self.path == "/healthz" and self.command == "GET":
            return self.respond(200, {"ok": True})
        admin = self.path.startswith("/admin/")
        role = "admin" if admin else "coding"
        token = Path(f"/tokens/{role}").read_text().strip()
        if not token or not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
            return self.respond(401, {"error": "unauthorized"})
        size = int(self.headers.get("Content-Length", "0"))
        if size < 0 or size > 16384:
            return self.respond(413, {"error": "request too large"})
        body = json.loads(self.rfile.read(size)) if size else None
        queue = self.server.queue
        if self.command == "POST" and self.path == "/v1/rollouts":
            return self.respond(200, queue.submit(body))
        if self.command == "GET" and self.path == "/admin/next":
            return self.respond(200, queue.next())
        match = re.fullmatch(r"/(v1/rollouts|admin/requests)/([a-f0-9]{64})", self.path)
        if match and self.command == "GET":
            row = queue.get(match[2])
            return self.respond(200 if row else 404, row or {"error": "not found"})
        if match and admin and self.command == "POST":
            return self.respond(200, queue.transition(match[2], **body))
        self.respond(404, {"error": "not found"})

    def dispatch(self):
        try:
            self.handle_request()
        except (ValueError, TypeError, KeyError) as error:
            self.respond(400, {"error": str(error)})
        except Exception:
            self.respond(500, {"error": "internal error"})

    do_GET = dispatch
    do_POST = dispatch


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    server.queue = Queue(os.environ.get("HANDOFF_DATABASE", "/state/requests.sqlite3"))
    server.serve_forever()
