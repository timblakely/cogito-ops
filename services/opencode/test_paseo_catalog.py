"""Paseo's replacement catalogue must retain OpenCode's thinking variants.

Both provider entries are asserted: `opencode` (the lead, which carries Paseo's
own tools) and `opencode-worker` (the worker entry, whose whole point is that it
carries none). `models` is not inherited through `extends`, so a worker that
launched with an incomplete list would silently advertise OpenCode's bundled
free tier -- model names that exist nowhere in this repo -- which is the guard
this file exists to hold.

The `lead-defaults` plugin makes the saved Lead profile the default launch
bundle for new sessions on the lead provider, so the pinned catalogue default,
the Lead profile, and the plugin's own sources are asserted here too: the
profile stays the only place the orchestration mandate is written.
"""
import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "kubernetes/apps/llm/opencode/app"
LEAD_DEFAULTS = ROOT / "services/opencode/lead-defaults"

CATALOG_PROVIDERS = ("opencode", "opencode-worker")

LEAD_DEFAULTS_SOURCE = {
    "source": "directory",
    "path": "/opt/paseo-lead-defaults/lead-defaults",
    "enabled": True,
}

def embedded_config(filename, key):
    return json.loads(yaml.safe_load((APP / filename).read_text())["data"][key])

def variant_ids(model):
    generated = model.get("capabilities", {}).get("reasoning", {}).get("effort", [])
    explicit = [variant["id"] for variant in model.get("variants", [])]
    return list(dict.fromkeys([*generated, *explicit]))

class PaseoCatalogTests(unittest.TestCase):
    def test_explicit_variants_extend_and_override_generated_variants(self):
        self.assertEqual(variant_ids({
            "capabilities": {"reasoning": {"effort": ["low", "high"]}},
            "variants": [{"id": "high"}, {"id": "max"}],
        }), ["low", "high", "max"])

    def test_managed_genui_and_native_tools_are_enabled_at_fresh_boot(self):
        paseo = embedded_config("paseo-config.yaml", "config.json")
        self.assertTrue(paseo.get("pluginsEnabled", False))
        self.assertTrue(paseo["daemon"]["mcp"]["injectIntoAgents"])
        self.assertEqual(paseo["plugins"]["genui"], {
            "source": "directory",
            "path": "/opt/paseo-genui/node_modules/paseo-plugin-genui",
            "enabled": True,
        })

    def test_replacement_models_preserve_opencode_variants(self):
        opencode = embedded_config("opencode-config.yaml", "opencode.json")
        paseo = embedded_config("paseo-config.yaml", "config.json")
        providers = paseo["agents"]["providers"]
        expected = {
            f"{provider_id}/{model_id}": model
            for provider_id, provider in opencode["providers"].items()
            for model_id, model in provider["models"].items()
        }
        for provider_id in CATALOG_PROVIDERS:
            with self.subTest(provider=provider_id):
                models = providers[provider_id]["models"]
                self.assertEqual(len(models), len(expected))
                self.assertEqual({model["id"] for model in models}, set(expected))
                self.assertEqual(
                    sum(model.get("isDefault", False) for model in models), 1)
                for model in models:
                    with self.subTest(model=model["id"]):
                        ids = variant_ids(expected[model["id"]])
                        self.assertIn("thinkingOptions", model)
                        options = model["thinkingOptions"]
                        self.assertEqual([option["id"] for option in options], ids)
                        self.assertTrue(all(option["label"].strip() for option in options))

    def test_worker_entry_is_the_one_that_drops_the_paseo_catalog(self):
        """Only workers drop the native catalog; runtime probes verify the split.

        The deployed ancestry-aware GenUI hook fixes the storage-env isolation
        error for derived OpenCode providers. A real worker has launched and
        called list_hosts through the gateway; a lead has called native
        list_hosts and render_ui. This test guards configuration, not those live
        behaviors. See kubernetes/apps/llm/toolhive/README.md,
        "Shared-service worker split".
        """
        paseo = embedded_config("paseo-config.yaml", "config.json")
        providers = paseo["agents"]["providers"]
        worker = providers["opencode-worker"]
        self.assertEqual(worker["extends"], "opencode")
        self.assertTrue(worker["label"].strip())
        self.assertFalse(worker["paseoTools"]["enabled"])
        for provider_id in CATALOG_PROVIDERS:
            with self.subTest(provider=provider_id):
                enabled = providers[provider_id].get("paseoTools", {}).get("enabled", True)
                self.assertEqual(enabled, provider_id != "opencode-worker")

    def test_agent_profiles_launch_from_declared_providers_and_models(self):
        """Profiles are advisory, so their provider/model must be real strings.

        `daemon.agentProfiles` (not `agents.agentProfiles`) is an array of
        {id, name, provider, model, notes}. The schema is passthrough, so a key
        the daemon ignores -- `extends`, `label` -- would sit here forever
        pretending to do something, and a model the provider does not advertise
        would fail only when someone launches it.
        """
        paseo = embedded_config("paseo-config.yaml", "config.json")
        profiles = paseo["daemon"]["agentProfiles"]
        providers = paseo["agents"]["providers"]
        self.assertEqual([profile["id"] for profile in profiles], ["lead", "worker"])
        self.assertIn("opencode-worker/cogito/flashnext-deleuze", profiles[0]["notes"])
        self.assertIn("agents.find_tool", profiles[1]["notes"])
        self.assertIn("agents.call_tool", profiles[1]["notes"])
        self.assertIn("initialPrompt", profiles[0]["notes"])
        for profile in profiles:
            with self.subTest(profile=profile["id"]):
                for key in ("id", "name", "provider", "notes"):
                    self.assertTrue(profile[key].strip(), key)
                self.assertNotIn("DOES NOT LAUNCH", profile["notes"])
                self.assertNotIn("measured broken", profile["notes"])
                self.assertNotIn("extends", profile)
                self.assertIn(profile["provider"], providers)
                self.assertTrue(providers[profile["provider"]]["enabled"])
                advertised = {model["id"] for model in providers[profile["provider"]]["models"]}
                self.assertIn(profile["model"], advertised)
                disabled = providers[profile["provider"]].get(
                    "paseoTools", {}).get("enabled", True) is False
                self.assertEqual(disabled, profile["id"] == "worker")

    def test_worker_stays_on_this_host(self):
        """The MCP catalog can only reach this pod while the relay is off.

        list_hosts reports zero destination hosts, so `create_agent` and
        `create_workspace` land here. Enabling the relay (or registering a host)
        would let them run somewhere else.
        """
        paseo = embedded_config("paseo-config.yaml", "config.json")
        self.assertFalse(paseo["daemon"]["relay"]["enabled"])
        self.assertTrue(paseo["daemon"]["mcp"]["enabled"])

