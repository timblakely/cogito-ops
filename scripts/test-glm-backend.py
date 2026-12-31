#!/usr/bin/env python3
"""GLM-5.3-Flash retirement guards for the Radiance fleet."""
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "kubernetes/apps/llm/llmkube/resources"
LITELLM = ROOT / "kubernetes/apps/llm/litellm/app"


def documents(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def documented_fleet():
    docs = documents(RESOURCES / "radiance-deleuze.yaml")
    config = next(d for d in docs if d["kind"] == "ConfigMap")
    return (
        yaml.safe_load(config["data"]["radiance.yaml"]),
        next(d for d in docs if d["kind"] == "InferenceService"),
        next(d for d in docs if d["kind"] == "PersistentVolumeClaim"),
    )


class GlmRetirementGuards(unittest.TestCase):
    def test_fleet_without_glm_or_retired_models(self):
        fleet, _, _ = documented_fleet()
        self.assertEqual(list(fleet["models"]), [
            "hy4-flash", "mistral-5-nano", "flux-3-klein",
            "krea-2-turbo", "dat-x4", "kandinsky-imagesr-flash", "gemma4-heretic",
        ])
        self.assertNotIn("qwen4-35b-a3b", fleet["models"])
        self.assertNotIn("muse-glimmer-1.5", fleet["models"])
        self.assertNotIn("kernels", fleet["server"])
        self.assertTrue(set(fleet["groups"]["one-at-a-time"]["exclusive"])
                        <= set(fleet["models"]))
        self.assertNotIn("qwen3.8-flash-next", fleet["models"])
        self.assertNotIn("inkling-2-mini", fleet["models"])

    def test_no_glm_anywhere_in_fleet_file(self):
        text = (RESOURCES / "radiance-deleuze.yaml").read_text()
        for token in ("glm-deleuze", "glm-5.3-flash", "glm53"):
            self.assertNotIn(token, text)

    def test_mistral_entry_is_registered(self):
        fleet, _, _ = documented_fleet()
        self.assertEqual(fleet["models"]["mistral-5-nano"]["model"],
                         "/models/radiance/nemochonk-nano-95b-a7b-preview-uncensored-ktq-v1-m382.rad")

    def test_capacity_allocation(self):
        _, lane, pvc = documented_fleet()
        self.assertEqual(lane["spec"]["resources"]["memory"], "100Gi")
        self.assertEqual(lane["spec"]["resources"]["memoryLimit"], "112Gi")
        self.assertEqual(lane["spec"]["modelRef"], "mistral-5-nano-deleuze-radiance")
        self.assertEqual(pvc["spec"]["resources"]["requests"]["storage"], "800Gi")
        self.assertEqual(pvc["spec"]["storageClassName"], "openebs-hostpath-retain")

    def test_staging_jobs_are_deleted_and_unregistered(self):
        manual = RESOURCES / "manual"
        self.assertFalse((manual / "radiance-deleuze-stage-glm.yaml").exists())
        self.assertFalse((manual / "radiance-deleuze-stage-inkling.yaml").exists())
        kustomization = documents(RESOURCES / "kustomization.yaml")[0]
        self.assertFalse(any("glm" in x for x in kustomization["resources"]))

    def test_route_is_gone_from_every_catalogue_layer(self):
        kustomization = yaml.safe_load((LITELLM / "models" / "kustomization.yaml").read_text())
        self.assertFalse(any("glm" in str(x) for x in kustomization["resources"]))
        self.assertFalse((LITELLM / "models" / "glm-deleuze.yaml").exists())
        for name in ("hermes", "opencode"):
            keys = [d for d in documents(LITELLM / "virtualkeys" / f"{name}.yaml")
                    if d["kind"] == "LiteLLMVirtualKey"]
            scope = keys[0]["spec"]["models"]
            self.assertFalse(any("glm" in m for m in scope))
            self.assertIn("mistral-5-nano-deleuze", scope)
            self.assertNotIn("inkling-deleuze", scope)
            self.assertNotIn("flashnext-deleuze", scope)

    def test_no_glm_in_repo_active_files(self):
        for path in [
            RESOURCES / "radiance-deleuze.yaml",
            LITELLM / "models" / "kustomization.yaml",
            LITELLM / "virtualkeys" / "hermes.yaml",
            LITELLM / "virtualkeys" / "opencode.yaml",
            ROOT / "kubernetes/apps/llm/opencode/app/opencode-config.yaml",
            ROOT / "kubernetes/apps/llm/opencode/app/paseo-config.yaml",
            ROOT / "services/opencode/profiles/profiles.json",
        ]:
            lowered = path.read_text().lower()
            for token in ("glm-deleuze", "glm-5.3-flash", "glm53", "glm_5.3",
                          "stage-glm", "glm-preflight"):
                self.assertNotIn(token, lowered, f"{path}: {token!r}")


if __name__ == "__main__":
    unittest.main()
