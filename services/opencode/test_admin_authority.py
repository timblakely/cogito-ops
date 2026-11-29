"""Admin-track authority regression tests for the coding/admin split.

The operator approved running this OpenCode+Paseo deployment as the trusted
admin side: explicit cluster-admin for the CLI ServiceAccount and the Flux
MCP ServiceAccount, unattended shell/MCP in opencode.json, and no tunnel
restriction keeping the admin out of ToolHive pods. These tests pin that
contract statically; verify live `kubectl auth can-i` checks separately.
"""
import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "kubernetes/apps/llm/opencode/app"
MCP = ROOT / "kubernetes/apps/llm/toolhive/flux-ops"


def documents(path):
    return list(yaml.safe_load_all(path.read_text()))


def cluster_admin_bindings():
    """Every ClusterRoleBinding across the owned manifests that points at
    the built-in cluster-admin role, keyed by subject ServiceAccount."""
    bindings = {}
    for path in (APP / "cluster-access.yaml", MCP / "rbac.yaml"):
        for doc in documents(path):
            if (doc["kind"] == "ClusterRoleBinding"
                    and doc["roleRef"]["name"] == "cluster-admin"):
                for subject in doc["subjects"]:
                    key = (subject["kind"], subject.get("namespace"), subject["name"])
                    bindings.setdefault(key, []).append(doc["metadata"]["name"])
    return bindings


