"""Client-wire guards for the Mistral 5 Nano reasoning-effort rows."""
import json
from pathlib import Path
import unittest

import yaml

from paseo_effective import effective_paseo

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "kubernetes/apps/llm/opencode/app"

EXPECTED_LEVELS = ["low", "high", "max"]


def embedded(filename, key):
    return json.loads(yaml.safe_load((APP / filename).read_text())["data"][key])


class MistralReasoningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.opencode = embedded("opencode-config.yaml", "opencode.json")
        cls.paseo = effective_paseo(APP / "paseo-role-config.yaml")
        cls.models = cls.opencode["providers"]["cogito"]["models"]
        cls.mistral = cls.models["mistral-5-nano-deleuze"]

    def test_supported_levels(self):
        self.assertEqual([v["id"] for v in self.mistral["variants"]], EXPECTED_LEVELS)

    def test_every_variant_sends_named_level_string(self):
        for variant in self.mistral["variants"]:
            with self.subTest(variant=variant["id"]):
                self.assertEqual(variant["settings"]["reasoningEffort"], variant["id"])
                self.assertEqual(set(variant), {"id", "settings"})

    def test_no_forbidden_settings_or_capabilities(self):
        self.assertFalse(self.mistral["capabilities"].get("reasoning", {}).get("toggle", False))
        self.assertFalse(self.mistral["capabilities"].get("reasoning", {}).get("effort", []))
        for variant in self.mistral["variants"]:
            for forbidden in ("enable_thinking", "enabled", "thinking"):
                self.assertNotIn(forbidden, variant["settings"])

    def test_paseo_mirrors_the_variants_in_both_blocks(self):
        providers = self.paseo["agents"]["providers"]
        for provider_id in ("opencode", "opencode-worker"):
            with self.subTest(provider=provider_id):
                mistral = [m for m in providers[provider_id]["models"]
                           if m["id"] == "cogito/mistral-5-nano-deleuze"][0]
                self.assertEqual([o["id"] for o in mistral["thinkingOptions"]],
                                 EXPECTED_LEVELS)

    def test_retired_rows_are_absent(self):
        self.assertNotIn("flashnext-deleuze", self.models)
        self.assertNotIn("inkling-deleuze", self.models)
        for provider_id in ("opencode", "opencode-worker"):
            ids = [m["id"] for m in self.paseo["agents"]["providers"][provider_id]["models"]]
            self.assertNotIn("cogito/flashnext-deleuze", ids)
            self.assertNotIn("cogito/inkling-deleuze", ids)


if __name__ == "__main__":
    unittest.main()
