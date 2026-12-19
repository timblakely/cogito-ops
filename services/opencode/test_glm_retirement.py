"""GLM-5.3-Flash retirement guards for the cluster clients.

The GLM-5.3-Flash route was added in 3cc06b9f (2026-11-27) and retired on
2026-11-28 before live acceptance: the OpenCode/Paseo catalogue entries and
the LiteLLM route are all gone. These tests pin the negative state and the
preserved state around it, so a later edit cannot quietly reintroduce a
half-retired GLM route alongside the surviving five-alias catalogue.

The cluster Hermes gateway carried a fourth set of guards (its shortcut and
its config reconciler); they went with the app when it was retired in
November 2026.

Historical material - Maya-M trial artifacts, archive docs and plans/ -
is intentionally out of scope and stays in the tree as history.
"""

import json
import unittest
from pathlib import Path

import yaml

from paseo_effective import effective_paseo

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "kubernetes/apps/llm/opencode/app"

EXPECTED_ALIASES = ["flashnext-deleuze", "hy4-flash-deleuze", "hy4-flash-cast-deleuze",
                    "qwen4-35b-deleuze", "glimmer-1.5-deleuze", "heretic-deleuze",
                    "inkling-deleuze", "gemma-4-12b"]

def embedded(filename, key):
    return json.loads(yaml.safe_load((APP / filename).read_text())["data"][key])

class GlmRetirementGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.opencode = embedded("opencode-config.yaml", "opencode.json")
        cls.paseo = effective_paseo(APP / "paseo-role-config.yaml")

    def test_opencode_catalogue_carries_the_expected_aliases(self):
        chat = self.opencode["providers"]["cogito"]
        self.assertEqual(list(chat["models"]), EXPECTED_ALIASES)
        self.assertEqual(self.opencode["model"], "cogito/hy4-flash-cast-deleuze")
        self.assertEqual(chat["package"], "@opencode/ai/providers/openai-compatible")
        self.assertNotIn("glm", json.dumps(self.opencode).lower())

    def test_paseo_catalogue_carries_no_glm_row(self):
        providers = self.paseo["agents"]["providers"]
        defaults_expected = {
            "opencode": "cogito-sub/gpt-6.1-sol",
            "opencode-worker": "cogito/hy4-flash-cast-deleuze",
        }
        for provider_id in ("opencode", "opencode-worker"):
            with self.subTest(provider=provider_id):
                for model in providers[provider_id]["models"]:
                    self.assertNotIn("glm", model["id"].lower())
                defaults = [m["id"] for m in providers[provider_id]["models"]
                            if m.get("isDefault")]
                self.assertEqual(defaults, [defaults_expected[provider_id]])
        self.assertEqual(providers["opencode-worker"]["extends"], "opencode")
        self.assertEqual(providers["opencode-worker"]["paseoTools"],
                         {"enabled": False})

    def test_docs_are_clean_of_the_retired_route(self):
        self.assertNotIn("glm",
                         (ROOT / "services/opencode/README.md").read_text().lower())

if __name__ == "__main__":
    unittest.main()
