"""Keep Mistral 5 Nano's advertised context limits in agreement."""
import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
LLM = ROOT / "kubernetes/apps/llm"


class MistralKVConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        resources = LLM / "llmkube/resources"
        docs = list(yaml.safe_load_all((resources / "radiance-deleuze.yaml").read_text()))
        cls.fleet_bytes = next(
            doc["data"]["radiance.yaml"] for doc in docs
            if doc and doc["kind"] == "ConfigMap"
            and doc["metadata"]["name"] == "radiance-fleet-config")
        fleet = yaml.safe_load(cls.fleet_bytes)
        cls.entry = fleet["models"]["mistral-5-nano"]
        cls.exclusive = fleet["groups"]["one-at-a-time"]["exclusive"]

    def test_entry_is_in_the_exclusive_group(self):
        self.assertIn("mistral-5-nano", self.exclusive)
        self.assertNotIn("qwen3.8-flash-next", self.exclusive)
        self.assertNotIn("inkling-2-mini", self.exclusive)

    def test_tp2_settings_are_preserved(self):
        self.assertEqual(self.entry["tp"], 2)
        self.assertEqual(self.entry["tp-wire"], "exact")
        self.assertEqual(self.entry["kv-cache-dtype"], "fp8")
        self.assertEqual(self.entry["num-speculative-tokens"], 7)
        self.assertEqual(self.entry["max-num-seqs"], 8)
        self.assertEqual(self.entry["max-model-len"], 1048576)

    def test_litellm_advertises_the_backend_context(self):
        model = yaml.safe_load((LLM / "litellm/app/models/mistral-5-nano-deleuze.yaml").read_text())
        self.assertEqual(model["spec"]["info"]["maxInputTokens"],
                         self.entry["max-model-len"])

    def test_opencode_advertises_the_backend_context(self):
        cm = yaml.safe_load((LLM / "opencode/app/opencode-config.yaml").read_text())
        config = json.loads(cm["data"]["opencode.json"])
        model = config["providers"]["cogito"]["models"]["mistral-5-nano-deleuze"]
        self.assertEqual(model["limit"]["context"], self.entry["max-model-len"])
        self.assertEqual(model["limit"]["output"], 16384)


if __name__ == "__main__":
    unittest.main()
