"""Coding-sandbox tool-request inbox: restricted submit API, deterministic
policy gate, admin-only Astra/Low evaluator call, and admin Lead-task launch.

Design: tool-request-inbox-execution-design.md (rev 4). Trust rules that must
survive every change here:
- the policy engine alone decides eligibility; the evaluator verdict can only
  demote (joint condition D05/D06);
- raw request text never reaches an admin session;
- ambiguous states hold and alert; they are never replayed.
"""
