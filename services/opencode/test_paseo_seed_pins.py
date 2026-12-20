"""Byte-pins for the frozen legacy Paseo seeds in both namespaces.

After adoption the `paseo-config.yaml` ConfigMaps are generated but never
mounted: they exist only so reverting an adoption change re-mounts the previous
seed byte for byte. Shape assertions alone let a silent rewrite through, so this
pins each seed's sha256, the exact profile ids it seeds, and that the
remove-profile levers stay where the runbooks say they are.
"""

import hashlib
import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SEEDS = {
    "administration": ROOT / "kubernetes/apps/llm/opencode/app/paseo-config.yaml",
    "coding": ROOT / "kubernetes/apps/coding/opencode-coding/app/paseo-config.yaml",
}
SEED_SHA256 = {
    "administration": "8e565c59b8bd63289a89a06701dc85ef5e4dcfa0b94e1afcfa55d4e687ebfa97",
    "coding": "e54c3dd9de64eb084becee7d825f7d305e6bbc716d62256d73cd7939bcc89c38",
}
SEED_PROFILES = {"administration": ["lead", "worker"], "coding": ["coding"]}
OVERLAYS = {
    "administration": ROOT / "kubernetes/apps/llm/opencode/app/paseo-role-config.yaml",
    "coding": ROOT / "kubernetes/apps/coding/opencode-coding/app/paseo-role-config.yaml",
}


def seed_body(path):
    return yaml.safe_load(path.read_text())["data"]["config.json"]


class FrozenLegacySeeds(unittest.TestCase):
    def test_seed_bytes_are_pinned(self):
        for name, path in SEEDS.items():
            with self.subTest(host=name):
                digest = hashlib.sha256(seed_body(path).encode()).hexdigest()
                self.assertEqual(digest, SEED_SHA256[name],
                                 f"{name} legacy seed changed; a rewrite breaks the "
                                 "documented byte-exact rollback — replace the pin "
                                 "only together with the rollback sections")

    def test_seed_profiles_are_exactly_the_pre_adoption_ids(self):
        for name, path in SEEDS.items():
            with self.subTest(host=name):
                config = json.loads(seed_body(path))
                self.assertEqual([profile["id"] for profile in config["daemon"]["agentProfiles"]],
                                 SEED_PROFILES[name])

    def test_seed_carries_no_overlay_keys(self):
        for name, path in SEEDS.items():
            with self.subTest(host=name):
                config = json.loads(seed_body(path))
                self.assertNotIn("profileNotes", config)
                self.assertNotIn("removeProfiles", config)

    def test_shared_remove_profiles_retires_retired_lead_profiles(self):
        source = json.loads((ROOT / "services/opencode/profiles/profiles.json").read_text())
        self.assertEqual(source["removeProfiles"], ["worker-qwen4", "lead"],
                         "the shared top-level removeProfiles applies on both hosts, "
                         "deleting operator-saved retired profiles at assembly")

    def test_overlays_do_not_retire_the_coding_profile(self):
        for name, path in OVERLAYS.items():
            with self.subTest(host=name):
                overlay = json.loads(yaml.safe_load(path.read_text())["data"]["config.json"])
                self.assertEqual(overlay["removeProfiles"], [],
                                 "operator-saved profiles survive adoption until an "
                                 "explicit retirement is reviewed")


if __name__ == "__main__":
    unittest.main()
