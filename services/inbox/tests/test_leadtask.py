import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "inbox"))

from inbox.leadtask import (LIST_ARGS, agent_id_of, classify_state,  # noqa: E402
                            completion_protocol, escalation_title, parse_completion,
                            task_prompt, task_title)

ENTRY = {"id": "ripgrep", "version": "14.1.1", "method": "mise-install",
         "sha256": "4" * 64, "target": "$HOME/.local/bin/rg"}
REQUEST = {"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "p"}


class LeadTaskContractTests(unittest.TestCase):
    def test_title_fits_daemon_limit_and_carries_identity(self):
        title = task_title(7, REQUEST)
        self.assertLessEqual(len(title), 60)
        self.assertIn("ripgrep", title)

    def test_reconcile_list_args_override_narrow_daemon_defaults(self):
        self.assertTrue(LIST_ARGS["includeBackground"])
        self.assertTrue(LIST_ARGS["includeArchived"])
        self.assertGreaterEqual(LIST_ARGS["sinceHours"], 720)
        self.assertGreaterEqual(LIST_ARGS["limit"], 200)

    def test_classify_matches_live_lifecycle_enum(self):
        for state in ("initializing", "running"):
            self.assertEqual(classify_state(state), "running")
        for state in ("idle", "closed"):
            self.assertEqual(classify_state(state), "ok")
        self.assertEqual(classify_state("error"), "bad")
        self.assertEqual(classify_state("whatever"), "ambiguous")

    def test_parse_completion_is_label_structured_data(self):
        self.assertEqual(parse_completion({"inbox-completion": "done"}),
                         ("done", None))
        self.assertEqual(parse_completion({"inbox-completion": "blocked:no_digest"}),
                         ("blocked", "no_digest"))
        self.assertEqual(parse_completion({})[0], "missing")
        self.assertEqual(parse_completion(None)[0], "missing")
        self.assertEqual(parse_completion({"inbox-completion": "finished!"})[0],
                         "malformed")
        self.assertEqual(parse_completion({"inbox-completion": "blocked:"})[0],
                         "malformed")

    def test_completion_protocol_names_agent_id_and_tool(self):
        text = completion_protocol("agt_99", 12)
        self.assertIn("agt_99", text)
        self.assertIn("update_agent", text)
        self.assertIn("inbox-completion", text)
        self.assertNotIn("{agent_id}", text)

    def test_task_prompt_contains_only_catalog_facts(self):
        prompt = task_prompt(3, {"catalog_id": "ripgrep", "version": "14.1.1",
                                 "purpose": "secret plea 99"}, ENTRY)
        self.assertNotIn("secret plea", prompt)
        self.assertIn("4" * 64, prompt)

    def test_escalation_title_within_limit(self):
        self.assertLessEqual(len(escalation_title(9, "policy-hold", "host_effect")), 60)

    def test_agent_id_of_accepts_live_shapes(self):
        self.assertEqual(agent_id_of({"id": "a1"}), "a1")
        self.assertEqual(agent_id_of({"agentId": "a2"}), "a2")
        self.assertEqual(agent_id_of({"agent": {"id": "a3"}}), "a3")
        self.assertIsNone(agent_id_of({}))


if __name__ == "__main__":
    unittest.main()
