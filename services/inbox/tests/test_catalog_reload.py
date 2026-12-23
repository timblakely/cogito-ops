import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "inbox"))

from inbox.catalog import Catalog  # noqa: E402
from inbox.dispatcher import Dispatcher  # noqa: E402
from inbox.intake import IntakeStore  # noqa: E402
from inbox.store import STATUS_HOLD, STATUS_ELIGIBLE, Store  # noqa: E402

CATALOG_JSON = json.dumps({"version": 1, "entries": [{
    "id": "ripgrep",
    "version": "14.1.1",
    "method": "mise-install",
    "sha256": "4" * 64,
    "target": "$HOME/.local/bin/rg",
}]})
UPDATED_CATALOG_JSON = CATALOG_JSON.replace("14.1.1", "14.20.0")


class IntakeBridge:
    def __init__(self, intake):
        self.intake = intake

    def pending(self):
        return [dict(row) for row in self.intake.pending()]

    def mirror(self, request_id, status, reason_code):
        self.intake.mirror_status(request_id, status, reason_code)


class ApproveEvaluator:
    def evaluate(self, request, entry):
        return SimpleNamespace(verdict="approve", reason_code="approved")


class EscalationLauncher:
    def find_session(self, request_id, kind):
        return None

    def create_session(self, title, prompt, request_id, kind, background=False):
        return {"structuredContent": {"id": f"agent-{request_id}-{kind}"}}


class CatalogReloadTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.path = Path(self.tempdir.name) / "approved-sources.json"
        self.path.write_text(CATALOG_JSON, encoding="utf-8")

    def make_dispatcher(self, intake=None):
        store = Store()
        self.addCleanup(store.close)
        intake = intake or IntakeStore()
        self.addCleanup(intake.close)
        return Dispatcher(
            store, Catalog.from_path(self.path), ApproveEvaluator(),
            EscalationLauncher(), "test", IntakeBridge(intake),
            catalog_path=str(self.path))

    def test_file_change_updates_catalog_and_epoch_between_ticks(self):
        dispatcher = self.make_dispatcher()
        dispatcher.run_once()
        previous = dispatcher.catalog
        self.path.write_text(UPDATED_CATALOG_JSON, encoding="utf-8")
        dispatcher.run_once()
        self.assertIsNot(dispatcher.catalog, previous)
        self.assertNotEqual(dispatcher.catalog.epoch, previous.epoch)
        self.assertEqual(dispatcher.catalog.get("ripgrep")["version"], "14.20.0")

    def test_malformed_update_keeps_last_known_good_catalog(self):
        dispatcher = self.make_dispatcher()
        dispatcher.run_once()
        previous = dispatcher.catalog
        self.path.write_text("not json", encoding="utf-8")
        with self.assertLogs("inbox", level="ERROR"):
            dispatcher.run_once()
        self.assertIs(dispatcher.catalog, previous)

    def test_epoch_change_between_gates_still_holds_request(self):
        intake = IntakeStore()
        request = {"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "need rg"}
        request_id, _, _ = intake.submit("coding", request)
        dispatcher = self.make_dispatcher(intake)
        dispatcher.import_intake()
        dispatcher.gate()
        self.assertEqual(dispatcher.store.get(request_id)["status"], STATUS_ELIGIBLE)
        self.path.write_text(UPDATED_CATALOG_JSON, encoding="utf-8")
        dispatcher.run_once()
        row = dispatcher.store.get(request_id)
        self.assertEqual(row["status"], STATUS_HOLD)
        self.assertEqual(row["reason_code"], "catalog_epoch_changed")


if __name__ == "__main__":
    unittest.main()
