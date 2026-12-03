"""Sandbox-facing intake store: the ONLY database the API container touches.

The API pod-container and the dispatcher container share no secrets and no
authorization state. The API writes submissions here and reads back the
status/reason the dispatcher mirrored in; approvals, claims, sessions, and
the audit of transitions live exclusively in the dispatcher's own state
database on a different volume, which this container cannot see.
"""

import sqlite3
import threading
import time

from .canonical import canonical_hash

STATUS_SUBMITTED = "submitted"


class IntakeStore:
    def __init__(self, path=":memory:"):
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript("""
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY,
            principal TEXT NOT NULL,
            catalog_id TEXT NOT NULL,
            version TEXT NOT NULL,
            purpose TEXT NOT NULL,
            canonical_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            reason_code TEXT,
            replay_count INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            UNIQUE (principal, canonical_hash)
        );
        """)
        self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()

    def submit(self, principal, request):
        digest = canonical_hash({"principal": principal, **request})
        now = time.time()
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM requests WHERE principal=? AND canonical_hash=?",
                (principal, digest)).fetchone()
            if existing is not None:
                self._conn.execute(
                    "UPDATE requests SET replay_count=replay_count+1 WHERE id=?",
                    (existing["id"],))
                self._conn.commit()
                return existing["id"], digest, True
            cur = self._conn.execute(
                "INSERT INTO requests(principal,catalog_id,version,purpose,"
                "canonical_hash,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (principal, request["catalog_id"], request["version"],
                 request["purpose"], digest, STATUS_SUBMITTED, now, now))
            self._conn.commit()
            return cur.lastrowid, digest, False

    def get(self, request_id):
        with self._lock:
            return self._conn.execute("SELECT * FROM requests WHERE id=?",
                                      (request_id,)).fetchone()

    def get_for_principal(self, request_id, principal):
        row = self.get(request_id)
        return row if row is not None and row["principal"] == principal else None

    def pending(self):
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM requests WHERE status=? ORDER BY id",
                (STATUS_SUBMITTED,)).fetchall()

    def mirror_status(self, request_id, status, reason_code=None):
        with self._lock:
            self._conn.execute(
                "UPDATE requests SET status=?, reason_code=?, updated_at=? "
                "WHERE id=?", (status, reason_code, time.time(), request_id))
            self._conn.commit()
