"""A successful partial render and a failed renderer must both fail the gate."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WrapperTests(unittest.TestCase):
    def run_wrapper(self, mode):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "flate"
            binary.write_text(
                '#!/usr/bin/env python3\nimport os, sys\n'
                'if "--version" in sys.argv:\n    print("flate version 0.8.0")\n    sys.exit(0)\n'
                'mode = os.environ["FAKE_FLATE_MODE"]\n'
                'if mode == "omitted":\n    print("[OmittedValues] Secret/example", file=sys.stderr)\n'
                'if mode == "failed":\n    sys.exit(7)\n'
                'assert os.environ["FLATE_STRICT_SUBSTITUTIONS"] == "true"\n'
                'assert "--supply" in sys.argv\n'
            )
            binary.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith("FLATE_")}
            env.update(FLATE_BIN=str(binary), FAKE_FLATE_MODE=mode)
            return subprocess.run([str(ROOT / "scripts/flate.sh"), "test"], env=env, capture_output=True, text=True)

    def test_complete_render_passes(self):
        self.assertEqual(self.run_wrapper("complete").returncode, 0)

    def test_omitted_values_fail_even_with_zero_renderer_exit(self):
        result = self.run_wrapper("omitted")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Incomplete offline render", result.stderr)

    def test_renderer_failure_is_preserved(self):
        self.assertEqual(self.run_wrapper("failed").returncode, 7)


if __name__ == "__main__":
    unittest.main()
