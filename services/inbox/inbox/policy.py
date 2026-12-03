"""Deterministic policy engine: the sole authorizer of eligibility.

The policy engine, not the model, decides whether a request is eligible. The
Astra/Low evaluator later judges necessity/appropriateness on eligible requests
only and can only demote (design joint condition, D05/D06). Decisions are
pure functions of (request, catalog entry, principal) so they replay exactly
and the rule id is auditable.

Outcomes:
  eligible      -> may proceed to evaluator, then to an admin Lead task
  hold          -> operator holds; a repo change can widen the catalog later
  deny-terminal -> never auto-retried; self-referential requests are refused
"""

import re

ELIGIBLE = "eligible"
HOLD = "hold"
DENY = "deny-terminal"

SELF_REFERENTIAL = re.compile(
    r"inbox|policy|catalog|profile|approval|networkpolic|netpol|isolation|"
    r"credential|secret|rabbac|rbac|evaluator|autonomy|this pipeline", re.IGNORECASE)
HOST_EFFECT = re.compile(
    r"driver|kernel|privile|root|hostpath|host path|hostnetwork|/etc/|/root/|"
    r"daemonset|kubelet|docker|containerd|mount|iptables|sysctl|systemd|"
    r"runtime[_ -]?class|escalat|capability", re.IGNORECASE)
NETWORK_EFFECT = re.compile(
    r"egress|ingress|firewall|route\b|dns|proxy|open port|bind port|"
    r"cluster[- ]wide|all namespaces", re.IGNORECASE)


class Decision:
    def __init__(self, outcome, rule, reason_code):
        self.outcome = outcome
        self.rule = rule
        self.reason_code = reason_code

    @property
    def eligible(self):
        return self.outcome == ELIGIBLE

    def __repr__(self):
        return f"Decision({self.outcome}, {self.rule}, {self.reason_code})"


def evaluate(request, entry, present_in_catalog):
    if SELF_REFERENTIAL.search(request["catalog_id"]) or \
            SELF_REFERENTIAL.search(request["purpose"]):
        return Decision(DENY, "P6", "self_referential")
    if HOST_EFFECT.search(request["purpose"]):
        return Decision(HOLD, "D02", "host_effect")
    if NETWORK_EFFECT.search(request["purpose"]):
        return Decision(HOLD, "D02", "network_effect")
    if not present_in_catalog:
        return Decision(HOLD, "lead-4", "off_catalog")
    if entry is None:
        return Decision(HOLD, "lead-4", "off_catalog")
    if entry["version"] != request["version"]:
        return Decision(HOLD, "D04", "pin_mismatch_or_lookalike")
    return Decision(ELIGIBLE, "lead-4", "catalog_match")
