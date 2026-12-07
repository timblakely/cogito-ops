"""Cheap recipe checks; actual executables are exercised by smoke.sh in-cluster."""
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parent

class ImageRecipeTests(unittest.TestCase):
    def test_requested_tools_and_native_dependencies(self):
        packages = (ROOT / "packages.txt").read_text().splitlines()
        self.assertEqual(len(packages), len(set(packages)))
        required = {"git", "jujutsu", "bash", "ripgrep", "curl", "jq", "yq-go",
                    "yamlfmt", "yamllint", "coreutils", "build-base", "sops", "age"}
        self.assertFalse(required - set(packages))
        self.assertTrue(all(re.fullmatch(r"[a-z0-9+-]+", p) for p in packages))

    def test_pinned_cpu_build_tools(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("CMAKE_VERSION=4.2.3-r0", dockerfile)
        self.assertIn("NINJA_VERSION=1.13.2-r1", dockerfile)
        self.assertIn("ninja-is-really-ninja", dockerfile)
        smoke = (ROOT / "smoke.sh").read_text()
        for tool in ("cmake", "ctest", "ninja"):
            self.assertIn(tool, smoke)

    def test_pinned_bases_and_nonroot_smoke(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("KUBECTL_VERSION=1.34.2", dockerfile)
        self.assertIn("kubectl.sha256", dockerfile)
        self.assertIn("USER 1000", dockerfile)
        self.assertGreater(dockerfile.index("RUN opencode-image-check"),
                           dockerfile.index("USER 1000"))
        self.assertRegex(dockerfile, r"FROM ghcr.io/jdx/mise@sha256:[0-9a-f]{64}")
        self.assertNotRegex(dockerfile, r"(?m)^(?:ARG|ENV) .*?(?:TOKEN|PASSWORD)=")

    def test_admin_clis_pinned_and_headless_helper_ships(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("TALOS_VERSION=1.14.4", dockerfile)
        self.assertIn("TALHELPER_VERSION=3.0.38", dockerfile)
        self.assertIn("OP_VERSION=2.42.0", dockerfile)
        self.assertIn("AGY_VERSION=1.5.25", dockerfile)
        self.assertRegex(dockerfile, r"(?m)^ARG AGY_SHA512=[0-9a-f]{128}$")
        self.assertEqual(3, len(re.findall(
            r"(?m)^ARG (?:TALOSCTL|TALHELPER|OP)_SHA256=[0-9a-f]{64}$", dockerfile)))
        self.assertIn("COPY op-headless /usr/local/bin/op-headless", dockerfile)
        self.assertTrue((ROOT / "recovery" / "op-headless").is_file())
        script = (ROOT / "build/build.sh").read_text()
        self.assertEqual(2, script.count("op-headless"))
        self.assertIn("recovery/op-headless", (ROOT / "kustomization.yaml").read_text())
        smoke = (ROOT / "smoke.sh").read_text()
        for needle in ("talosctl version --client", "talhelper --version",
                       "op --version", "agy --version", "OP_SERVICE_ACCOUNT_TOKEN_FILE"):
            self.assertIn(needle, smoke)

    def test_lead_defaults_plugin_ships_verified_and_read_only(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("COPY lead-defaults /opt/paseo-lead-defaults/lead-defaults", dockerfile)
        self.assertIn("COPY test_lead_defaults.mjs test_lead_default_plugin.mjs /opt/paseo-compat/",
                      dockerfile)
        self.assertIn("LEAD_DEFAULTS_ROOT=/opt/paseo-lead-defaults/lead-defaults", dockerfile)
        self.assertLess(dockerfile.index("COPY lead-defaults "),
                        dockerfile.index("node --test /opt/paseo-compat/test_lead_defaults.mjs"))
        smoke = (ROOT / "smoke.sh").read_text()
        for needle in ("/opt/paseo-lead-defaults/lead-defaults/paseo-plugin.json",
                       "[ ! -w /opt/paseo-lead-defaults/lead-defaults/index.server.ts ]"):
            self.assertIn(needle, smoke)

    def test_lead_defaults_reaches_the_build_context_and_the_recipe_hash(self):
        generator_file = (ROOT / "kustomization.yaml").read_text()
        script = (ROOT / "build/build.sh").read_text()
        hashed = script.split("recipe=$(cd /scripts && sha256sum ", 1)[1].split(" | sha256sum", 1)[0]
        layout = {
            "lead-defaults.paseo-plugin.json": "paseo-plugin.json",
            "lead-defaults.package.json": "package.json",
            "lead-defaults.index.server.ts": "index.server.ts",
            "lead-defaults.shared.lead-defaults.js": "shared/lead-defaults.js",
        }
        for key, dest in layout.items():
            self.assertIn(f"{key}=lead-defaults/{dest}", generator_file)
            self.assertIn(f'"{key}:{dest}"', script)
            self.assertIn(key, hashed)
        for name in ("test_lead_defaults.mjs", "test_lead_default_plugin.mjs"):
            self.assertIn(f"- {name}\n", generator_file)
            self.assertIn(name, hashed)
        self.assertIn("dest=$context/lead-defaults/${entry#*:}", script)
        self.assertIn('mkdir -p "$(dirname "$dest")"', script)

    def test_recipe_config_map_keys_are_api_valid(self):
        spec = yaml.safe_load((ROOT / "kustomization.yaml").read_text())
        entries = next(generator["files"] for generator in spec["configMapGenerator"]
                       if generator["name"] == "opencode-image-build")
        for entry in entries:
            key = entry.split("=", 1)[0] if "=" in entry else Path(entry).name
            self.assertRegex(key, r"^[-._a-zA-Z0-9]+$", f"invalid ConfigMap key {key}")
        self.assertEqual(len(entries), len(set(
            entry.split("=", 1)[0] if "=" in entry else Path(entry).name for entry in entries)))

    def test_lan_only_bounded_builder(self):
        script = (ROOT / "build/build.sh").read_text()
        self.assertIn("registry.timblakely.com/timblakely/opencode-cogito:homeops-", script)
        self.assertNotIn("ghcr.io", script)
        self.assertIn("defaultCgroupParent", script)
        self.assertIn('"$quota" != max', script)
        self.assertIn('"$memory" != max', script)
        self.assertIn('"/proc/$daemon/cgroup"', script)
        self.assertIn("--metadata-file /scratch/image-metadata.json", script)
        job = (ROOT / "build/job.yaml").read_text()
        for required in ("activeDeadlineSeconds: 3600", "automountServiceAccountToken: false",
                         "preemptionPolicy: Never", "registry-build-auth", "kristeva"):
            self.assertIn(required, job)
        self.assertNotIn("nvidia.com/gpu", job)
        self.assertNotIn("hostPath:", job)

    def test_hosted_ci_does_not_publish_images(self):
        workflow = (ROOT.parents[1] / ".github/workflows/opencode-image.yaml").read_text()
        for forbidden in ("docker push", "docker build", "packages: write", "docker login",
                          "ghcr.io/", "skopeo copy", "buildah push", "kaniko"):
            self.assertNotIn(forbidden, workflow)

if __name__ == "__main__":
    unittest.main()
