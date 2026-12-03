"""Coding sandbox catalog tool delivery guards (`install-jq`)."""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
HELMRELEASE = ROOT / "kubernetes/apps/coding/opencode-coding/app/helmrelease.yaml"
CATALOG = ROOT / "services/inbox/catalog/approved-sources.json"
POLICY = ROOT / "services/opencode/handoff/policy.json"
SCRATCH_ROOT = Path("/tmp/opencode/catalog-tool-delivery")
SH = "/bin/sh"
ZERO_DIGEST = "0" * 64

VALUES = yaml.safe_load(HELMRELEASE.read_text())["spec"]["values"]
CONTROLLER = VALUES["controllers"]["opencode-coding"]
INSTALLER = CONTROLLER["initContainers"]["install-jq"]
SCRIPT = INSTALLER["args"][0]


def catalog_entry(catalog_id):
    entries = json.loads(CATALOG.read_text())["entries"]
    return next(entry for entry in entries if entry["id"] == catalog_id)


def install_jq_block():
    return HELMRELEASE.read_text().split("          install-jq:")[1].split("        containers:")[0]


def mounting(container_name):
    volumes = {}
    for name, persistence in VALUES["persistence"].items():
        for controller in (persistence.get("advancedMounts") or {}).values():
            if container_name in controller:
                volumes[name] = controller[container_name]
    return volumes


class CatalogPinIsTheManifest(unittest.TestCase):
    def test_installer_installs_exactly_the_catalog_entry(self):
        entry = catalog_entry("jq")
        self.assertEqual(entry["method"], "static-binary-fetch")
        self.assertEqual(entry["version"], "1.7.1")
        self.assertEqual(INSTALLER["env"]["JQ_SOURCE"], entry["source"])
        self.assertEqual(INSTALLER["env"]["JQ_SHA256"], entry["sha256"])
        self.assertEqual(entry["target"], "$HOME/.local/bin/jq")
        self.assertEqual(INSTALLER["env"]["HOME"], "/home/opencode")
        self.assertIn(f'target="{entry["target"]}"', SCRIPT)

    def test_installer_stages_only_under_its_own_tmpdir(self):
        self.assertEqual(INSTALLER["env"]["TMPDIR"], "/tmp")
        self.assertIn('staged="$(mktemp "$TMPDIR/jq-1.7.1.XXXXXX")"', SCRIPT)
        mounts = mounting("install-jq")
        self.assertEqual(mounts["tmp"], [{"path": "/tmp", "subPath": "install-jq"}])

    def test_installer_fails_closed_and_leaves_no_scratch(self):
        self.assertIn("set -eu", SCRIPT)
        self.assertIn("sha256sum -c -", SCRIPT)
        self.assertIn('trap \'rm -f "$staged"\' EXIT', SCRIPT)
        self.assertIn("--connect-timeout", SCRIPT)
        self.assertIn("--max-time", SCRIPT)

    def test_installer_keeps_host_image_and_pod_safety(self):
        image = INSTALLER["image"]
        self.assertEqual(image["repository"],
                         "registry.timblakely.com/timblakely/coding/opencode-cogito")
        self.assertRegex(image["tag"], r"@sha256:[a-f0-9]{64}$")
        self.assertEqual(image["repository"], CONTROLLER["containers"]["main"]["image"]["repository"])
        security = INSTALLER["securityContext"]
        self.assertIs(security["allowPrivilegeEscalation"], False)
        self.assertIs(security["readOnlyRootFilesystem"], True)
        self.assertEqual(security["capabilities"], {"drop": ["ALL"]})

    def test_installer_touches_only_home_and_its_own_scratch(self):
        mounts = mounting("install-jq")
        self.assertEqual(set(mounts), {"home", "tmp"})
        self.assertEqual(mounts["home"], [{"path": "/home/opencode"}])
        self.assertEqual(VALUES["persistence"]["home"]["existingClaim"], "opencode-coding-home")
        self.assertEqual(VALUES["persistence"]["tmp"]["type"], "emptyDir")
        for volume in VALUES["persistence"].values():
            if volume.get("type") in {"secret", "configMap", "projected"}:
                self.assertNotIn("install-jq",
                                 (volume.get("advancedMounts") or {}).get("opencode-coding", {}))
        self.assertNotIn("secretKeyRef", json.dumps(INSTALLER["env"]))

    def test_installer_stays_out_of_the_handoff_image_anchor(self):
        target = json.loads(POLICY.read_text())["targets"]["opencode-coding"]
        self.assertNotIn("install-jq", target["image_init_containers"])
        self.assertNotIn("*image", install_jq_block())

    def test_installer_block_has_no_substitution_lookalikes(self):
        self.assertNotIn("${", install_jq_block())


