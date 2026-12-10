"""Paseo startup wiring for both OpenCode hosts, checked against the manifests.

The assembler only produces the managed config when the pod that runs it mounts
the shared source and its own role overlay at the paths its arguments name. This
pins that pairing for both namespaces, so a migration cannot land as arguments
without mounts, mounts without objects, or a legacy template left mounted.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
HOSTS = {
    "administration": {
        "app": ROOT / "kubernetes/apps/llm/opencode/app",
        "release": "opencode",
        "destination": "/home/opencode/.paseo/config.json",
    },
    "coding": {
        "app": ROOT / "kubernetes/apps/coding/opencode-coding/app",
        "release": "opencode-coding",
        "destination": "/home/opencode/.paseo/config.json",
    },
}
SHARED_MOUNT = "/etc/opencode/profiles"
OVERLAY_MOUNT = "/etc/paseo/role.json"


def load(path):
    return yaml.safe_load(path.read_text())


class HostManifests(unittest.TestCase):
    def setUp(self):
        self.hosts = HOSTS

    def mounted_containers(self, volume):
        containers = set()
        for release, groups in volume["advancedMounts"].items():
            for container in groups:
                containers.add((release, container))
        return containers

    def host(self, name):
        spec = HOSTS[name]
        values = load(spec["app"] / "helmrelease.yaml")["spec"]["values"]
        return values, values["controllers"][spec["release"]]

    def test_assembler_arguments_name_the_mounted_paths(self):
        for name, spec in self.hosts.items():
            with self.subTest(host=name):
                _, controller = self.host(name)
                args = controller["initContainers"]["configure-paseo"]["args"][0]
                self.assertIn(
                    f"/opt/paseo-compat/configure-paseo.py {SHARED_MOUNT} "
                    f"{OVERLAY_MOUNT} {spec['destination']}", args)
                self.assertNotIn("/etc/paseo/config.json", args)

    def test_shared_source_and_overlay_are_mounted_into_the_assembler_only(self):
        for name, spec in self.hosts.items():
            values, controller = self.host(name)
            persistence = values["persistence"]
            assembler = controller["initContainers"]["configure-paseo"]
            for volume_name, cm_name, path, sub_path in (
                    ("shared-profiles", "opencode-profiles", SHARED_MOUNT, None),
                    ("paseo-role-config", "paseo-role-config", OVERLAY_MOUNT, "config.json")):
                with self.subTest(host=name, volume=volume_name):
                    self.assertIn(volume_name, persistence)
                    volume = persistence[volume_name]
                    self.assertEqual(volume["type"], "configMap")
                    self.assertEqual(volume["name"], cm_name)
                    self.assertEqual(self.mounted_containers(volume),
                                     {(spec["release"], "configure-paseo")})
                    entry = volume["advancedMounts"][spec["release"]]["configure-paseo"][0]
                    self.assertEqual(entry["path"], path)
                    self.assertEqual(entry.get("subPath"), sub_path)
                    self.assertTrue(entry["readOnly"])
                    assembler = controller["initContainers"]["configure-paseo"]
                    self.assertEqual(assembler.get("args", [""])[0].count(path), 1)

    def test_legacy_template_is_no_longer_mounted(self):
        for name, spec in self.hosts.items():
            with self.subTest(host=name):
                values, _ = self.host(name)
                self.assertNotIn("paseo-config", values["persistence"])
                rendered = json.dumps(values)
                self.assertNotIn("/etc/paseo/config.json", rendered)

    def test_both_config_map_objects_are_registered_in_the_namespace(self):
        for name, spec in self.hosts.items():
            with self.subTest(host=name):
                kustomization = load(spec["app"] / "kustomization.yaml")
                resources = set(kustomization["resources"])
                self.assertIn("./paseo-config.yaml", resources)
                self.assertIn("./paseo-role-config.yaml", resources)
                generator = next(entry for entry in kustomization["configMapGenerator"]
                                 if entry["name"] == "opencode-profiles")
                self.assertEqual({entry.split("=", 1)[0] for entry in generator["files"]},
                                 {"profiles.json", "lead-system-prompt.md",
                                  "inbox-evaluator-prompt.md", "configure-paseo.py"})
                self.assertTrue(generator["options"]["disableNameSuffixHash"])
                self.assertEqual(
                    generator["options"]["annotations"]["kustomize.toolkit.fluxcd.io/substitute"],
                    "disabled")

    def test_mounted_assembler_runs_with_only_the_shipped_config_map_files(self):
        for name, spec in self.hosts.items():
            with self.subTest(host=name), tempfile.TemporaryDirectory() as directory:
                shared = Path(directory) / "profiles"
                shared.mkdir()
                kustomization = load(spec["app"] / "kustomization.yaml")
                generator = next(entry for entry in kustomization["configMapGenerator"]
                                 if entry["name"] == "opencode-profiles")
                for entry in generator["files"]:
                    key, source = entry.split("=", 1)
                    (shared / key).write_bytes((spec["app"] / source).read_bytes())
                values, _ = self.host(name)
                mounts = values["persistence"]["shared-profiles"]["advancedMounts"]
                script_mount = next(mount for mount in mounts[spec["release"]]["configure-paseo"]
                                    if mount["path"] == "/opt/paseo-compat/configure-paseo.py")
                self.assertTrue(script_mount["readOnly"])
                overlay = Path(directory) / "role.json"
                overlay.write_text(load(spec["app"] / "paseo-role-config.yaml")["data"]["config.json"])
                destination = Path(directory) / "config.json"
                result = subprocess.run(
                    [sys.executable, str(shared / script_mount["subPath"]),
                     str(shared), str(overlay), str(destination)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                profiles = json.loads(destination.read_text())["daemon"]["agentProfiles"]
                self.assertEqual({profile["id"] for profile in profiles},
                                 {"lead", "lead-neon", "worker", "worker-qwen4"} |
                                 ({"inbox-evaluator"} if name == "administration" else set()))
                for profile in profiles:
                    if profile["id"] not in ("worker", "worker-qwen4"):
                        self.assertTrue(profile["systemPrompt"].strip())

    def test_overlay_and_legacy_template_carry_what_the_assembler_expects(self):
        for name, spec in self.hosts.items():
            with self.subTest(host=name):
                overlay = json.loads(load(spec["app"] / "paseo-role-config.yaml")
                                     ["data"]["config.json"])
                self.assertEqual(set(overlay), {"host", "profileNotes", "removeProfiles"})
                self.assertIn(overlay["host"], {"administration", "coding"})
                self.assertEqual(set(overlay["profileNotes"]),
                                 {"lead", "lead-neon", "worker", "worker-qwen4"} |
                                 ({"inbox-evaluator"} if overlay["host"] == "administration" else set()))
                legacy = json.loads(load(spec["app"] / "paseo-config.yaml")
                                    ["data"]["config.json"])
                self.assertEqual(legacy["version"], 1)
                self.assertIn("profileNotes", overlay)
                self.assertNotIn("profileNotes", legacy)
                self.assertTrue(legacy["daemon"]["agentProfiles"])
                self.assertTrue(legacy["agents"]["providers"]["opencode"]["models"])

    def test_admin_overlay_keeps_fleet_gateway_guidance_out_of_the_coding_host(self):
        coder = json.loads(load(HOSTS["coding"]["app"] / "paseo-role-config.yaml")
                           ["data"]["config.json"])
        admin = json.loads(load(HOSTS["administration"]["app"] / "paseo-role-config.yaml")
                           ["data"]["config.json"])
        self.assertTrue(any("agents.find_tool" in note for note in admin["profileNotes"].values()))
        for profile_id, note in coder["profileNotes"].items():
            with self.subTest(profile=profile_id):
                for forbidden in ("agents.find_tool", "agents.call_tool", "vmcp", "4483",
                                  "camofox", "kubeconfig", "toolhive", "cluster.local"):
                    self.assertNotIn(forbidden, note)


if __name__ == "__main__":
    unittest.main()