class AdminAuthorityTests(unittest.TestCase):
    def test_both_admin_identities_are_bound_to_cluster_admin(self):
        bindings = cluster_admin_bindings()
        for sa in ("opencode-reader", "opencode-flux-operator"):
            key = ("ServiceAccount", "llm", sa)
            self.assertIn(key, bindings, f"{sa} lacks a cluster-admin binding")
            self.assertEqual(len(bindings[key]), 1, f"{sa} bound more than once")

    def test_service_account_names_are_kept_to_avoid_pod_restart(self):
        # Renaming would churn the HelmRelease and restart the admin pod, so
        # compatibility names are load-bearing.
        sa_names = {d["metadata"]["name"] for d in documents(APP / "cluster-access.yaml")
                    if d["kind"] == "ServiceAccount"}
        self.assertIn("opencode-reader", sa_names)
        hr = documents(APP / "helmrelease.yaml")[0]
        self.assertEqual(hr["spec"]["values"]["controllers"]["opencode"]
                         ["serviceAccount"]["name"], "opencode-reader")
        server = documents(MCP / "mcpserver.yaml")[0]["spec"]
        self.assertEqual(server["serviceAccount"], "opencode-flux-operator")
        self.assertEqual(server["podTemplateSpec"]["spec"]["serviceAccountName"],
                         "opencode-flux-operator")

    def test_admin_identity_stays_non_root(self):
        # cluster-admin is the trust boundary; the container must not run as
        # root or escalate.
        values = documents(APP / "helmrelease.yaml")[0]["spec"]["values"]
        controller = values["controllers"]["opencode"]
        pod = controller["pod"]["securityContext"]
        self.assertTrue(pod.get("runAsNonRoot"), "pod must stay runAsNonRoot")
        self.assertEqual(pod.get("runAsUser"), 1000)
        for container in controller["containers"].values():
            self.assertFalse(container["securityContext"]["allowPrivilegeEscalation"])

    def test_config_allows_unattended_shell_and_mcp(self):
        # V2 MCP permission actions are `<server>_<tool>` with resource `*`;
        # a bare `mcp` action matches nothing and must not be relied on.
        config = json.loads(documents(APP / "opencode-config.yaml")[0]["data"]["opencode.json"])
        rules = config["permissions"]
        shell = {r["resource"]: r["effect"] for r in rules if r["action"] == "shell"}
        self.assertEqual(shell["*"], "allow", "routine shell must not park on ask")
        self.assertNotIn("ask", shell.values())
        self.assertFalse([r for r in rules if r["action"] == "mcp"],
                         "'mcp' is not a V2 permission action; use <server>_* rules")
        actions = {r["action"]: r["effect"] for r in rules
                   if r["action"] in ("flux_*", "camofox_*", "agents_*")}
        self.assertEqual(actions, {"flux_*": "allow", "camofox_*": "allow",
                                   "agents_*": "allow"},
                         "every configured MCP server must be allowed unattended")
        for rule in rules:
            if rule["action"].endswith("_*"):
                self.assertEqual(rule["resource"], "*")

    def test_config_keeps_policy_denials(self):
        # Denied by repository policy (jj-only) and as accidental-disclosure
        # hygiene for the read tool only. These are not containment: the fully
        # trusted admin has unrestricted shell and cluster-admin and could
        # reach the same bytes by other means.
        config = json.loads(documents(APP / "opencode-config.yaml")[0]["data"]["opencode.json"])
        rules = config["permissions"]
        self.assertEqual(next(r for r in rules if r["resource"] == "git push *")["effect"],
                         "deny")
        for resource in ("*.env", "*.pem"):
            rule = next(r for r in rules if r["resource"] == resource)
            self.assertEqual(rule["effect"], "deny")

    def test_model_catalogue_is_untouched_by_the_permission_change(self):
        # The permission edit must not disturb the provider/model catalogue.
        config = json.loads(documents(APP / "opencode-config.yaml")[0]["data"]["opencode.json"])
        self.assertEqual(config["model"], "cogito/flashnext-deleuze")
        self.assertEqual(set(config["providers"]["cogito"]["models"]),
                         {"flashnext-deleuze", "glimmer-deleuze", "heretic-deleuze",
                          "inkling-deleuze", "gemma-4-12b"})
        self.assertEqual(set(config["providers"]["cogito-sub"]["models"]),
                         {"gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-astra", "gpt-6-luna",
                          "gpt-6-sol", "gpt-5.6-luna", "gpt-5.6-sol", "gpt-5.6-terra"})

    def test_toolhive_tunnel_denial_for_the_admin_identity_is_gone(self):
        # Fully trusted admin: no ValidatingAdmissionPolicy may keep
        # opencode-reader out of pod CONNECT (exec/attach/portforward).
        self.assertFalse((MCP / "tunnel-policy.yaml").exists())
        resources = yaml.safe_load((MCP / "kustomization.yaml").read_text())["resources"]
        self.assertNotIn("tunnel-policy.yaml", resources)
        for path in MCP.glob("*.yaml"):
            for doc in documents(path):
                if doc["kind"] == "ValidatingAdmissionPolicy":
                    text = json.dumps(doc)
                    self.assertNotIn("opencode-reader", text,
                                     f"{path.name} still restricts the admin identity")

    def test_toolhive_backend_network_guard_is_kept(self):
        # The admin grant removes admin-targeted restrictions only; the
        # backend ingress guard for every other pod must remain.
        policies = documents(MCP / "networkpolicy.yaml")
        names = {d["metadata"]["name"] for d in policies}
        self.assertIn("flux-ops-backend", names)
        backend = next(d for d in policies if d["metadata"]["name"] == "flux-ops-backend")
        self.assertEqual(backend["spec"]["ingress"][0]["from"],
                         [{"podSelector": {"matchLabels":
                                           {"app": "mcpserver",
                                            "toolhive-name": "flux-ops"}}}])

    def test_flux_mcp_stays_write_capable_and_caller_restricted(self):
        server = documents(MCP / "mcpserver.yaml")[0]["spec"]
        self.assertIn("--read-only=false", server["args"])
        self.assertIn("--mask-secrets=true", server["args"])
        self.assertEqual(server["authzConfig"]["inline"]["policies"], [
            'permit(principal == Client::"system:serviceaccount:llm:opencode-reader", action, resource);'
        ])


if __name__ == "__main__":
    unittest.main()
