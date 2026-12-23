"""Privileged dispatcher: the only process that holds authorization state.

It polls the public intake over a narrow internal endpoint, but never trusts
what intake says: identity, canonical hash, catalog epoch, policy, and the
evaluator verdict are all re-derived here. Compromising the intake container
can at most submit catalog-shaped requests or lie about status display; the
joint gate (policy eligible AND hash+epoch-bound approve) lives exclusively
in this process, and only this process holds Paseo and evaluator credentials.

Every demotion path (hold, deny, malformed, timeout, epoch change, ambiguous
session state) ends in a terminal that never dispatches, with a Paseo session
for the operator. Sessions are reconciled by label; claims are fenced; an
ambiguous state is held and alerted, never replayed.
"""

import logging
import os

from . import policy
from .catalog import Catalog
from .leadtask import (agent_id_of, classify_state, completion_protocol,
                       escalation_prompt, escalation_title, parse_completion,
                       task_prompt, task_title)
from .paseo import PaseoDefinitive, PaseoError, tool_result_payload
from .store import (STATUS_DONE, STATUS_DISPATCHED, STATUS_ELIGIBLE,
                    STATUS_EVALUATOR_DENY, STATUS_EXPIRED_HOLD, STATUS_HOLD,
                    STATUS_POLICY_DENY, STATUS_RELEASED, STATUS_SUBMITTED,
                    StaleFence)

log = logging.getLogger("inbox")

DISPLAY_STATUSES = ("submitted", "eligible", "dispatched")


