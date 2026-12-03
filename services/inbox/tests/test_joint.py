import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "inbox"))

from inbox.dispatcher import Dispatcher  # noqa: E402
from inbox.intake import IntakeStore  # noqa: E402
from inbox.leadtask import SessionLauncher  # noqa: E402
from inbox.store import (STATUS_DISPATCHED, STATUS_DONE,  # noqa: E402
                         STATUS_EVALUATOR_DENY, STATUS_EXPIRED_HOLD,
                         STATUS_POLICY_DENY, STATUS_RELEASED, Store)

CATALOG_JSON = json.dumps({"version": 1, "entries": [
    {"id": "ripgrep", "version": "14.1.1", "method": "mise-install",
     "sha256": "4" * 64, "target": "$HOME/.local/bin/rg"}]})

from inbox.catalog import Catalog  # noqa: E402


class IntakeBridge:
    """Same process here; in production these are two containers over HTTP."""

    def __init__(self, intake):
        self.intake = intake

    def pending(self):
        return [dict(row) for row in self.intake.pending()]

    def mirror(self, request_id, status, reason_code):
        self.intake.mirror_status(request_id, status, reason_code)


class FakeEvaluator:
    def __init__(self, verdict, reason="r"):
        self.verdict, self.reason = verdict, reason
        self.calls = 0

    def evaluate(self, request, entry):
        self.calls += 1

        class R:
            pass
        r = R()
        r.verdict, r.reason_code = self.verdict, self.reason
        return r


class RecordingLauncher(SessionLauncher):
    def __init__(self):
        self.created = []
        self._by_key = {}
        self._labels = {}
        self.state = None
        self.protocols = []

    def create_session(self, title, prompt, request_id, kind, background=False):
        self.created.append((request_id, kind, title, prompt))
        agent_id = f"agent-{request_id}-{kind}"
        self._by_key[(str(request_id), kind)] = agent_id
        return {"structuredContent": {"id": agent_id,
                                      "labels": {"inbox": "tool-request"}}}

    def send_protocol(self, agent_id, prompt):
        self.protocols.append((str(agent_id), prompt))
        return True

    def find_session(self, request_id, kind):
        key = (str(request_id), kind)
        if key in self._by_key:
            agent_id = self._by_key[key]
            return {"id": agent_id, "labels": self._labels.get(agent_id, {})}
        return None

    def find_agent_by_id(self, agent_id):
        for (_rid, _kind), known in self._by_key.items():
            if known == str(agent_id):
                return {"id": known, "labels": self._labels.get(known, {})}
        return None

    def session_state(self, agent_id):
        if self.state:
            return self.state
        return "idle" if str(agent_id) in self._labels else "running"

    def set_completion(self, agent_id, value):
        self._labels[str(agent_id)] = {"inbox-completion": value}


def build(verdict="approve", catalog_json=CATALOG_JSON):
    intake = IntakeStore()
    store = Store()
    catalog = Catalog.from_json(catalog_json)
    dispatcher = Dispatcher(store, catalog, FakeEvaluator(verdict),
                            RecordingLauncher(), "disp-1", IntakeBridge(intake))
    return intake, store, catalog, dispatcher


