#!/usr/bin/env python3
"""Regression tests for managed Paseo startup and GenUI patch validation."""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent


class PaseoStartupTests(unittest.TestCase):
    def test_managed_configuration_preserves_only_unmanaged_plugin_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            managed = {
                "daemon": {"mcp": {"injectIntoAgents": True}},
                "agents": {"providers": {"opencode": {"models": ["managed"]}}},
                "plugins": {"genui": {"enabled": True, "path": "/opt/paseo-genui"}},
            }
            old = {
                "daemon": {"mcp": {"injectIntoAgents": False}},
                "agents": {"providers": {"unwanted": {}}},
                "plugins": {"genui": {"enabled": False, "path": "/old/genui"}, "progress": {"enabled": True, "path": "/home/progress"}},
            }
            template, destination = root / "template.json", root / "config.json"
            template.write_text(json.dumps(managed))
            destination.write_text(json.dumps(old))
            result = subprocess.run([sys.executable, str(HERE / "configure-paseo.py"), str(template), str(destination)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = {**managed, "plugins": {"progress": old["plugins"]["progress"], **managed["plugins"]}}
            self.assertEqual(json.loads(destination.read_text()), expected)
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)

    def test_fresh_home_is_initialized(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            template, destination = root / "template.json", root / "home/config.json"
            template.write_text('{"plugins": {"genui": {"enabled": true}}}')
            result = subprocess.run([sys.executable, str(HERE / "configure-paseo.py"), str(template), str(destination)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(destination.read_text()), json.loads(template.read_text()))

    def test_malformed_runtime_configuration_is_not_silently_discarded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            template, destination = root / "template.json", root / "config.json"
            template.write_text('{"plugins": {}}')
            destination.write_text('not JSON')
            result = subprocess.run([sys.executable, str(HERE / "configure-paseo.py"), str(template), str(destination)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(destination.read_text(), 'not JSON')


class PaseoProfilePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.template = self.root / "template.json"
        self.destination = self.root / "config.json"
        self.defaults = {
            "daemon": {
                "mcp": {"injectIntoAgents": True},
                "agentProfiles": [
                    {"id": "lead", "model": "default-lead", "notes": "default"},
                    {"id": "worker", "model": "default-worker"},
                ],
            },
            "plugins": {"genui": {"enabled": True}},
        }
        self.profiles = [
            {
                "id": "lead",
                "name": "My Lead",
                "provider": "opencode",
                "model": "cogito-sub/gpt-6.1-sol",
                "thinkingOptionId": "high",
                "modeId": "build",
                "options": {"auto_accept": True},
                "notes": "My notes",
                "systemPrompt": "Exact user prompt\n" * 200,
                "futureSetting": {"keep": True},
            },
            {
                "id": "worker",
                "provider": "opencode-worker",
                "model": "cogito/flashnext-deleuze",
                "thinkingOptionId": "xhigh",
                "systemPrompt": "",
            },
            {"id": "custom", "name": "User-created profile"},
        ]
        self.template.write_text(json.dumps(self.defaults))

    def configure(self, previous):
        if previous is not None:
            self.destination.write_text(json.dumps(previous, indent=4) + "\n")
        result = subprocess.run(
            [sys.executable, str(HERE / "configure-paseo.py"), str(self.template), str(self.destination)],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(self.destination.read_text())

    def test_upgrade_preserves_every_profile_field_and_custom_profile(self):
        previous = {
            "daemon": {"agentProfiles": self.profiles, "mcp": {"injectIntoAgents": False}},
            "plugins": {"progress": {"enabled": True}},
        }
        actual = self.configure(previous)
        self.assertEqual(actual["daemon"]["agentProfiles"], self.profiles)
        self.assertTrue(actual["daemon"]["mcp"]["injectIntoAgents"])
        self.assertEqual(actual["plugins"], {**previous["plugins"], **self.defaults["plugins"]})

    def test_deleted_profiles_are_not_resurrected_by_upgrade(self):
        profiles = [self.profiles[1]]
        actual = self.configure({"daemon": {"agentProfiles": profiles}})
        self.assertEqual(actual["daemon"]["agentProfiles"], profiles)

    def test_explicitly_empty_profile_list_remains_empty(self):
        actual = self.configure({"daemon": {"agentProfiles": []}})
        self.assertEqual(actual["daemon"]["agentProfiles"], [])

    def test_profiles_are_seeded_when_not_previously_configured(self):
        for previous in (None, {}, {"daemon": {"mcp": {"injectIntoAgents": False}}}):
            with self.subTest(previous=previous):
                self.destination.unlink(missing_ok=True)
                actual = self.configure(previous)
                self.assertEqual(actual["daemon"]["agentProfiles"], self.defaults["daemon"]["agentProfiles"])

    def test_template_removal_does_not_remove_saved_profiles(self):
        del self.defaults["daemon"]["agentProfiles"]
        self.template.write_text(json.dumps(self.defaults))
        actual = self.configure({"daemon": {"agentProfiles": self.profiles}})
        self.assertEqual(actual["daemon"]["agentProfiles"], self.profiles)

    def test_new_managed_plugin_lands_while_saved_profiles_stay_untouched(self):
        managed = json.loads(json.dumps(self.defaults))
        managed["plugins"]["lead-defaults"] = {
            "source": "directory",
            "path": "/opt/paseo-lead-defaults/lead-defaults",
            "enabled": True,
        }
        self.template.write_text(json.dumps(managed))
        previous = {
            "daemon": {"agentProfiles": self.profiles},
            "plugins": {"progress": {"source": "directory", "path": "/home/progress"}},
        }
        actual = self.configure(previous)
        self.assertEqual(actual["daemon"]["agentProfiles"], self.profiles)
        self.assertEqual(actual["plugins"], {**previous["plugins"], **managed["plugins"]})

    def test_backup_preserves_original_bytes_with_private_permissions(self):
        previous = {"daemon": {"agentProfiles": self.profiles}, "oldSetting": "recoverable"}
        original = (json.dumps(previous, indent=4) + "\n").encode()
        self.configure(previous)
        directory = self.root / "config-backups"
        backup = directory / f"config.json.{hashlib.sha256(original).hexdigest()}.json"
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)

    def test_repeated_startup_preserves_profiles_and_deduplicates_backups(self):
        self.configure({"daemon": {"agentProfiles": self.profiles}})
        expected = self.destination.read_bytes()
        for _ in range(3):
            actual = self.configure(None)
            self.assertEqual(actual["daemon"]["agentProfiles"], self.profiles)
            self.assertEqual(self.destination.read_bytes(), expected)
        self.assertEqual(len(list((self.root / "config-backups").iterdir())), 2)

    def test_backup_failure_leaves_runtime_configuration_unchanged(self):
        original = json.dumps({"daemon": {"agentProfiles": self.profiles}})
        self.destination.write_text(original)
        (self.root / "config-backups").write_text("not a directory")
        result = subprocess.run(
            [sys.executable, str(HERE / "configure-paseo.py"), str(self.template), str(self.destination)],
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.destination.read_text(), original)

    def test_incomplete_existing_backup_prevents_overwrite(self):
        original = json.dumps({"daemon": {"agentProfiles": self.profiles}}).encode()
        self.destination.write_bytes(original)
        directory = self.root / "config-backups"
        directory.mkdir()
        backup = directory / f"config.json.{hashlib.sha256(original).hexdigest()}.json"
        backup.write_text("incomplete")
        result = subprocess.run(
            [sys.executable, str(HERE / "configure-paseo.py"), str(self.template), str(self.destination)],
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.destination.read_bytes(), original)
        self.assertEqual(backup.read_text(), "incomplete")

    def test_concurrent_profile_edit_is_not_overwritten(self):
        self.destination.write_text(json.dumps({"daemon": {"agentProfiles": self.profiles}}))
        spec = importlib.util.spec_from_file_location("configure_paseo", HERE / "configure-paseo.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        real_chmod = os.chmod
        edited = json.dumps({"daemon": {"agentProfiles": [{"id": "new-edit"}]}})

        def edit_during_write(path, mode):
            if Path(path).name.startswith(".paseo-config-"):
                self.destination.write_text(edited)
            real_chmod(path, mode)

        with mock.patch.object(module.os, "chmod", side_effect=edit_during_write):
            with self.assertRaisesRegex(RuntimeError, "changed during startup"):
                module.configure(self.template, self.destination)
        self.assertEqual(self.destination.read_text(), edited)
        self.assertEqual(list(self.root.glob(".paseo-config-*")), [])


class GenuiPatchTests(unittest.TestCase):
    PATCHED = [
        "index.server.ts",
        "server/data-source.ts",
        "client/components/content.tsx",
    ]
    CHIP_FIXED = """      onPress={(event) => {
        if (onWeb) event.preventDefault();
        if (openFile) void openFile(filePath, line ?? undefined);
      }}"""
    CHIP_DEFECTIVE = """      onPress={() => {
        if (!onWeb && openFile) void openFile(filePath, line ?? undefined);
      }}"""

    def run_helper(self, *args):
        return subprocess.run([sys.executable, str(HERE / "patch-genui.py"), *args], capture_output=True, text=True)

    def test_upstream_drift_fails_before_any_file_is_modified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "server").mkdir()
            (root / "client" / "components").mkdir(parents=True)
            (root / "package.json").write_text('{"name": "paseo-plugin-genui", "version": "0.3.3"}')
            for relative in self.PATCHED:
                (root / relative).write_text('unrecognized upstream source')
            result = self.run_helper(str(root))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Unexpected upstream GenUI source', result.stderr)
            for relative in self.PATCHED:
                self.assertEqual((root / relative).read_text(), 'unrecognized upstream source')

    @unittest.skipUnless(os.environ.get('GENUI_PACKAGE_ROOT'), 'Requires the installed patched package')
    def test_read_only_check_accepts_exact_patched_artifact(self):
        result = self.run_helper('--check', os.environ['GENUI_PACKAGE_ROOT'])
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(os.environ.get('GENUI_PACKAGE_ROOT'), 'Requires the installed patched package')
    def test_check_rejects_the_unpatched_file_chip_handler(self):
        installed = Path(os.environ['GENUI_PACKAGE_ROOT']) / "client" / "components" / "content.tsx"
        self.assertIn(self.CHIP_FIXED, installed.read_text())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(os.environ['GENUI_PACKAGE_ROOT'], root, dirs_exist_ok=True)
            chip = root / "client" / "components" / "content.tsx"
            chip.write_text(chip.read_text().replace(self.CHIP_FIXED, self.CHIP_DEFECTIVE))
            result = self.run_helper('--check', str(root))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Unexpected patched GenUI source: client/components/content.tsx', result.stderr)

    @unittest.skipUnless(os.environ.get('GENUI_PACKAGE_ROOT'), 'Requires the installed patched package')
    def test_staged_repair_patches_only_the_pending_file_and_is_idempotent(self):
        installed = Path(os.environ['GENUI_PACKAGE_ROOT'])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "package"
            shutil.copytree(installed, root)
            chip = root / "client" / "components" / "content.tsx"
            chip.write_text(chip.read_text().replace(self.CHIP_FIXED, self.CHIP_DEFECTIVE))
            for relative in self.PATCHED[:-1]:
                (root / relative).write_bytes((installed / relative).read_bytes())
            result = self.run_helper(str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(self.CHIP_FIXED, chip.read_text())
            self.assertNotIn(self.CHIP_DEFECTIVE, chip.read_text())
            for relative in self.PATCHED[:-1]:
                self.assertEqual((root / relative).read_text(), (installed / relative).read_text())
            result = self.run_helper('--check', str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            digests = {relative: hashlib.sha256((root / relative).read_bytes()).hexdigest() for relative in self.PATCHED}
            result = self.run_helper(str(root))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('already carries the Cogito compatibility patches', result.stdout)
            self.assertEqual(digests, {relative: hashlib.sha256((root / relative).read_bytes()).hexdigest() for relative in self.PATCHED})


if __name__ == "__main__":
    unittest.main()
