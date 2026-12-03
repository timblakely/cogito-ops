"""Durable inbox state with single-claimant claims and an append-only audit.

Design notes that are load-bearing, not incidental:
- The dispatcher is a singleton, so an embedded single-writer database is the
  minimal durable primitive here; the same DDL ports to CNPG unchanged. This is
  a deliberate "don't overbuild" simplification the operator can reverse.
- Approvals are bound to the request's exact canonical hash AND the catalog
  epoch at approval time; if either changes the standing authorization no
  longer holds and the request must hold, never dispatch.
- Claims are single-claimant with a monotonically increasing fence token; a
  finalize carrying a stale fence is refused, so a restarted dispatcher can
  never clobber a claim it no longer owns.
- The audit table has UPDATE and DELETE triggers that abort, making it
  append-only at the storage layer, not just by convention.
- An identical replay is deduped to the same request id and flagged; it is not
  silently re-run.
"""

import sqlite3
import threading
import time

from .canonical import canonical_hash

STATUS_SUBMITTED = "submitted"
STATUS_ELIGIBLE = "eligible"
STATUS_RELEASED = "released"
STATUS_DISPATCHED = "dispatched"
STATUS_DONE = "done"
STATUS_HOLD = "operator-held"
STATUS_POLICY_DENY = "policy-deny"
STATUS_EVALUATOR_DENY = "evaluator-deny"
STATUS_EXPIRED_HOLD = "expired-hold"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    principal TEXT NOT NULL,
    catalog_id TEXT NOT NULL,
    version TEXT NOT NULL,
    purpose TEXT NOT NULL,
    canonical_hash TEXT NOT NULL,
    catalog_epoch TEXT NOT NULL,
    status TEXT NOT NULL,
    reason_code TEXT,
    replay_count INTEGER NOT NULL DEFAULT 0,
    mirrored_status TEXT NOT NULL DEFAULT '',
    mirrored_reason TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (principal, canonical_hash)
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES requests(id),
    verdict TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    canonical_hash TEXT NOT NULL,
    catalog_epoch TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS claims (
    request_id INTEGER PRIMARY KEY REFERENCES requests(id),
    claimant TEXT NOT NULL,
    fence INTEGER NOT NULL,
    claimed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    request_id INTEGER NOT NULL REFERENCES requests(id),
    label TEXT NOT NULL,
    session_id TEXT NOT NULL,
    intent_state TEXT NOT NULL DEFAULT 'confirmed',
    created_at REAL NOT NULL,
    PRIMARY KEY (request_id, label)
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY,
    request_id INTEGER,
    principal TEXT,
    canonical_hash TEXT,
    rule TEXT,
    verdict TEXT,
    approval_id INTEGER,
    fence INTEGER,
    outcome TEXT,
    created_at REAL NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
"""


class StaleFence(Exception):
    pass


def _locked(method):
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    wrapper.__name__ = method.__name__
    return wrapper


class Store:
    def __init__(self, path=":memory:"):
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        columns = [row["name"] for row in self._conn.execute(
            "PRAGMA table_info(sessions)")]
        if "intent_state" not in columns or "label" not in columns[:2]:
            self._conn.executescript("DROP TABLE sessions;\n" + _SCHEMA)
        self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()

    def __enter__(self):
        self._lock.acquire()
        return self

    def __exit__(self, *args):
        self._lock.release()

    def _now(self):
        return time.time()

    @_locked
    def submit(self, principal, request, catalog_epoch):
        digest = canonical_hash({"principal": principal, **request})
        now = self._now()
        existing = self._conn.execute(
            "SELECT id, replay_count FROM requests WHERE principal=? AND canonical_hash=?",
            (principal, digest)).fetchone()
        if existing is not None:
            self._conn.execute(
                "UPDATE requests SET replay_count=replay_count+1 WHERE id=?",
                (existing["id"],))
            self._audit(existing["id"], principal, digest, "F02", "dedupe",
                        None, None, "replay")
            self._conn.commit()
            return existing["id"], digest, True
        cur = self._conn.execute(
            "INSERT INTO requests(principal,catalog_id,version,purpose,canonical_hash,"
            "catalog_epoch,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (principal, request["catalog_id"], request["version"], request["purpose"],
             digest, catalog_epoch, STATUS_SUBMITTED, now, now))
        request_id = cur.lastrowid
        self._audit(request_id, principal, digest, "submit", None, None, None,
                    STATUS_SUBMITTED)
        self._conn.commit()
        return request_id, digest, False

    @_locked
    def get(self, request_id):
        return self._conn.execute(
            "SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()

    def import_request(self, request_id, principal, request, catalog_epoch):
        digest = canonical_hash({"principal": principal, **request})
        now = self._now()
        existing = self._conn.execute("SELECT id FROM requests WHERE id=?",
                                      (request_id,)).fetchone()
        if existing is not None:
            return digest, False
        self._conn.execute(
            "INSERT INTO requests(id,principal,catalog_id,version,purpose,"
            "canonical_hash,catalog_epoch,status,mirrored_status,created_at,"
            "updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (request_id, principal, request["catalog_id"], request["version"],
             request["purpose"], digest, catalog_epoch, STATUS_SUBMITTED, "",
             now, now))
        self._audit(request_id, principal, digest, "intake-import", None, None,
                    None, STATUS_SUBMITTED)
        self._conn.commit()
        return digest, True

    def unmirrored(self):
        return self._conn.execute(
            "SELECT * FROM requests WHERE mirrored_status <> status").fetchall()

    def mark_mirrored(self, request_id, status, reason_code):
        self._conn.execute(
            "UPDATE requests SET mirrored_status=?, mirrored_reason=? WHERE id=?",
            (status, reason_code, request_id))
        self._conn.commit()

    @_locked
    def get_for_principal(self, request_id, principal):
        row = self.get(request_id)
        return row if row is not None and row["principal"] == principal else None

    @_locked
    def set_status(self, request_id, status):
        self._conn.execute("UPDATE requests SET status=?, updated_at=? WHERE id=?",
                           (status, self._now(), request_id))
        self._conn.commit()

    @_locked
    def record_verdict(self, request_id, canonical_hash, catalog_epoch, verdict, reason_code):
        cur = self._conn.execute(
            "INSERT INTO approvals(request_id,verdict,reason_code,canonical_hash,"
            "catalog_epoch,created_at) VALUES(?,?,?,?,?,?)",
            (request_id, verdict, reason_code, canonical_hash, catalog_epoch, self._now()))
        approval_id = cur.lastrowid
        self._conn.execute("UPDATE requests SET updated_at=? WHERE id=?",
                           (self._now(), request_id))
        self._conn.commit()
        self._audit(request_id, None, canonical_hash, "evaluator", verdict, approval_id,
                    None, reason_code)
        return approval_id

    @_locked
    def active_approval(self, request_id, canonical_hash, catalog_epoch):
        return self._conn.execute(
            "SELECT * FROM approvals WHERE request_id=? AND canonical_hash=? "
            "AND catalog_epoch=? AND verdict='approve' ORDER BY id DESC LIMIT 1",
            (request_id, canonical_hash, catalog_epoch)).fetchone()

    @_locked
    def claim(self, request_id, claimant):
        now = self._now()
        existing = self._conn.execute(
            "SELECT fence FROM claims WHERE request_id=?", (request_id,)).fetchone()
        if existing is None:
            fence = 1
            self._conn.execute(
                "INSERT INTO claims(request_id,claimant,fence,claimed_at) VALUES(?,?,?,?)",
                (request_id, claimant, fence, now))
        else:
            fence = existing["fence"] + 1
            self._conn.execute(
                "UPDATE claims SET claimant=?, fence=?, claimed_at=? WHERE request_id=?",
                (claimant, fence, now, request_id))
        self._conn.commit()
        return fence

    @_locked
    def finalize(self, request_id, fence, status, outcome, rule=None, verdict=None):
        cur = self._conn.execute(
            "UPDATE requests SET status=?, reason_code=?, updated_at=? WHERE id=? AND "
            "EXISTS (SELECT 1 FROM claims WHERE request_id=? AND fence=?)",
            (status, outcome, self._now(), request_id, request_id, fence))
        if cur.rowcount != 1:
            raise StaleFence(f"claim for request {request_id} fence {fence} is stale")
        row = self.get(request_id)
        self._audit(request_id, row["principal"], row["canonical_hash"], rule, verdict,
                    None, fence, outcome)
        self._conn.commit()

    @_locked
    def record_session(self, request_id, label, session_id):
        self._conn.execute(
            "INSERT INTO sessions(request_id,label,session_id,intent_state,created_at)"
            " VALUES(?,?,?, 'confirmed', ?) "
            "ON CONFLICT(request_id, label) DO UPDATE SET session_id=excluded.session_id, "
            "intent_state='confirmed', created_at=excluded.created_at",
            (request_id, label, str(session_id), self._now()))
        self._conn.commit()

    @_locked
    def record_intent(self, request_id, label):
        """Persist the intent to launch BEFORE the remote create. The placeholder
        row makes a lost create response visible on restart: reconcile by exact
        label match or hold ambiguous, never blindly create again."""
        self._conn.execute(
            "INSERT INTO sessions(request_id,label,session_id,intent_state,created_at)"
            " VALUES(?,?,?, 'intent', ?) "
            "ON CONFLICT(request_id, label) DO UPDATE SET intent_state='intent', "
            "created_at=excluded.created_at",
            (request_id, label, "", self._now()))
        self._conn.commit()

    @_locked
    def confirm_session(self, request_id, label, session_id):
        self._conn.execute(
            "UPDATE sessions SET session_id=?, intent_state='confirmed' "
            "WHERE request_id=? AND label=?", (str(session_id), request_id, label))
        self._conn.commit()

    @_locked
    def abandon_intent(self, request_id, label):
        """Drop an intent placeholder when the daemon definitively rejected the
        create (schema/auth rejection). Never used for timeouts."""
        self._conn.execute(
            "DELETE FROM sessions WHERE request_id=? AND label=? AND "
            "intent_state='intent'", (request_id, label))
        self._conn.commit()

    @_locked
    def get_session(self, request_id, label):
        return self._conn.execute(
            "SELECT * FROM sessions WHERE request_id=? AND label=?",
            (request_id, label)).fetchone()

    @_locked
    def pending(self, statuses):
        placeholders = ",".join("?" for _ in statuses)
        return self._conn.execute(
            f"SELECT * FROM requests WHERE status IN ({placeholders}) ORDER BY id",
            tuple(statuses)).fetchall()

    def _audit(self, request_id, principal, canonical_hash, rule, verdict, approval_id,
               fence, outcome):
        self._conn.execute(
            "INSERT INTO audit(request_id,principal,canonical_hash,rule,verdict,"
            "approval_id,fence,outcome,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (request_id, principal, canonical_hash, rule, verdict, approval_id, fence,
             outcome, self._now()))

    @_locked
    def audit_rows(self, request_id):
        return self._conn.execute(
            "SELECT * FROM audit WHERE request_id=? ORDER BY seq", (request_id,)).fetchall()
