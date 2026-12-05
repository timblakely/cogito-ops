"""Shared Hy4 catalogues must match the deployed routes and reasoning controls."""

import json
from pathlib import Path
import unittest

import yaml

from paseo_effective import effective_paseo

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "kubernetes/apps/llm/litellm/app"
ALIASES = {"hy4-flash-deleuze": "hy4-flash",
           "hy4-flash-cast-deleuze": "hy4-flash:auto"}
EFFORTS = ["none", "high", "max"]


def resource(path, kind):
    return next(d for d in yaml.safe_load_all(path.read_text())
                if d and d.get("kind") == kind)


class Hy4Routes(unittest.TestCase):
    def test_registered_routes_target_stock_and_cast_on_the_new_service(self):
        registered = yaml.safe_load((APP / "models/kustomization.yaml").read_text())["resources"]
        for alias, wire_name in ALIASES.items():
            with self.subTest(alias=alias):
                self.assertIn("./" + alias + ".yaml", registered)
                spec = resource(APP / "models" / (alias + ".yaml"), "LiteLLMModel")["spec"]
                self.assertEqual(spec["modelName"], alias)
                self.assertEqual(spec["params"]["model"], "openai/" + wire_name)
                self.assertEqual(spec["params"]["apiBase"],
                                 "http://radiance-hy4flash.llm.svc.cluster.local:8080/v1")
                self.assertEqual(spec["params"]["apiKey"], "os.environ/RADIANCE_API_KEY")
                self.assertIn("reasoning_effort", spec["params"]["additional"]["allowed_openai_params"])
                self.assertFalse(spec["info"]["supportsVision"])
                self.assertTrue(spec["info"]["supportsFunctionCalling"])
                self.assertEqual(spec["info"]["extra"]["thinking_levels"], EFFORTS)

    def test_capability_catalog_uses_the_same_canonical_thinking_levels(self):
        caps = json.loads(resource(APP / "model-caps.yaml", "ConfigMap")["data"]["caps.json"])
        for alias in ALIASES:
            self.assertEqual(caps[alias], {"supported_efforts": EFFORTS, "mandatory": False})

    def test_both_role_keys_are_authorized(self):
        admin = resource(APP / "virtualkeys/opencode.yaml", "LiteLLMVirtualKey")["spec"]
        coding = resource(APP / "virtualkeys/opencode-coding.yaml", "LiteLLMVirtualKey")["spec"]
        self.assertTrue(set(ALIASES) <= set(admin["models"]))
        self.assertTrue(set(ALIASES) <= set(coding["models"]))

    def test_admin_and_coding_catalogues_share_verified_reasoning_controls(self):
        for app in (ROOT / "kubernetes/apps/llm/opencode/app",
                    ROOT / "kubernetes/apps/coding/opencode-coding/app"):
            with self.subTest(app=str(app)):
                config = resource(app / "opencode-config.yaml", "ConfigMap")
                models = json.loads(config["data"]["opencode.json"])["providers"]["cogito"]["models"]
                for alias in ALIASES:
                    model = models[alias]
                    self.assertEqual(model["modelID"], alias)
                    self.assertEqual(model["capabilities"]["input"], ["text"])
                    self.assertEqual(model["compatibility"]["reasoningField"], "reasoning_content")
                    self.assertEqual(model["variants"], [
                        {"id": effort, "settings": {"reasoningEffort": effort}}
                        for effort in EFFORTS])
                paseo = effective_paseo(app / "paseo-role-config.yaml")
                for provider in ("opencode", "opencode-worker"):
                    offered = {m["id"]: m for m in paseo["agents"]["providers"][provider]["models"]}
                    for alias in ALIASES:
                        self.assertEqual([o["id"] for o in offered["cogito/" + alias]["thinkingOptions"]],
                                         EFFORTS)


if __name__ == "__main__":
    unittest.main()
