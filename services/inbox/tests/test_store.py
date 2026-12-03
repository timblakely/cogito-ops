import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "inbox"))

from inbox.canonical import canonical_hash  # noqa: E402
from inbox.store import (STATUS_DONE, STATUS_SUBMITTED, Store,  # noqa: E402
                         StaleFence)

REQ = {"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "need rg"}
EPOCH = "e" * 64


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.close)

    def test_identical_replay_dedupes_and_counts(self):
        first, digest, replay = self.store.submit("coding", REQ, EPOCH)
        self.assertFalse(replay)
        second, digest2, replay2 = self.store.submit("coding", REQ, EPOCH)
        self.assertTrue(replay2)
        self.assertEqual((first, digest), (second, digest2))
        self.assertEqual(self.store.get(first)["replay_count"], 1)
        outcomes = [row["outcome"] for row in self.store.audit_rows(first)]
        self.assertIn("replay", outcomes)

    def test_different_principal_is_a_separate_request(self):
        a, _, _ = self.store.submit("coding", REQ, EPOCH)
        b, _, replay = self.store.submit("other", REQ, EPOCH)
        self.assertNotEqual(a, b)
        self.assertFalse(replay)

    def test_one_byte_edit_is_a_different_canonical_hash(self):
        _, digest, _ = self.store.submit("coding", REQ, EPOCH)
        edited = dict(REQ, purpose="need rg.")
        self.assertNotEqual(digest, canonical_hash({"principal": "coding", **edited}))

    def test_claim_and_finalize_fence_disciplines(self):
        rid, _, _ = self.store.submit("coding", REQ, EPOCH)
        fence1 = self.store.claim(rid, "disp-A")
        fence2 = self.store.claim(rid, "disp-B")
        self.assertGreater(fence2, fence1)
        with self.assertRaises(StaleFence):
            self.store.finalize(rid, fence1, STATUS_DONE, "clobber")
        self.store.finalize(rid, fence2, STATUS_DONE, "ok")
        self.assertEqual(self.store.get(rid)["status"], STATUS_DONE)

    def test_audit_is_append_only_at_the_storage_layer(self):
        rid, _, _ = self.store.submit("coding", REQ, EPOCH)
        row = self.store.audit_rows(rid)[0]
        with self.assertRaises(Exception):
            self.store._conn.execute("UPDATE audit SET outcome='x' WHERE seq=?",
                                     (row["seq"],))
        with self.assertRaises(Exception):
            self.store._conn.execute("DELETE FROM audit WHERE seq=?", (row["seq"],))
        self.store._conn.rollback()

    def test_active_approval_requires_matching_hash_and_epoch(self):
        rid, digest, _ = self.store.submit("coding", REQ, EPOCH)
        self.store.record_verdict(rid, digest, EPOCH, "approve", "ok")
        self.assertIsNotNone(self.store.active_approval(rid, digest, EPOCH))
        self.assertIsNone(self.store.active_approval(rid, digest, "f" * 64))
        self.assertIsNone(self.store.active_approval(rid, "a" * 64, EPOCH))

    def test_status_read_is_owner_scoped(self):
        rid, _, _ = self.store.submit("coding", REQ, EPOCH)
        self.assertIsNone(self.store.get_for_principal(rid, "peeker"))
        self.assertIsNotNone(self.store.get_for_principal(rid, "coding"))

    def test_pending_filters_by_status(self):
        rid, _, _ = self.store.submit("coding", REQ, EPOCH)
        self.assertEqual([r["id"] for r in self.store.pending([STATUS_SUBMITTED])],
                         [rid])
        self.store.set_status(rid, STATUS_DONE)
        self.assertEqual(self.store.pending([STATUS_SUBMITTED]), [])
    def test_import_request_recomputes_hash_ignoring_intake(self):
        digest, new = self.store.import_request(
            77, "coding", {"catalog_id": "x", "version": "1", "purpose": "p"}, EPOCH)
        self.assertTrue(new)
        from inbox.canonical import canonical_hash
        self.assertEqual(digest, canonical_hash(
            {"principal": "coding", "catalog_id": "x", "version": "1", "purpose": "p"}))
        self.assertEqual(self.store.get(77)["canonical_hash"], digest)
        self.assertEqual(self.store.get(77)["id"], 77)
        digest2, new2 = self.store.import_request(
            77, "coding", {"catalog_id": "x", "version": "1", "purpose": "p"}, EPOCH)
        self.assertFalse(new2)
        self.assertEqual(digest2, digest)


if __name__ == "__main__":
    unittest.main()