class InstallerBehaviour(unittest.TestCase):
    def setUp(self):
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.work = Path(tempfile.mkdtemp(prefix="case-", dir=SCRATCH_ROOT))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.home = self.work / "home"
        self.scratch = self.work / "tmp"
        self.bin = self.work / "bin"
        self.log = self.work / "curl-calls"
        for directory in (self.home, self.scratch, self.bin):
            directory.mkdir()
        (self.bin / "curl").write_text(
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$*" >> "$CURL_LOG"\n'
            'if [ "$CURL_EXIT" != 0 ]; then\n'
            '  echo "stub curl: simulated transfer failure" >&2\n'
            '  exit "$CURL_EXIT"\n'
            'fi\n'
            'out=""\n'
            'prev=""\n'
            'for arg in "$@"; do\n'
            '  if [ "$prev" = "-o" ]; then out="$arg"; fi\n'
            '  prev="$arg"\n'
            'done\n'
            '[ -n "$out" ] && cat "$CURL_FIXTURE" > "$out"\n')
        os.chmod(self.bin / "curl", 0o755)

    def run_installer(self, payload, digest, *, exit_code=0, source=None):
        fixture = self.work / "fixture"
        fixture.write_bytes(payload)
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home),
               "TMPDIR": str(self.scratch), "JQ_SOURCE": source or INSTALLER["env"]["JQ_SOURCE"],
               "JQ_SHA256": digest, "CURL_LOG": str(self.log),
               "CURL_EXIT": str(exit_code), "CURL_FIXTURE": str(fixture)}
        return subprocess.run([SH, "-ec", SCRIPT], cwd=str(self.work), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    @property
    def target(self):
        return self.home / ".local/bin/jq"

    def curl_calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def leftovers(self):
        return sorted(path.name for path in self.scratch.iterdir())

    def place(self, payload, mode):
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_bytes(payload)
        os.chmod(self.target, mode)

    def test_verified_artifact_lands_on_the_catalog_target(self):
        payload = b"#!/bin/sh\necho fixture-jq\n"
        result = self.run_installer(payload, sha256(payload).hexdigest())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.target.read_bytes(), payload)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o755)
        self.assertEqual(len(self.curl_calls()), 1)
        self.assertEqual(self.leftovers(), [])

    def test_digest_mismatch_installs_nothing(self):
        result = self.run_installer(b"substituted-binary", ZERO_DIGEST)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.target.exists())
        self.assertEqual(len(self.curl_calls()), 1)
        self.assertEqual(self.leftovers(), [])

    def test_digest_mismatch_leaves_an_existing_target_untouched(self):
        current = b"#!/bin/sh\necho already-installed\n"
        self.place(current, 0o755)
        wanted = sha256(b"#!/bin/sh\necho wanted\n").hexdigest()
        result = self.run_installer(b"substituted-binary", wanted)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.target.read_bytes(), current)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o755)
        self.assertEqual(self.leftovers(), [])

    def test_transfer_failure_installs_nothing(self):
        result = self.run_installer(b"anything", sha256(b"anything").hexdigest(), exit_code=22)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.leftovers(), [])

    def test_matching_executable_target_is_never_refetched(self):
        payload = b"#!/bin/sh\necho fixture-jq\n"
        digest = sha256(payload).hexdigest()
        self.assertEqual(self.run_installer(payload, digest).returncode, 0)
        self.log.unlink()
        result = self.run_installer(payload, digest)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.curl_calls(), [])
        self.assertEqual(self.target.read_bytes(), payload)

    def test_non_executable_target_is_replaced(self):
        payload = b"#!/bin/sh\necho fixture-jq\n"
        self.place(payload, 0o644)
        result = self.run_installer(payload, sha256(payload).hexdigest())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(len(self.curl_calls()), 1)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o755)

    def test_diverged_target_digest_is_replaced(self):
        payload = b"#!/bin/sh\necho fixture-jq\n"
        self.place(b"#!/bin/sh\necho tampered\n", 0o755)
        result = self.run_installer(payload, sha256(payload).hexdigest())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.target.read_bytes(), payload)
        self.assertEqual(len(self.curl_calls()), 1)

    def test_unwritable_home_fails_closed(self):
        payload = b"#!/bin/sh\necho fixture-jq\n"
        self.home.chmod(0o500)
        self.addCleanup(self.home.chmod, 0o755)
        result = self.run_installer(payload, sha256(payload).hexdigest())
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.target.exists())

    def test_pinned_catalog_digest_matches_the_real_artifact(self):
        artifact = os.environ.get("OPENCODE_JQ_ARTIFACT")
        if not artifact or not Path(artifact).is_file():
            self.skipTest("OPENCODE_JQ_ARTIFACT is not set to a local jq-linux-amd64 copy")
        entry = catalog_entry("jq")
        result = self.run_installer(Path(artifact).read_bytes(), entry["sha256"],
                                    source=entry["source"])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.leftovers(), [])
        version = subprocess.run([str(self.target), "--version"], stdout=subprocess.PIPE,
                                 text=True)
        self.assertEqual(version.stdout.strip(), "jq-1.7.1")


if __name__ == "__main__":
    unittest.main()
