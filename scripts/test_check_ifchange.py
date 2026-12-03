from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "check_ifchange", Path(__file__).resolve().parent / "check-ifchange.py"
)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
import sys
sys.modules[SPEC.name] = MOD
SPEC.loader.exec_module(MOD)


class IfChangeTests(unittest.TestCase):
    def test_valid_block_passes_when_target_also_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.yaml").write_text(
                "line1\n# LINT.IfChange\nvalue: 2\n# LINT.ThenChange(b.md)\n",
                encoding="utf-8",
            )
            (root / "b.md").write_text("updated\n", encoding="utf-8")
            diff = "+++ b/a.yaml\n@@ -3,1 +3,1 @@\n+++ b/b.md\n@@ -1,1 +1,1 @@\n"
            self.assertEqual(MOD.check_diff(root, MOD.parse_unified_diff(diff)), [])

    def test_modified_block_fails_when_target_not_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.yaml").write_text(
                "line1\n# LINT.IfChange\nvalue: 2\n# LINT.ThenChange(b.md)\n",
                encoding="utf-8",
            )
            (root / "b.md").write_text("stale\n", encoding="utf-8")
            diff = "+++ b/a.yaml\n@@ -3,1 +3,1 @@\n"
            errors = MOD.check_diff(root, MOD.parse_unified_diff(diff))
            self.assertEqual(len(errors), 1)
            self.assertIn("b.md", errors[0])

    def test_unrelated_line_outside_block_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.yaml").write_text(
                "line1\n# LINT.IfChange\nvalue: 2\n# LINT.ThenChange(b.md)\n",
                encoding="utf-8",
            )
            (root / "b.md").write_text("unchanged\n", encoding="utf-8")
            diff = "+++ b/a.yaml\n@@ -1,1 +1,1 @@\n"
            self.assertEqual(MOD.check_diff(root, MOD.parse_unified_diff(diff)), [])

    def test_missing_target_caught_by_verify_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.yaml").write_text(
                "# LINT.IfChange\nx: 1\n# LINT.ThenChange(missing.md)\n",
                encoding="utf-8",
            )
            errors = MOD.verify_targets(root, ["a.yaml"])
            self.assertEqual(len(errors), 1)
            self.assertIn("missing.md", errors[0])

    def test_unclosed_block_reports_error(self):
        _, errors = MOD.parse_blocks("a.yaml", "# LINT.IfChange\nx: 1\n")
        self.assertEqual(len(errors), 1)
        self.assertIn("unclosed", errors[0])

    def test_inline_prose_mentions_are_ignored(self):
        text = "Use `# LINT.IfChange` and `# LINT.ThenChange(foo)` in comments.\n"
        blocks, errors = MOD.parse_blocks("AGENTS.md", text)
        self.assertEqual(blocks, [])
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
