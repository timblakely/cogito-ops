"""Admin-only 1Password identity: wiring and isolation guards.

`Secret/llm/opencode-1password` is the token source `op-headless` reads in this
pod (projected at /var/run/secrets/opencode-1password/token). The operator
provisioned a DEDICATED administration service account for the OpenCode admin
host, and `onepassword-identity-externalsecret.yaml` is its only declarative
source. These static checks pin the exact vault reference, the Secret key the
mount projects, the Reloader opt-out that keeps rotation from killing live
agent turns, and the fact that the coding deployment holds no part of this
identity. Same style as test_talos_client.py: parse the checked-in files, no
cluster access, no credentials. Nothing here proves the live ExternalSecret is
Ready or that `op-headless whoami` authenticates — those are live checks.
"""
from pathlib import Path
import json
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
ADMIN_APP = ROOT / "kubernetes/apps/llm/opencode/app"
STORES = ROOT / "kubernetes/apps/cluster-infra/external-secrets/stores"
CODING = ROOT / "kubernetes/apps/coding"
ES = ADMIN_APP / "onepassword-identity-externalsecret.yaml"
HELPER = ROOT / "services/opencode/recovery/op-headless"
VAULT_REFERENCE = "op://kubernetes/opencode/COGITO-OPENCODE-ADMIN"
MOUNT_PATH = "/var/run/secrets/opencode-1password"
TOKEN_SHAPE = re.compile(r"\bops_[A-Za-z0-9_-]{10,}")


def documents(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


class IdentitySourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = documents(ES)
        cls.es = cls.docs[0]
        cls.spec = cls.es["spec"]
        cls.hr = documents(ADMIN_APP / "helmrelease.yaml")[0]
        cls.values = cls.hr["spec"]["values"]

    def test_file_holds_only_the_one_external_secret(self):
        self.assertEqual([d["kind"] for d in self.docs], ["ExternalSecret"])
        self.assertEqual(self.es["metadata"]["name"], "opencode-1password")
        self.assertEqual(self.es["apiVersion"], "external-secrets.io/v1")

    def test_source_is_exactly_the_dedicated_admin_reference(self):
        self.assertEqual(self.spec["secretStoreRef"],
                         {"kind": "ClusterSecretStore", "name": "onepassword"})
        self.assertNotIn("dataFrom", self.spec, "no generator or bulk read here")
        self.assertEqual(self.spec["data"], [{
            "secretKey": "token",
            "remoteRef": {"key": "opencode", "property": "COGITO-OPENCODE-ADMIN"},
        }])
        # The documented reference resolves through this store: `opencode` is an
        # item in the Kubernetes vault the ClusterSecretStore exposes as vault 1.
        store = documents(STORES / "onepassword.yaml")[0]
        self.assertEqual(store["spec"]["provider"]["onepassword"]["vaults"],
                         {"Kubernetes": 1})
        self.assertEqual(VAULT_REFERENCE,
                         "op://kubernetes/%s/%s" % (self.spec["data"][0]["remoteRef"]["key"],
                                                    self.spec["data"][0]["remoteRef"]["property"]))

    def test_refresh_is_periodic_not_generated_once(self):
        # A rotation must reach the pod: OnChange/CreatedOnce semantics would
        # strand a revoked token until the next pod restart.
        self.assertEqual(self.spec["refreshInterval"], "1h")
        self.assertNotIn("refreshPolicy", self.spec)

    def test_target_is_owned_and_retains_on_upstream_deletion(self):
        target = self.spec["target"]
        self.assertEqual(target["name"], "opencode-1password")
        self.assertEqual(target["creationPolicy"], "Owner")
        self.assertEqual(target["deletionPolicy"], "Retain")
        self.assertEqual(target["template"]["type"], "Opaque")

    def test_projected_file_name_matches_the_helper_default(self):
        # A Secret volume projects each key as a file name, so the key IS the
        # path basename op-headless reads when nothing overrides it.
        template = self.spec["target"]["template"]
        self.assertEqual(list(template["data"]), ["token"])
        self.assertEqual(template["data"]["token"], "{{ .token }}")
        default = re.search(r"OP_HEADLESS_TOKEN_FILE:-([^}]*)", HELPER.read_text()).group(1)
        self.assertEqual(default, f"{MOUNT_PATH}/token")
        self.assertEqual(default.rsplit("/", 1)[-1],
                         self.spec["data"][0]["secretKey"])

    def test_registered_in_the_app_kustomization(self):
        listed = yaml.safe_load((ADMIN_APP / "kustomization.yaml").read_text())["resources"]
        self.assertIn(f"./{ES.name}", listed)
        on_disk = {f"./{p.name}" for p in ADMIN_APP.glob("*.yaml")
                   if p.name != "kustomization.yaml"}
        self.assertEqual(set(listed), on_disk)


class RotationSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = documents(ES)[0]["spec"]
        values = documents(ADMIN_APP / "helmrelease.yaml")[0]["spec"]["values"]
        cls.controller = values["controllers"]["opencode"]
        cls.persistence = values["persistence"]

    def test_reloader_opt_out_is_on_the_mounted_secret(self):
        # The controller opts in wholesale, so without this annotation every
        # hourly refresh would rehash the pod template and end active sessions.
        self.assertEqual(self.controller["annotations"]["reloader.stakater.com/auto"], "true")
        annotations = self.spec["target"]["template"]["metadata"]["annotations"]
        self.assertEqual(annotations["reloader.stakater.com/ignore"], "true")

    def test_mount_is_the_pre_existing_optional_projection(self):
        # Unchanged by this task: the deployment already projected the Secret,
        # it just had nothing behind it. `optional` keeps the pod schedulable
        # while the ExternalSecret is still unprovisioned.
        volume = self.persistence["onepassword-identity"]
        self.assertEqual(volume["type"], "custom")
        secret = volume["volumeSpec"]["secret"]
        self.assertEqual(secret, {"secretName": "opencode-1password",
                                  "optional": True, "defaultMode": 0o440})
        mounts = volume["advancedMounts"]["opencode"]
        self.assertEqual({c: [m["path"] for m in ms] for c, ms in mounts.items()},
                         {"main": [MOUNT_PATH], "paseo": [MOUNT_PATH]})
        for mounts in mounts.values():
            for mount in mounts:
                self.assertTrue(mount["readOnly"])

    def test_token_never_enters_the_pod_spec_as_an_environment_variable(self):
        # File-read only: a secretKeyRef would pin the value at container start
        # and make rotation a restart, which is what the annotation avoids.
        self.assertNotIn("opencode-1password", json.dumps(self.controller))


class NoCommittedCredentialTests(unittest.TestCase):
    """The reference is a pointer, never a value: nothing under the checked-in
    manifests or shipped scripts may hold service-account token bytes. Files
    named test_* and smoke.sh are exempt — they use obvious fakes."""

    def scanned(self):
        for base in (ROOT / "kubernetes", ROOT / "services"):
            for path in base.rglob("*"):
                if (path.is_file() and "__pycache__" not in path.parts
                        and not path.name.startswith("test_") and path.name != "smoke.sh"):
                    yield path

    def test_no_token_bytes_anywhere_in_manifests_or_shipped_code(self):
        for path in self.scanned():
            self.assertIsNone(TOKEN_SHAPE.search(path.read_text(errors="ignore")),
                              f"{path.relative_to(ROOT)} looks like it holds a token")

    def test_the_new_manifest_carries_only_a_reference(self):
        text = ES.read_text()
        self.assertNotIn("stringData", text)
        self.assertIsNone(TOKEN_SHAPE.search(text))
        # The name may exist only as this source and the pre-existing mount.
        holders = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "kubernetes").rglob("*.yaml")
                         if "opencode-1password" in p.read_text(errors="ignore"))
        self.assertEqual(holders, [
            "kubernetes/apps/llm/opencode/app/helmrelease.yaml",
            f"kubernetes/apps/llm/opencode/app/{ES.name}",
        ])

    def test_only_the_helper_reads_the_projected_token(self):
        # Shipped runtime code, not docs or tests: the path stays behind
        # op-headless (checkpoint only reports on it). This checks shipped
        # recovery helpers, not containment against the trusted admin shell.
        readers = sorted(p.name for p in (ROOT / "services/opencode/recovery").iterdir()
                         if p.is_file() and p.suffix not in (".md", ".py")
                         and MOUNT_PATH in p.read_text())
        self.assertEqual(readers, ["op-headless", "recovery-checkpoint.sh"])


