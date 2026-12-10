"""Merge-mode assembler guards for the shared Lead/Worker profile source."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "configure_paseo", ROOT / "services/opencode/configure-paseo.py")
configure_paseo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(configure_paseo)

PROMPT = "You are the Lead. Delegate routine work.\n"

MODELS = [{"id": "cogito/flashnext-deleuze", "label": "flashnext-deleuze", "isDefault": True,
           "thinkingOptions": [{"id": "xhigh", "label": "Extra High"}]},
          {"id": "cogito-sub/gpt-6.1-sol", "label": "gpt-6.1-sol", "isDefault": False,
           "thinkingOptions": [{"id": "high", "label": "High"}]}]

SHARED = {
    "$schema": "https://paseo.sh/schemas/paseo.config.v1.json",
    "version": 1,
    "pluginsEnabled": True,
    "plugins": {"genui": {"source": "directory", "path": "/opt/paseo-genui", "enabled": True},
                "lead-defaults": {"source": "directory", "path": "/opt/lead-defaults", "enabled": True}},
    "daemon": {"mcp": {"enabled": True, "injectIntoAgents": True}, "relay": {"enabled": False}},
    "providers": {
        "opencode": {"enabled": True, "env": {"PASEO_OPENCODE_SERVER_URL": "http://127.0.0.1:4096"},
                     "models": MODELS},
        "opencode-worker": {"enabled": True, "extends": "opencode", "label": "OpenCode (worker)",
                            "paseoTools": {"enabled": False}, "models": MODELS},
        "claude": {"enabled": False},
    },
    "agentProfiles": [
        {"id": "lead", "name": "Lead", "provider": "opencode",
         "model": "cogito-sub/gpt-6.1-sol", "modeId": "build", "thinkingOptionId": "high",
         "options": {"auto_accept": True}, "systemPromptFile": "lead-system-prompt.md"},
        {"id": "worker", "name": "Worker", "provider": "opencode-worker",
         "model": "cogito/flashnext-deleuze", "modeId": "build", "thinkingOptionId": "xhigh",
         "options": {"auto_accept": True}},
    ],
    "managedProfiles": ["lead", "worker"],
    "removeProfiles": [],
}

OVERLAY = {"profileNotes": {"lead": "Admin lead notes.", "worker": "Admin worker notes."},
           "removeProfiles": []}

CUSTOM = {"id": "coding", "name": "Coding", "provider": "opencode",
          "model": "cogito/flashnext-deleuze", "systemPrompt": "keep me", "notes": "user-owned"}


def profiles(config):
    return config["daemon"]["agentProfiles"]


def by_id(config):
    return {profile["id"]: profile for profile in profiles(config)}


class SharedSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.shared_dir = self.root / "profiles"
        self.shared_dir.mkdir()
        (self.shared_dir / "profiles.json").write_text(json.dumps(SHARED, indent=2))
        (self.shared_dir / "lead-system-prompt.md").write_text(PROMPT)
        self.overlay = self.root / "overlay.json"
        self.overlay.write_text(json.dumps(OVERLAY))
        self.dest = self.root / "home/.paseo/config.json"
        self.dest.parent.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def run_managed(self, overlay=None, shared=None):
        if overlay is not None:
            self.overlay.write_text(json.dumps(overlay))
        if shared is not None:
            (self.shared_dir / "profiles.json").write_text(json.dumps(shared))
        configure_paseo.configure_managed(self.shared_dir, self.overlay, self.dest)
        return json.loads(self.dest.read_text())

    def expect_refused(self, message_part, overlay=None, shared=None):
        before = self.dest.read_bytes() if self.dest.exists() else None
        backups = self.dest.parent / "config-backups"
        backups_before = set(backups.glob("*")) if backups.exists() else None
        with self.assertRaises(configure_paseo.ConfigError) as caught:
            self.run_managed(overlay=overlay, shared=shared)
        self.assertIn(message_part, str(caught.exception))
        self.assertEqual(before, self.dest.read_bytes() if self.dest.exists() else None)
        if backups_before is None:
            self.assertFalse(backups.exists())
        else:
            self.assertEqual(backups_before, set(backups.glob("*")))
        self.assertEqual(list(self.dest.parent.glob(".paseo-config-*")), [])

    def test_fresh_boot_serializes_prompt_and_notes(self):
        config = self.run_managed()
        lead = by_id(config)["lead"]
        self.assertEqual(lead["systemPrompt"], PROMPT.rstrip("\n"))
        self.assertEqual(lead["notes"], "Admin lead notes.")
        self.assertNotIn("systemPromptFile", lead)
        worker = by_id(config)["worker"]
        self.assertNotIn("systemPrompt", worker)
        self.assertEqual(worker["notes"], "Admin worker notes.")
        self.assertEqual([profile["id"] for profile in profiles(config)], ["lead", "worker"])
        self.assertFalse(config["daemon"]["relay"]["enabled"])
        self.assertTrue(config["daemon"]["mcp"]["injectIntoAgents"])
        self.assertEqual(config["agents"]["providers"]["opencode"]["models"], MODELS)
        self.assertFalse(config["agents"]["providers"]["opencode-worker"]["paseoTools"]["enabled"])
        self.assertEqual(list(config), ["$schema", "version", "pluginsEnabled", "plugins",
                                        "daemon", "agents"])

    def test_managed_bundles_win_over_stale_saved_state(self):
        stale = {
            "plugins": {"user-plugin": {"source": "directory", "path": "/home/p", "enabled": True},
                        "genui": {"source": "directory", "path": "/stale/genui", "enabled": True}},
            "daemon": {"mcp": {"enabled": False, "injectIntoAgents": False},
                       "relay": {"enabled": True},
                       "agentProfiles": [CUSTOM,
                                         {"id": "lead", "name": "Lead", "provider": "opencode",
                                          "model": "cogito/flashnext-deleuze",
                                          "systemPrompt": "stale mandate", "notes": "stale notes"},
                                         {"id": "worker", "name": "Worker", "provider": "opencode-worker",
                                          "model": "cogito/flashnext-deleuze",
                                          "systemPrompt": "mandate leak", "notes": "stale"}]},
            "agents": {"providers": {"opencode-worker": {"enabled": True, "extends": "opencode",
                                                         "paseoTools": {"enabled": True},
                                                         "models": MODELS},
                                     "opencode": {"enabled": True, "models": MODELS},
                                     "claude": {"enabled": True}}},
        }
        self.dest.write_text(json.dumps(stale))
        config = self.run_managed()
        self.assertEqual([profile["id"] for profile in profiles(config)], ["lead", "worker", "coding"])
        lead = by_id(config)["lead"]
        self.assertEqual(lead["systemPrompt"], PROMPT.rstrip("\n"))
        self.assertEqual(lead["notes"], "Admin lead notes.")
        self.assertNotIn("systemPrompt", by_id(config)["worker"])
        self.assertEqual(by_id(config)["coding"], CUSTOM)
        self.assertEqual(config["plugins"]["user-plugin"], stale["plugins"]["user-plugin"])
        self.assertEqual(config["plugins"]["genui"], SHARED["plugins"]["genui"])
        self.assertTrue(config["daemon"]["mcp"]["injectIntoAgents"])
        self.assertFalse(config["daemon"]["relay"]["enabled"])
        self.assertFalse(config["agents"]["providers"]["opencode-worker"]["paseoTools"]["enabled"])
        self.assertFalse(config["agents"]["providers"]["claude"]["enabled"])
        self.assertNotIn("opencode/tidepool-alpha-free",
                         json.dumps(config["agents"]["providers"]))

    def test_role_overlay_notes_win_and_prompt_file_is_shared(self):
        overlay = {"profileNotes": {"lead": "Coder lead notes.",
                                    "worker": "Coder worker notes."}, "removeProfiles": []}
        config = self.run_managed(overlay=overlay)
        self.assertEqual(by_id(config)["lead"]["notes"], "Coder lead notes.")
        self.assertEqual(by_id(config)["lead"]["systemPrompt"], PROMPT.rstrip("\n"))

    def test_remove_profiles_drops_saved_custom_profile(self):
        self.dest.write_text(json.dumps({"plugins": {}, "daemon": {"agentProfiles": [CUSTOM]}}))
        config = self.run_managed(overlay={"profileNotes": OVERLAY["profileNotes"],
                                           "removeProfiles": ["coding"]})
        self.assertNotIn("coding", by_id(config))
        self.assertEqual([profile["id"] for profile in profiles(config)], ["lead", "worker"])

    def test_remove_profiles_cannot_target_managed(self):
        self.expect_refused("cannot remove managed profiles",
                            overlay={"profileNotes": OVERLAY["profileNotes"], "removeProfiles": ["lead"]})

    def test_second_run_is_byte_identical_and_backups_original(self):
        first = self.run_managed()
        self.dest.write_text(json.dumps(first) + " ")
        first_bytes = json.dumps(first, indent=2) + "\n"
        self.run_managed()
        self.assertEqual(json.loads(self.dest.read_text()), first)
        self.dest.write_text(first_bytes)
        self.run_managed()
        self.assertEqual(self.dest.read_text(), first_bytes)
        import hashlib
        backup = self.dest.parent / "config-backups" / \
            f"config.json.{hashlib.sha256(first_bytes.encode()).hexdigest()}.json"
        self.assertTrue(backup.exists())

    def test_duplicate_profile_ids_refused(self):
        shared = json.loads(json.dumps(SHARED))
        shared["agentProfiles"].append(dict(SHARED["agentProfiles"][0]))
        self.expect_refused("unique ids", shared=shared)

    def test_unknown_provider_or_model_refused(self):
        shared = json.loads(json.dumps(SHARED))
        shared["agentProfiles"][0]["model"] = "cogito/nope"
        self.expect_refused("not advertised", shared=shared)
        shared = json.loads(json.dumps(SHARED))
        shared["agentProfiles"][1]["provider"] = "claude"
        self.expect_refused("disabled", shared=shared)

    def test_thinking_option_not_advertised_refused(self):
        shared = json.loads(json.dumps(SHARED))
        shared["agentProfiles"][0]["thinkingOptionId"] = "max"
        self.expect_refused("thinkingOptionId", shared=shared)

    def test_overlay_or_ownership_mismatch_refused(self):
        self.expect_refused("unknown managed profiles",
                            overlay={"profileNotes": dict(OVERLAY["profileNotes"], ghost="x"),
                                     "removeProfiles": []})
        shared = json.loads(json.dumps(SHARED))
        shared["managedProfiles"] = ["lead"]
        self.expect_refused("must name the same ids", shared=shared)

    def test_missing_prompt_file_or_empty_note_refused(self):
        (self.shared_dir / "lead-system-prompt.md").unlink()
        self.expect_refused("systemPromptFile is missing")
        self.expect_refused("non-empty profileNotes",
                            overlay={"profileNotes": {"lead": " ", "worker": "w"},
                                     "removeProfiles": []})

    def test_prompt_file_cannot_escape_shared_dir(self):
        shared = json.loads(json.dumps(SHARED))
        shared["agentProfiles"][0]["systemPromptFile"] = "../secret"
        self.expect_refused("plain file name", shared=shared)

    def test_prompt_file_must_name_a_regular_file(self):
        for escape in (os.curdir, os.pardir, "..data/lead-system-prompt.md", "./", "lead.md/"):
            with self.subTest(systemPromptFile=escape):
                shared = json.loads(json.dumps(SHARED))
                shared["agentProfiles"][0]["systemPromptFile"] = escape
                self.expect_refused("plain file name", shared=shared)
        (self.shared_dir / "self-dir").symlink_to(self.shared_dir)
        shared = json.loads(json.dumps(SHARED))
        shared["agentProfiles"][0]["systemPromptFile"] = "self-dir"
        self.expect_refused("missing from the shared directory", shared=shared)

    def test_config_map_style_symlinked_prompt_is_accepted(self):
        projected = self.root / "projected"
        (projected / "..data").mkdir(parents=True)
        (projected / "..data" / "lead-system-prompt.md").write_text(PROMPT)
        (projected / "profiles.json").write_text((self.shared_dir / "profiles.json").read_text())
        (projected / "lead-system-prompt.md").symlink_to("..data/lead-system-prompt.md")
        configure_paseo.configure_managed(projected, self.overlay, self.dest)
        self.assertEqual(by_id(json.loads(self.dest.read_text()))["lead"]["systemPrompt"],
                         PROMPT.rstrip("\n"))

    def test_overlay_rejects_unknown_keys(self):
        self.expect_refused("unsupported keys",
                            overlay={"profileNotes": OVERLAY["profileNotes"],
                                     "removeProfiles": [], "paseoTools": {"enabled": True}})

    def test_stale_saved_profiles_with_bad_shape_refused(self):
        self.dest.write_text(json.dumps({"daemon": {"agentProfiles": [{"name": "no-id"}]}}))
        self.expect_refused("non-empty string ids")

    def test_missing_inputs_refused(self):
        configure_paseo.configure_managed(self.shared_dir, self.overlay, self.dest)
        self.overlay.unlink()
        before = self.dest.read_bytes()
        with self.assertRaises(configure_paseo.ConfigError):
            configure_paseo.configure_managed(self.shared_dir, self.overlay, self.dest)
        self.assertEqual(before, self.dest.read_bytes())

    def test_edit_between_saved_read_and_backup_is_refused(self):
        concurrent = json.dumps({"daemon": {"agentProfiles": [{"id": "late", "name": "Late"}]}})
        self.dest.write_text(concurrent)
        captured = json.dumps({"daemon": {"agentProfiles": [{"id": "first", "name": "First"}]}})
        self.dest.write_text(captured)
        real_parse = configure_paseo.parse_saved

        def edit_after_read(original):
            saved = real_parse(original)
            self.dest.write_text(concurrent)
            return saved

        with mock.patch.object(configure_paseo, "parse_saved", side_effect=edit_after_read):
            with self.assertRaisesRegex(RuntimeError, "changed during startup"):
                configure_paseo.configure_managed(self.shared_dir, self.overlay, self.dest)
        self.assertEqual(self.dest.read_text(), concurrent)
        backup = self.dest.parent / "config-backups" / \
            f"config.json.{hashlib.sha256(captured.encode()).hexdigest()}.json"
        self.assertEqual(backup.read_text(), captured)
        self.assertEqual(list(self.dest.parent.glob(".paseo-config-*")), [])


class LegacyMode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.template = self.root / "template.json"
        self.dest = self.root / "home/.paseo/config.json"
        self.dest.parent.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_arg_seeding_still_preserves_plugins_and_profiles(self):
        self.template.write_text(json.dumps({
            "version": 1, "plugins": {"genui": {"source": "directory", "path": "/opt/g", "enabled": True}},
            "daemon": {"relay": {"enabled": False}}}))
        self.dest.write_text(json.dumps({
            "version": 1, "plugins": {"user": {"enabled": True}},
            "daemon": {"agentProfiles": [CUSTOM]}}))
        configure_paseo.configure(self.template, self.dest)
        config = json.loads(self.dest.read_text())
        self.assertEqual(config["plugins"], {"user": {"enabled": True},
                                             "genui": {"source": "directory", "path": "/opt/g", "enabled": True}})
        self.assertEqual(config["daemon"]["agentProfiles"], [CUSTOM])
        self.assertFalse(config["daemon"]["relay"]["enabled"])

    def test_two_arg_seeding_on_fresh_destination(self):
        self.template.write_text(json.dumps({"version": 1, "plugins": {}}))
        configure_paseo.configure(self.template, self.dest)
        self.assertEqual(json.loads(self.dest.read_text()), {"version": 1, "plugins": {}})

    def test_legacy_mode_compares_against_the_bytes_it_parsed(self):
        self.template.write_text(json.dumps({"version": 1, "plugins": {}}))
        captured = json.dumps({"daemon": {"agentProfiles": [{"id": "first", "name": "First"}]}})
        concurrent = json.dumps({"daemon": {"agentProfiles": [{"id": "late", "name": "Late"}]}})
        self.dest.write_text(captured)
        real_parse = configure_paseo.parse_saved

        def edit_after_read(original):
            saved = real_parse(original)
            self.dest.write_text(concurrent)
            return saved

        with mock.patch.object(configure_paseo, "parse_saved", side_effect=edit_after_read):
            with self.assertRaisesRegex(RuntimeError, "changed during startup"):
                configure_paseo.configure(self.template, self.dest)
        self.assertEqual(self.dest.read_text(), concurrent)
        self.assertEqual(list(self.dest.parent.glob(".paseo-config-*")), [])


class CommandLineMode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.template = self.root / "template.json"
        self.template.write_text(json.dumps({"version": 1, "plugins": {}}))
        self.shared_dir = self.root / "profiles"
        self.shared_dir.mkdir()
        (self.shared_dir / "profiles.json").write_text(json.dumps(SHARED))
        (self.shared_dir / "lead-system-prompt.md").write_text(PROMPT)
        self.overlay = self.root / "overlay.json"
        self.overlay.write_text(json.dumps(OVERLAY))
        self.dest = self.root / "home/.paseo/config.json"
        self.dest.parent.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_paths_seed_from_the_template(self):
        self.assertEqual(configure_paseo.main(["configure-paseo.py",
                                               str(self.template), str(self.dest)]), 0)
        self.assertEqual(json.loads(self.dest.read_text()), {"version": 1, "plugins": {}})

    def test_three_paths_merge_the_shared_source_and_overlay(self):
        self.assertEqual(configure_paseo.main(["configure-paseo.py", str(self.shared_dir),
                                               str(self.overlay), str(self.dest)]), 0)
        config = json.loads(self.dest.read_text())
        self.assertEqual([profile["id"] for profile in config["daemon"]["agentProfiles"]],
                         ["lead", "worker"])

    def test_any_other_argument_count_is_a_usage_error(self):
        for argv in (["configure-paseo.py"], ["configure-paseo.py", "one"],
                     ["configure-paseo.py", "a", "b", "c", "d"]):
            with self.subTest(argv=argv):
                self.assertEqual(configure_paseo.main(argv), 2)
        self.assertFalse(self.dest.exists())


class SharedSourceFiles(unittest.TestCase):
    SHARED_DIR = ROOT / "services/opencode/profiles"

    def test_shared_source_has_no_admin_only_endpoints(self):
        blob = ""
        for path in sorted(self.SHARED_DIR.iterdir()):
            blob += path.read_text()
        lowered = blob.lower()
        for forbidden in ("camofox", "vmcp", "toolhive", "kubeconfig", "flux-mcp", "github", "1password"):
            self.assertNotIn(forbidden, lowered)

    def test_lead_prompt_file_matches_shared_lead_bundle_reference(self):
        shared = json.loads((self.SHARED_DIR / "profiles.json").read_text())
        lead = next(p for p in shared["agentProfiles"] if p["id"] == "lead")
        prompt = (self.SHARED_DIR / lead["systemPromptFile"]).read_text()
        self.assertTrue(prompt.strip())
        self.assertNotIn("[paseo-plugin-genui]", prompt)
        self.assertIn("create_agent", prompt)
        self.assertNotIn("systemPrompt", lead)

    def test_each_role_overlay_assembles_the_managed_pair(self):
        from paseo_effective import effective_paseo
        expected = {
            "kubernetes/apps/llm/opencode/app/paseo-role-config.yaml":
                ["lead", "lead-neon", "worker", "worker-qwen4", "inbox-evaluator"],
            "kubernetes/apps/coding/opencode-coding/app/paseo-role-config.yaml":
                ["lead", "lead-neon", "worker", "worker-qwen4"],
        }
        for app, ids in expected.items():
            with self.subTest(overlay=app):
                config = effective_paseo(ROOT / app)
                managed = config["daemon"]["agentProfiles"]
                self.assertEqual([profile["id"] for profile in managed], ids)
                self.assertTrue(all(profile["notes"].strip() for profile in managed))
                self.assertEqual(config["daemon"]["relay"], {"enabled": False})
                by_id = {profile["id"]: profile for profile in managed}
                self.assertIn("systemPrompt", by_id["lead"])
                self.assertEqual(by_id["lead-neon"]["systemPrompt"], by_id["lead"]["systemPrompt"])
                self.assertNotIn("systemPrompt", by_id["worker"])
                self.assertNotIn("systemPrompt", by_id["worker-qwen4"])
                if "inbox-evaluator" in by_id:
                    self.assertTrue(by_id["inbox-evaluator"]["systemPrompt"].strip())

    def test_inbox_evaluator_profile_is_admin_only(self):
        from paseo_effective import effective_paseo
        admin = effective_paseo(ROOT / "kubernetes/apps/llm/opencode/app/paseo-role-config.yaml")
        coder = effective_paseo(
            ROOT / "kubernetes/apps/coding/opencode-coding/app/paseo-role-config.yaml")
        admin_ids = [profile["id"] for profile in admin["daemon"]["agentProfiles"]]
        coder_ids = [profile["id"] for profile in coder["daemon"]["agentProfiles"]]
        self.assertIn("inbox-evaluator", admin_ids)
        self.assertNotIn("inbox-evaluator", coder_ids)
        evaluator = next(profile for profile in admin["daemon"]["agentProfiles"]
                         if profile["id"] == "inbox-evaluator")
        self.assertEqual(evaluator["provider"], "opencode")
        self.assertEqual(evaluator["model"], "cogito-sub/gpt-6-astra")
        self.assertEqual(evaluator["thinkingOptionId"], "low")
        self.assertNotIn("hosts", evaluator)
        from paseo_effective import role_overlay
        self.assertIn("never an isolation boundary",
                      role_overlay(ROOT / "kubernetes/apps/llm/opencode/app/paseo-role-config.yaml")
                      ["profileNotes"]["inbox-evaluator"])

    def test_host_scoped_profile_is_hidden_without_matching_host(self):
        with tempfile.TemporaryDirectory() as directory:
            shared_dir = Path(directory)
            shared = {
                "version": 1,
                "plugins": {"genui": {"source": "directory", "path": "/opt/genui",
                                      "enabled": True}},
                "daemon": {"mcp": {"enabled": True},
                           "agentProfiles": [
                        {"id": "shared", "name": "Shared", "provider": "opencode",
                         "model": "cogito/flashnext-deleuze"},
                        {"id": "restricted", "name": "Restricted", "provider": "opencode",
                         "model": "cogito/flashnext-deleuze", "hosts": ["administration"]}]},
                "agents": {"providers": {}},
                "providers": {"opencode": {"enabled": True, "models": [
                    {"id": "cogito/flashnext-deleuze",
                     "thinkingOptions": [{"id": "xhigh", "label": "Extra High"}]}]}},
                "agentProfiles": [
                    {"id": "shared", "name": "Shared", "provider": "opencode",
                     "model": "cogito/flashnext-deleuze"},
                    {"id": "restricted", "name": "Restricted", "provider": "opencode",
                     "model": "cogito/flashnext-deleuze", "hosts": ["administration"]}],
                "managedProfiles": ["shared", "restricted"],
            }
            (shared_dir / "profiles.json").write_text(json.dumps(shared))
            notes = {"shared": "n", "restricted": "n"}
            unhosted = {"profileNotes": notes, "removeProfiles": []}
            managed, managed_ids, _ = configure_paseo.build_managed(shared, unhosted, shared_dir)
            built = managed["daemon"]["agentProfiles"]
            self.assertEqual([profile["id"] for profile in built], ["shared"])
            self.assertEqual(managed_ids, {"shared", "restricted"})

            administration = {"host": "administration", "profileNotes": notes,
                              "removeProfiles": []}
            managed, _, _ = configure_paseo.build_managed(shared, administration, shared_dir)
            self.assertEqual([profile["id"] for profile in managed["daemon"]["agentProfiles"]],
                             ["shared", "restricted"])

    def test_invalid_hosts_declaration_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            shared_dir = Path(directory)
            shared = {
                "version": 1,
                "plugins": {"genui": {"source": "directory", "path": "/opt/genui",
                                      "enabled": True}},
                "daemon": {"agentProfiles": [{"id": "p", "name": "P", "provider": "opencode",
                                              "model": "cogito/flashnext-deleuze"}]},
                "agents": {"providers": {}},
                "providers": {"opencode": {"enabled": True, "models": [
                    {"id": "cogito/flashnext-deleuze",
                     "thinkingOptions": [{"id": "xhigh", "label": "Extra High"}]}]}},
                "agentProfiles": [{"id": "p", "name": "P", "provider": "opencode",
                                   "model": "cogito/flashnext-deleuze", "hosts": []}],
                "managedProfiles": ["p"],
            }
            (shared_dir / "profiles.json").write_text(json.dumps(shared))
            overlay = {"host": "coding", "profileNotes": {"p": "n"}, "removeProfiles": []}
            with self.assertRaises(configure_paseo.ConfigError):
                configure_paseo.build_managed(shared, overlay, shared_dir)

    def test_fleet_gateway_guidance_is_admin_only(self):
        from paseo_effective import role_overlay
        admin = role_overlay(ROOT / "kubernetes/apps/llm/opencode/app/paseo-role-config.yaml")
        coder = role_overlay(ROOT / "kubernetes/apps/coding/opencode-coding/app/paseo-role-config.yaml")
        self.assertTrue(any("agents.find_tool" in note for note in admin["profileNotes"].values()))
        for profile_id, note in coder["profileNotes"].items():
            with self.subTest(profile=profile_id):
                for forbidden in ("agents.find_tool", "agents.call_tool", "vmcp", "4483",
                                  "camofox", "kubeconfig", "toolhive"):
                    self.assertNotIn(forbidden, note)


if __name__ == "__main__":
    unittest.main()