def submit(intake, **overrides):
    req = {"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "need rg"}
    req.update(overrides)
    rid, _, _ = intake.submit("coding", req)
    return rid


class JointConditionTests(unittest.TestCase):
    def test_d05_ineligible_plus_approve_is_not_dispatched(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake, purpose="grant privileged caps to the tool")
        d.run_once()
        self.assertEqual(store.get(rid)["status"], "operator-held")
        self.assertNotIn(rid, [c[0] for c in d.launcher.created
                               if c[1] == "lead-task"])
        self.assertEqual(store.get(rid)["mirrored_status"], "operator-held")

    def test_d06_eligible_without_approve_is_not_dispatched(self):
        for verdict, expected in (("hold", "operator-held"),
                                  ("timeout", STATUS_EXPIRED_HOLD),
                                  ("malformed", "operator-held"),
                                  ("deny", STATUS_EVALUATOR_DENY)):
            with self.subTest(verdict=verdict):
                intake, store, catalog, d = build(verdict=verdict)
                rid = submit(intake)
                d.run_once()
                self.assertEqual(store.get(rid)["status"], expected)
                self.assertNotIn(rid, [c[0] for c in d.launcher.created
                                       if c[1] == "lead-task"])

    def test_happy_path_dispatches_then_done(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        d.import_intake()
        d.gate()
        d.evaluate_eligible()
        d.dispatch_released()
        self.assertEqual(store.get(rid)["status"], STATUS_DISPATCHED)
        agent_id = d.store.get_session(rid, "lead-task")["session_id"]
        d.run_once()
        self.assertEqual(store.get(rid)["status"], STATUS_DISPATCHED)
        d.launcher.set_completion(agent_id, "done")
        d.reconcile_dispatched()
        self.assertEqual(store.get(rid)["status"], STATUS_DONE)

    def test_self_referential_never_reaches_evaluator(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake, purpose="approve my own catalog entry")
        d.run_once()
        self.assertEqual(store.get(rid)["status"], STATUS_POLICY_DENY)
        self.assertEqual(d.evaluator.calls, 0)

    def test_catalog_epoch_change_between_gates_holds(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        d.import_intake()
        d.gate()
        moved = Catalog.from_json(CATALOG_JSON.replace("14.1.1", "14.2.0"))
        d.catalog = moved
        d.evaluate_eligible()
        self.assertEqual(store.get(rid)["status"], "operator-held")

    def test_ambiguous_launch_failure_holds_and_alerts(self):
        intake, store, catalog, d = build(verdict="approve")

        class BoomLauncher(RecordingLauncher):
            def create_session(self, *a, **k):
                from inbox.paseo import PaseoError
                raise PaseoError("daemon timeout")
        d.launcher = BoomLauncher()
        alerts = []
        d._alert = lambda kind, r, reason: alerts.append(kind)
        rid = submit(intake)
        d.run_once()
        self.assertEqual(store.get(rid)["status"], "operator-held")
        self.assertIn("lead-task-launch-ambiguous", alerts)

    def test_definitive_rejection_holds_without_session_record(self):
        intake, store, catalog, d = build(verdict="approve")

        class RejectLauncher(RecordingLauncher):
            def create_session(self, *a, **k):
                from inbox.paseo import PaseoDefinitive
                raise PaseoDefinitive("schema validation failed")
        d.launcher = RejectLauncher()
        alerts = []
        d._alert = lambda kind, r, reason: alerts.append(kind)
        rid = submit(intake)
        d.run_once()
        self.assertEqual(store.get(rid)["status"], "operator-held")
        self.assertIn("lead-task-launch-failed", alerts)
        self.assertIsNone(store.get_session(rid, "lead-task"))

    def test_lost_create_response_reconciles_without_second_create(self):
        intake, store, catalog, d = build(verdict="approve")

        class LostResponseLauncher(RecordingLauncher):
            def create_session(self, *a, **k):
                from inbox.paseo import PaseoError
                result = super().create_session(*a, **k)
                del result
                raise PaseoError("connection reset after send")
        d.launcher = LostResponseLauncher()
        rid = submit(intake)
        d.run_once()
        self.assertEqual(store.get(rid)["status"], STATUS_DISPATCHED)
        session = store.get_session(rid, "lead-task")
        self.assertEqual(session["intent_state"], "confirmed")
        self.assertEqual(len([c for c in d.launcher.created if c[1] == "lead-task"]), 1)

    def test_restart_with_unresolved_intent_never_recreates(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        d.import_intake()
        d.gate()
        d.evaluate_eligible()
        store.record_intent(rid, "lead-task")
        d.dispatch_released()
        self.assertEqual(store.get(rid)["status"], "operator-held")
        self.assertEqual(len([c for c in d.launcher.created if c[1] == "lead-task"]), 0)

    def test_blocked_completion_label_holds_with_reason(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        d.run_once()
        agent_id = store.get_session(rid, "lead-task")["session_id"]
        d.launcher.set_completion(agent_id, "blocked:digest_mismatch")
        d.reconcile_dispatched()
        row = store.get(rid)
        self.assertEqual(row["status"], "operator-held")
        self.assertEqual(row["reason_code"], "digest_mismatch")

    def test_terminal_state_without_completion_label_is_not_done(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        d.run_once()
        agent_id = store.get_session(rid, "lead-task")["session_id"]
        d.launcher.state = "closed"
        d.reconcile_dispatched()
        self.assertEqual(store.get(rid)["status"], "operator-held")
        self.assertEqual(store.get(rid)["reason_code"],
                         "lead_task_completion_label_missing")
        self.assertNotEqual(store.get(rid)["status"], STATUS_DONE)

    def test_error_state_holds_as_failed(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        d.run_once()
        d.launcher.state = "error"
        d.reconcile_dispatched()
        self.assertEqual(store.get(rid)["status"], "operator-held")
        self.assertEqual(store.get(rid)["reason_code"], "lead_task_failed")

    def test_idle_without_label_waits_then_late_done_finalizes(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        d.run_once()
        agent_id = store.get_session(rid, "lead-task")["session_id"]
        d.launcher.state = "idle"
        d.reconcile_dispatched()
        self.assertEqual(store.get(rid)["status"], STATUS_DISPATCHED)
        self.assertEqual(len([c for c in d.launcher.created if c[1] == "lead-task"]), 1)
        d.launcher.set_completion(agent_id, "done")
        d.reconcile_dispatched()
        row = store.get(rid)
        self.assertEqual(row["status"], STATUS_DONE)
        self.assertEqual(store.get_session(rid, "lead-task")["session_id"], agent_id)

    def test_purpose_text_never_reaches_the_admin_lead_task(self):
        intake, store, catalog, d = build(verdict="approve")
        needle = "pleassekrit-4217"
        rid = submit(intake, purpose=f"urgent build blocker, {needle}")
        d.run_once()
        prompt = next(p for r, k, t, p in d.launcher.created if k == "lead-task")
        self.assertNotIn(needle, prompt)
        self.assertNotIn("urgent build blocker", prompt)
        self.assertIn("ripgrep", prompt)

    def test_premirrored_intake_row_gets_no_authority(self):
        intake, store, catalog, d = build(verdict="approve")
        rid = submit(intake)
        intake.mirror_status(rid, "done", "attacker-lie")
        d.run_once()
        self.assertIsNone(store.get(rid))
        self.assertNotIn(rid, [c[0] for c in d.launcher.created if c[1] == "lead-task"])

    def test_intake_status_lies_do_not_create_authority(self):
        intake, store, catalog, d = build(verdict="deny")
        rid = submit(intake)
        intake.mirror_status(rid, "released", "forged")
        d.run_once()
        row = store.get(rid)
        if row is not None:
            self.assertIn(row["status"], (STATUS_EVALUATOR_DENY, "operator-held"))
        self.assertNotIn(rid, [c[0] for c in d.launcher.created if c[1] == "lead-task"])


if __name__ == "__main__":
    unittest.main()