class Dispatcher:
    def __init__(self, store, catalog, evaluator, launcher, claimant, intake,
                 alert=None, catalog_path=None):
        self.store = store
        self.catalog = catalog
        self.catalog_path = catalog_path
        self._catalog_signature = None
        self.evaluator = evaluator
        self.launcher = launcher
        self.claimant = claimant
        self.intake = intake
        self._alert = alert or (lambda kind, request_id, reason: None)

    def escalate(self, request, kind, reason_code):
        entry = self.catalog.get(request["catalog_id"])
        label = f"escalation-{kind}"
        prompt = escalation_prompt(request["id"], request, entry, kind, reason_code)
        title = escalation_title(request["id"], kind, reason_code)
        try:
            existing = self.launcher.find_session(request["id"], label)
            if existing is not None and existing.get("id"):
                self.store.record_session(request["id"], label, existing["id"])
                return
            payload = tool_result_payload(self.launcher.create_session(
                title, prompt, request["id"], label))
            agent_id = agent_id_of(payload)
        except PaseoError as error:
            self._alert("escalation-failed", request["id"], str(error)[:120])
            return
        if not agent_id:
            self._alert("escalation-failed", request["id"], "no-agent-id")
            return
        self.store.record_session(request["id"], label, agent_id)
        self._alert(kind, request["id"], reason_code)

    def demote(self, request, fence, status, rule, reason_code, alert_kind=None):
        try:
            self.store.finalize(request["id"], fence, status, reason_code, rule=rule)
        except StaleFence:
            return
        if alert_kind:
            self.escalate(request, alert_kind, reason_code)

    def import_intake(self):
        for row in self.intake.pending():
            request = {"catalog_id": row["catalog_id"], "version": row["version"],
                       "purpose": row["purpose"]}
            self.store.import_request(row["id"], row["principal"], request,
                                      self.catalog.epoch)

    def gate(self):
        for row in self.store.pending([STATUS_SUBMITTED]):
            request = dict(row)
            entry = self.catalog.get(request["catalog_id"])
            decision = policy.evaluate(request, entry, entry is not None)
            if decision.outcome == policy.DENY:
                fence = self.store.claim(request["id"], self.claimant)
                self.demote(request, fence, STATUS_POLICY_DENY, decision.rule,
                            decision.reason_code, alert_kind="policy-deny")
            elif decision.outcome == policy.HOLD:
                fence = self.store.claim(request["id"], self.claimant)
                self.demote(request, fence, STATUS_HOLD, decision.rule,
                            decision.reason_code, alert_kind="policy-hold")
            else:
                self.store.set_status(request["id"], STATUS_ELIGIBLE)

    def evaluate_eligible(self):
        for row in self.store.pending([STATUS_ELIGIBLE]):
            request = dict(row)
            entry = self.catalog.get(request["catalog_id"])
            if entry is None or entry["version"] != request["version"]:
                fence = self.store.claim(request["id"], self.claimant)
                self.demote(request, fence, STATUS_HOLD, "P5",
                            "catalog_epoch_changed", alert_kind="catalog-epoch")
                continue
            fence = self.store.claim(request["id"], self.claimant)
            result = self.evaluator.evaluate(request, entry)
            self.store.record_verdict(request["id"], request["canonical_hash"],
                                      self.catalog.epoch, result.verdict,
                                      result.reason_code)
            if result.verdict == "approve":
                self.demote(request, fence, STATUS_RELEASED, "joint", "approved")
            elif result.verdict == "deny":
                self.demote(request, fence, STATUS_EVALUATOR_DENY, "E",
                            result.reason_code, alert_kind="evaluator-deny")
            elif result.verdict == "hold":
                self.demote(request, fence, STATUS_HOLD, "E",
                            result.reason_code, alert_kind="evaluator-hold")
            elif result.verdict == "malformed":
                self.demote(request, fence, STATUS_HOLD, "E01",
                            result.reason_code, alert_kind="evaluator-malformed")
            else:
                self.demote(request, fence, STATUS_EXPIRED_HOLD, "E01",
                            "evaluator_timeout", alert_kind="evaluator-timeout")

    def release_joint_guard(self, request):
        approval = self.store.active_approval(request["id"], request["canonical_hash"],
                                              self.catalog.epoch)
        row = self.store.get(request["id"])
        entry = self.catalog.get(request["catalog_id"])
        if approval is None or row["status"] != STATUS_RELEASED:
            return False
        if entry is None or entry["version"] != request["version"]:
            return False
        return True

    def dispatch_released(self):
        for row in self.store.pending([STATUS_RELEASED]):
            request = dict(row)
            if not self.release_joint_guard(request):
                fence = self.store.claim(request["id"], self.claimant)
                self.demote(request, fence, STATUS_HOLD, "P5",
                            "authorization_no_longer_holds",
                            alert_kind="authorization-lost")
                continue
            entry = self.catalog.get(request["catalog_id"])
            fence = self.store.claim(request["id"], self.claimant)
            prior = self.store.get_session(request["id"], "lead-task")
            if prior is not None:
                # A launch was attempted before this process restarted (or
                # crashed mid-create). Resolve from the daemon; never create
                # a second session.
                self._resolve_ambiguous(request, fence, "lead-task",
                                        "restart-with-session-record")
                continue
            self.store.record_intent(request["id"], "lead-task")
            try:
                payload = tool_result_payload(self.launcher.create_session(
                    task_title(request["id"], request),
                    task_prompt(request["id"], request, entry),
                    request["id"], "lead-task"))
                agent_id = agent_id_of(payload)
            except PaseoDefinitive as error:
                # The daemon rejected the call; no session exists.
                self.store.abandon_intent(request["id"], "lead-task")
                self.demote(request, fence, STATUS_HOLD, "G01",
                            "lead_task_launch_rejected", alert_kind="launch-failed")
                self._alert("lead-task-launch-failed", request["id"],
                            str(error)[:120])
                continue
            except PaseoError as error:
                # Outcome ambiguous (timeout/transport/no-id). The intent row
                # is persisted; resolve by exact label match or hold. Never
                # create again on a bounded-list miss.
                self._resolve_ambiguous(request, fence, "lead-task",
                                        str(error)[:120])
                continue
            self.store.confirm_session(request["id"], "lead-task", agent_id)
            self.launcher.send_protocol(
                str(agent_id), completion_protocol(agent_id, request["id"]))
            try:
                self.store.finalize(request["id"], fence, STATUS_DISPATCHED,
                                    "lead-task-launched", rule="G")
            except StaleFence:
                continue

    def _resolve_ambiguous(self, request, fence, kind, detail):
        found = self._find_quietly(request["id"], kind)
        if found is not None and found.get("id"):
            self.store.confirm_session(request["id"], kind, found["id"])
            try:
                self.store.finalize(request["id"], fence, STATUS_DISPATCHED,
                                    "lead-task-reconciled", rule="G")
            except StaleFence:
                pass
            return
        self.demote(request, fence, STATUS_HOLD, "G01",
                    "lead_task_launch_ambiguous", alert_kind="launch-ambiguous")
        self._alert("lead-task-launch-ambiguous", request["id"], detail)

    def _find_quietly(self, request_id, kind):
        try:
            return self.launcher.find_session(request_id, kind)
        except PaseoError:
            return None

    def reconcile_dispatched(self):
        for row in self.store.pending([STATUS_DISPATCHED]):
            request = dict(row)
            session = self.store.get_session(request["id"], "lead-task")
            if session is None or session["intent_state"] == "intent":
                found = self._find_quietly(request["id"], "lead-task")
                if found is None or not found.get("id"):
                    # Crash between create and confirm (or a record we cannot
                    # resolve): hold in dispatched state, alert, never re-create.
                    self._alert("session-record-missing", request["id"],
                                "intent-unresolved-holding")
                    continue
                self.store.confirm_session(request["id"], "lead-task", found["id"])
                session = self.store.get_session(request["id"], "lead-task")
            try:
                state = self.launcher.session_state(session["session_id"])
            except PaseoError as error:
                self._alert("session-state-unreadable", request["id"],
                            str(error)[:120])
                continue
            kind = classify_state(state)
            if kind == "running":
                continue
            outcome, reason = self._completion_from_session(session, request)
            if outcome == "done":
                fence = self.store.claim(request["id"], self.claimant)
                try:
                    self.store.finalize(request["id"], fence, STATUS_DONE,
                                        "lead-task-done", rule="G")
                except StaleFence:
                    continue
                continue
            if state == "idle" and outcome is None:
                # Idle is not completion: the task can be waiting on a
                # delegated Worker. Stay dispatched and re-check next tick;
                # only ever one session per request and kind.
                continue
            fence = self.store.claim(request["id"], self.claimant)
            if kind == "bad":
                self.demote(request, fence, STATUS_HOLD, "G01",
                            "lead_task_failed", alert_kind="lead-task-failed")
                continue
            self.demote(request, fence, STATUS_HOLD, "G01",
                        reason or outcome or "lead_task_completion_label_missing",
                        alert_kind="lead-task-ambiguous")

    def _completion_from_session(self, session, request):
        """Completion is structured data only: the inbox-completion label the
        task session set on itself. Absent/malformed => not done."""
        try:
            agent = self.launcher.find_agent_by_id(session["session_id"])
        except PaseoError:
            return None, None
        if agent is None:
            return None, None
        outcome, reason = parse_completion(agent.get("labels"))
        if outcome == "missing":
            return None, None
        return outcome, reason

    def mirror_statuses(self):
        for row in self.store.unmirrored():
            reason = row["reason_code"] or row["status"]
            try:
                self.intake.mirror(row["id"], row["status"], reason)
            except Exception:
                continue
            self.store.mark_mirrored(row["id"], row["status"], reason)

    def _reload_catalog_if_changed(self):
        if not self.catalog_path:
            return
        try:
            st = os.stat(self.catalog_path)
            signature = (os.path.realpath(self.catalog_path), st.st_ino,
                         st.st_mtime_ns, st.st_size)
            if signature == self._catalog_signature:
                return
            catalog = Catalog.from_path(self.catalog_path)
        except Exception as error:
            log.error("inbox catalog reload failed path=%s error=%s",
                      self.catalog_path, error)
            return
        self.catalog = catalog
        self._catalog_signature = signature

    def run_once(self):
        self._reload_catalog_if_changed()
        self.import_intake()
        self.gate()
        self.evaluate_eligible()
        self.dispatch_released()
        self.reconcile_dispatched()
        self.mirror_statuses()