def default_models(models):
    return [model["id"] for model in models if model.get("isDefault")]


def default_thinking_options(model):
    return [option["id"] for option in model.get("thinkingOptions", []) if option.get("isDefault")]


def lead_defaults_sources():
    return {
        path.relative_to(LEAD_DEFAULTS).as_posix(): path.read_text()
        for path in sorted(LEAD_DEFAULTS.rglob("*"))
        if path.is_file()
    }


class LeadDefaultsTests(unittest.TestCase):
    """New lead sessions inherit the saved Lead bundle; workers never inherit a mandate.

    The plugin reads `daemon.agentProfiles` through `paseo.config.get()` at creation,
    so the ConfigMap cannot pin the orchestration mandate anywhere: it pins the
    catalogue default the same Lead profile uses, and the plugin directory must stay
    free of prompt text.
    """

    def setUp(self):
        paseo = embedded_config("paseo-config.yaml", "config.json")
        self.paseo = paseo
        self.profiles = {profile["id"]: profile for profile in paseo["daemon"]["agentProfiles"]}
        self.providers = paseo["agents"]["providers"]

    def test_the_lead_defaults_plugin_is_managed_on_this_host(self):
        self.assertTrue(self.paseo["pluginsEnabled"])
        self.assertEqual(self.paseo["plugins"]["lead-defaults"], LEAD_DEFAULTS_SOURCE)

    def test_the_lead_profile_is_the_pinned_catalogue_default(self):
        pinned = [model for model in self.providers["opencode"]["models"]
                  if model.get("isDefault")]
        lead = self.profiles["lead"]
        self.assertEqual([model["id"] for model in pinned], [lead["model"]])
        self.assertEqual(default_thinking_options(pinned[0]), [lead["thinkingOptionId"]])
        self.assertEqual(lead["modeId"], "build")
        self.assertTrue(lead["options"]["auto_accept"])

    def test_the_lead_prompt_is_owned_by_the_saved_profile(self):
        self.assertNotIn("systemPrompt", self.profiles["lead"])
        self.assertNotIn("appendSystemPrompt", self.paseo["daemon"])

    def test_worker_defaults_are_untouched(self):
        worker = self.profiles["worker"]
        self.assertEqual(default_models(self.providers["opencode-worker"]["models"]),
                         [worker["model"]])
        self.assertNotIn("systemPrompt", worker)
        self.assertEqual(default_thinking_options(
            next(model for model in self.providers["opencode-worker"]["models"]
                 if model.get("isDefault"))), [])

    def test_the_mandate_is_never_copied_into_the_plugin(self):
        sources = lead_defaults_sources()
        self.assertIn("shared/lead-defaults.js", sources)
        self.assertIn("agent.create.before", sources["index.server.ts"])
        for name, source in sources.items():
            with self.subTest(source=name):
                lowered = source.lower()
                for forbidden in ("delegate", "delegation", "create_agent",
                                  "orchestrat", "worker profile"):
                    self.assertNotIn(forbidden, lowered)

    def test_the_plugin_directory_is_a_self_contained_directory_source(self):
        manifest = json.loads((LEAD_DEFAULTS / "paseo-plugin.json").read_text())
        self.assertEqual(manifest["id"], "lead-defaults")
        self.assertEqual(manifest["requirements"], {"paseo": ">=0.17.0"})
        package = json.loads((LEAD_DEFAULTS / "package.json").read_text())
        self.assertEqual(package["type"], "module")
        self.assertTrue((LEAD_DEFAULTS / "index.server.ts").is_file())


if __name__ == "__main__":
    unittest.main()
