"""Contract tests for the unattended Talos admin-client signer (CronJob-first).

CA is delivered declaratively (ExternalSecret over the existing
ClusterSecretStore, documented talos/MACHINE_CA_* BASE64 fields) — the
runner must contain no Connect/1Password CLI or REST code. The output
target is exactly Secret opencode-talos-admin key config (named SSA
get/patch/create); node InternalIPs are read via a minimal nodes
get/list ClusterRole; the emitted talosconfig is the minimal JSON schema
(context + contexts.<ctx>) validated against real talosctl v1.14.4.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "kubernetes/apps/llm/opencode/app"
CRONJOB = APP / "talos-client-cronjob.yaml"
SCRIPT = APP / "talos-client-sign.sh"
README = APP / "README.md"

def documents(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]

class TalosClientContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = documents(CRONJOB)
        cls.by_kind = {}
        for d in cls.docs:
            cls.by_kind.setdefault(d["kind"], []).append(d)
        cls.job = cls.by_kind["CronJob"][0]
        cls.pod = cls.job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
        cls.container = cls.pod["containers"][0]
        cls.script = SCRIPT.read_text()

    def test_ca_is_declarative_eso_from_documented_remote_refs(self):
        es = self.by_kind["ExternalSecret"][0]
        self.assertEqual(es["metadata"]["name"], "opencode-talos-signing-ca")
        self.assertEqual(es["spec"]["secretStoreRef"],
                         {"kind": "ClusterSecretStore", "name": "onepassword"})
        self.assertEqual(es["spec"]["target"]["name"], "opencode-talos-signing-ca")
        data = {d["secretKey"]: d["remoteRef"] for d in es["spec"]["data"]}
        self.assertEqual(data, {
            "ca.crt.b64": {"key": "talos", "property": "MACHINE_CA_CRT"},
            "ca.key.b64": {"key": "talos", "property": "MACHINE_CA_KEY"},
        })

    def test_no_connect_or_cli_vault_access_anywhere(self):
        for text in (self.script, CRONJOB.read_text()):
            lowered = text.lower()
            for banned in ("connect", "op-headless", "notary", "v1/vaults",
                           "bearer", "op://"):
                self.assertNotIn(banned, lowered, banned)

    def test_ca_mounted_only_in_signer_and_optional(self):
        vols = {v["name"]: v for v in self.pod["volumes"]}
        sv = next(v for v in vols.values() if "secret" in v)
        self.assertEqual(sv["secret"]["secretName"], "opencode-talos-signing-ca")
        self.assertTrue(sv["secret"]["optional"])
        self.assertEqual({i["key"] for i in sv["secret"]["items"]},
                         {"ca.crt.b64", "ca.key.b64"})
        self.assertTrue(next(m for m in self.container["volumeMounts"]
                             if m["name"] == sv["name"])["readOnly"])
        self.assertEqual(len(self.pod["containers"]), 1)

    def test_rbac_named_secret_writer_plus_nodes_reader(self):
        role = self.by_kind["Role"][0]
        self.assertEqual(role["rules"], [{
            "apiGroups": [""], "resources": ["secrets"],
            "resourceNames": ["opencode-talos-admin"],
            "verbs": ["get", "patch", "create"]}])
        self.assertEqual(self.by_kind["RoleBinding"][0]["subjects"][0]["name"],
                         "opencode-talos-signer")
        croles = self.by_kind["ClusterRole"]
        nodes = next(c for c in croles if c["rules"][0]["resources"] == ["nodes"])
        self.assertEqual(sorted(nodes["rules"][0]["verbs"]), ["get", "list"])
        crb = self.by_kind["ClusterRoleBinding"][0]
        self.assertEqual(crb["roleRef"]["name"], nodes["metadata"]["name"])
        self.assertEqual(crb["subjects"][0]["name"], "opencode-talos-signer")
        self.assertNotIn("subjects", nodes)

    def test_bare_ips_no_api_port(self):
        self.assertNotIn("TALOS_API_PORT", CRONJOB.read_text())
        self.assertNotIn("6443", self.script)
        self.assertNotIn("6443", CRONJOB.read_text())
        self.assertIn('type=="InternalIP"', self.script)
        self.assertIn("talosctl config info", self.script)

    def test_minimal_json_talosconfig_no_custom_serializer(self):
        self.assertIn("json.dumps", self.script)
        self.assertIn("import base64, json", self.script)
        self.assertNotIn("dump(", self.script)  # no hand-rolled YAML emitter
        self.assertNotIn("users", self.script)
        self.assertNotIn("apiVersion: v1\\ncontext", self.script)
        for key in ('"context"', '"contexts"', '"endpoints"', '"nodes"',
                    '"ca"', '"crt"', '"key"'):
            self.assertIn(key, self.script)

    def test_generated_secret_ignores_reloader(self):
        python = self.script.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            for name in ("ca.crt", "ca.key", "admin.crt", "admin.key"):
                (work / name).write_bytes(name.encode())
            result = subprocess.run(
                [sys.executable, "-", "cogito", "127.0.0.1",
                 "opencode-talos-admin", "llm"],
                input=python, text=True, cwd=work, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            secret = yaml.safe_load((work / "secret.yaml").read_text())
        self.assertEqual(secret["metadata"]["annotations"], {
            "reloader.stakater.com/ignore": "true",
        })

    def test_cert_role_asserted_via_openssl_subject_not_key_bytes(self):
        self.assertIn("openssl x509 -noout -subject", self.script)
        self.assertIn("os:admin", self.script)
        self.assertNotRegex(self.script, r"cat[^\n]*(admin\.key|ca\.key)")

    def test_reuses_mod_just_talosctl_command_shapes(self):
        mod = (ROOT / "talos" / "mod.just").read_text()
        for head in ("talosctl gen key --name admin",
                     "talosctl gen csr --key admin.key --ip 127.0.0.1",
                     "talosctl gen crt --ca ca --csr admin.csr --name admin"):
            self.assertIn(head, mod)
            self.assertIn(head, self.script, head)
        self.assertRegex(self.script, r"gen crt.*--hours")

    def test_cronjob_first_hardened_and_verified_image(self):
        self.assertNotIn("Job", self.by_kind)
        job = self.job["spec"]["jobTemplate"]["spec"]
        self.assertLessEqual(job["activeDeadlineSeconds"], 600)
        self.assertEqual(job["backoffLimit"], 1)
        self.assertTrue(self.pod["securityContext"]["runAsNonRoot"])
        self.assertEqual(self.pod["securityContext"]["runAsUser"], 1000)
        self.assertEqual(self.pod["serviceAccountName"], "opencode-talos-signer")
        self.assertNotEqual(self.pod["serviceAccountName"], "opencode-reader")
        sc = self.container["securityContext"]
        self.assertFalse(sc["allowPrivilegeEscalation"])
        self.assertTrue(sc["readOnlyRootFilesystem"])
        self.assertIn("homeops-bf2073f4772092a3@sha256:0903c069",
                      self.container["image"])

    def test_script_hygiene_and_kustomization_registration(self):
        self.assertNotIn("set -x", self.script)
        self.assertIn("umask 077", self.script)
        self.assertIn('rm -rf "$WORK"', self.script)
        self.assertIn("--server-side", self.script)
        self.assertIn("--force-conflicts", self.script)
        kustom = yaml.safe_load((APP / "kustomization.yaml").read_text())
        self.assertIn("./talos-client-cronjob.yaml", kustom["resources"])
        gens = {g["name"]: g for g in kustom["configMapGenerator"]}
        self.assertIn("talos-client-sign.sh", gens["opencode-talos-sign-script"]["files"])

    def test_runbook_documents_one_off_bootstrap_trigger(self):
        readme = README.read_text()
        self.assertIn(
            "kubectl -n llm create job talos-client-init --from=cronjob/talos-client",
            readme,
        )
        cited = re.search(r"--from=cronjob/([a-z0-9]([-a-z0-9]*[a-z0-9])?)", readme)
        self.assertIsNotNone(cited, "no runbook command cites a CronJob")
        self.assertEqual(cited.group(1), self.job["metadata"]["name"])

if __name__ == "__main__":
    unittest.main()
