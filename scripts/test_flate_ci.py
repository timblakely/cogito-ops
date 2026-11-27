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
        workflow = yaml.safe_load((ROOT / ".github/workflows/flux-local.yaml").read_text())
        job = workflow["jobs"]["flux-local-status"]
        self.assertEqual(job["name"], "Flux Local Success")
        self.assertIn("pre-job", job["needs"])
        script = job["steps"][0]["run"]
        cases = [
            ("success", "true", "success", "success", True),
            ("success", "false", "skipped", "skipped", True),
            ("failure", "", "skipped", "skipped", False),
            ("cancelled", "", "skipped", "skipped", False),
            ("success", "true", "failure", "success", False),
            ("success", "true", "success", "cancelled", False),
            ("success", "true", "skipped", "skipped", False),
            ("success", "", "skipped", "skipped", False),
        ]
        for pre, changed, test, diff, passes in cases:
            with self.subTest(pre=pre, changed=changed, test=test, diff=diff):
                env = dict(os.environ, PRE_JOB=pre, CHANGED=changed, TEST=test, DIFF=diff)
                result = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True)
                self.assertEqual(result.returncode == 0, passes)


if __name__ == "__main__":
    unittest.main()
