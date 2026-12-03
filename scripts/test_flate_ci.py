"""A failed or cancelled prerequisite must not turn the compatibility gate green."""

import os
from pathlib import Path
import re
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class StatusGateTests(unittest.TestCase):
    def test_toolchain_pins_agree_across_execution_environments(self):
        action = yaml.safe_load((ROOT / ".github/actions/setup-flate/action.yaml").read_text())
        env = action["runs"]["steps"][0]["env"]
        version, checksum = env["FLATE_VERSION"], env["FLATE_SHA256"]
        self.assertIn(f'"aqua:home-operations/flate" = "{version}"', (ROOT / ".mise.toml").read_text())
        self.assertIn(f'VERSION = "{version}"', (ROOT / "scripts/install-flate.py").read_text())
        self.assertIn(checksum, (ROOT / "scripts/install-flate.py").read_text())
        for name in ("services/opencode/Dockerfile",):
            content = (ROOT / name).read_text()
            self.assertEqual(re.search(r"^ARG FLATE_VERSION=(.+)$", content, re.M)[1], version)
            self.assertEqual(re.search(r"^ARG FLATE_SHA256=(.+)$", content, re.M)[1], checksum)

    def test_status_gate_requires_all_selected_checks(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/flate.yaml").read_text())
        job = workflow["jobs"]["flate-status"]
        self.assertEqual(job["name"], "Flate Success")
        self.assertIn("pre-job", job["needs"])
        script = job["steps"][0]["run"]
        cases = [
            ("pull_request", "success", "true", "success", "success", True),
            ("pull_request", "success", "false", "skipped", "skipped", True),
            ("pull_request", "failure", "", "skipped", "skipped", False),
            ("pull_request", "cancelled", "", "skipped", "skipped", False),
            ("pull_request", "success", "true", "failure", "success", False),
            ("pull_request", "success", "true", "success", "cancelled", False),
            ("pull_request", "success", "true", "skipped", "skipped", False),
            ("pull_request", "success", "", "skipped", "skipped", False),
            ("push", "success", "true", "success", "skipped", True),
            ("push", "success", "false", "skipped", "skipped", True),
            ("push", "success", "true", "failure", "skipped", False),
            ("workflow_dispatch", "success", "false", "success", "skipped", True),
            ("workflow_dispatch", "success", "false", "failure", "skipped", False),
        ]
        for event_name, pre, changed, test, diff, passes in cases:
            with self.subTest(event=event_name, pre=pre, changed=changed, test=test, diff=diff):
                env = dict(
                    os.environ,
                    EVENT_NAME=event_name,
                    PRE_JOB=pre,
                    CHANGED=changed,
                    TEST=test,
                    DIFF=diff,
                )
                result = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True)
                self.assertEqual(result.returncode == 0, passes)


if __name__ == "__main__":
    unittest.main()