class CodingIsolationTests(unittest.TestCase):
    def test_coding_holds_no_part_of_the_admin_identity(self):
        for path in sorted(CODING.rglob("*")):
            if not path.is_file():
                continue
            text = path.read_text(errors="ignore")
            for banned in ("opencode-1password", "COGITO-OPENCODE-ADMIN",
                           "onepassword-identity", "op-headless", VAULT_REFERENCE):
                self.assertNotIn(banned, text, f"{path} references the admin vault identity")

    def test_coding_declares_no_vault_identity_of_its_own(self):
        for path in sorted(CODING.glob("**/*.yaml")):
            for doc in documents(path):
                if doc["kind"] != "ExternalSecret":
                    continue
                target = doc["spec"]["target"]["name"]
                # Every credential the coding track mints is coding-scoped by
                # name; none may reuse an admin Secret, least of all the vault
                # identity.
                self.assertIn("coding", target, f"{path}: {target} is not coding-scoped")
                self.assertNotEqual(target, "opencode-1password", path)
                for item in doc["spec"].get("data", []):
                    self.assertNotEqual(item["remoteRef"].get("property"),
                                        "COGITO-OPENCODE-ADMIN", path)

    def test_coding_pod_mounts_no_service_account_file(self):
        values = documents(CODING / "opencode-coding/app/helmrelease.yaml")[0]["spec"]["values"]
        for volume in values["persistence"].values():
            self.assertNotIn("opencode-1password", json.dumps(volume))
        self.assertNotIn(MOUNT_PATH, json.dumps(values))


if __name__ == "__main__":
    unittest.main()
