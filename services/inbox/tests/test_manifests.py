"""Static guards for the inbox namespace manifests and the coding boundary.

Same style as services/opencode/test_coding_isolation.py: parse the checked-in
files, no cluster access. These pin the shapes the security story depends on:
one RBAC rule for the whole inbox namespace, one ingress source, no wildcard
egress, an allowlist that admits exactly the coding sandbox, and the ESO/
PushSecret property pair that carries the astra-only key across namespaces.
"""

import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[3]
INBOX_APP = ROOT / "kubernetes/apps/inbox/inbox/app"
CODING_APP = ROOT / "kubernetes/apps/coding/opencode-coding/app"
VK = ROOT / "kubernetes/apps/llm/litellm/app/virtualkeys"


def docs(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def by_kind(path, kind):
    return [d for d in docs(path) if d.get("kind") == kind]


class FluxRegistration(unittest.TestCase):
    def test_namespace_and_flux_registration(self):
        self.assertEqual(
            by_kind(ROOT / "kubernetes/apps/inbox/ns.yaml", "Namespace")[0]
            ["metadata"]["name"], "inbox")
        ks = by_kind(ROOT / "kubernetes/flux/cluster/inbox.yaml", "Kustomization")[0]
        self.assertEqual(ks["spec"]["targetNamespace"], "inbox")
        self.assertEqual(ks["spec"]["path"], "./kubernetes/apps/inbox")
        self.assertIn("./inbox.yaml",
                      (ROOT / "kubernetes/flux/cluster/kustomization.yaml").read_text())

    def test_app_kustomization_lists_every_resource(self):
        k = yaml.safe_load((INBOX_APP / "kustomization.yaml").read_text())
        listed = set(k["resources"])
        on_disk = {f"./{p.name}" for p in INBOX_APP.glob("*.yaml")
                   if p.name != "kustomization.yaml"}
        self.assertEqual(listed, on_disk)


class Rbac(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = docs(INBOX_APP / "rbac.yaml")

    def test_cluster_role_has_exactly_the_tokenreview_rule(self):
        role = by_kind(INBOX_APP / "rbac.yaml", "ClusterRole")[0]
        self.assertEqual(role["rules"], [{
            "apiGroups": ["authentication.k8s.io"],
            "resources": ["tokenreviews"],
            "verbs": ["create"]}])

    def test_binding_targets_only_the_intake_service_account(self):
        binding = [d for d in self.docs if d["kind"] == "ClusterRoleBinding"][0]
        self.assertEqual(binding["subjects"], [{
            "kind": "ServiceAccount", "name": "inbox-intake", "namespace": "inbox"}])
        for sa in [d for d in self.docs if d["kind"] == "ServiceAccount"]:
            self.assertFalse(sa["automountServiceAccountToken"])

    def test_dispatcher_service_account_holds_no_grant(self):
        for d in self.docs:
            if d["kind"] in ("Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding"):
                self.assertNotIn("inbox-dispatcher", json.dumps(d))

    def test_no_other_namespace_holds_any_inbox_role(self):
        hits = [str(f) for f in (ROOT / "kubernetes/apps").rglob("*.yaml")
                if INBOX_APP not in f.parents and "inbox-tokenreview" in f.read_text()]
        self.assertEqual(hits, [])


class Deployment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        deploys = by_kind(INBOX_APP / "deployment.yaml", "Deployment")
        cls.by_name = {d["metadata"]["name"]: d for d in deploys}
        cls.intake = cls.by_name["inbox-intake"]
        cls.dispatcher = cls.by_name["inbox-dispatcher"]

    def pod(self, deploy):
        return deploy["spec"]["template"]["spec"]

    def container(self, deploy):
        return self.pod(deploy)["containers"][0]

    def env(self, deploy):
        return {e["name"]: e.get("value") for e in self.container(deploy)["env"]}

    def test_two_deployments_single_replica_recreate_zero_automount(self):
        self.assertEqual(sorted(self.by_name), ["inbox-dispatcher", "inbox-intake"])
        for deploy in self.by_name.values():
            self.assertEqual(deploy["spec"]["replicas"], 1)
            self.assertEqual(deploy["spec"]["strategy"]["type"], "Recreate")
            self.assertFalse(self.pod(deploy)["automountServiceAccountToken"])

    def test_unprivileged_readonly(self):
        for deploy in self.by_name.values():
            sc = self.pod(deploy)["securityContext"]
            self.assertTrue(sc["runAsNonRoot"])
            csc = self.container(deploy)["securityContext"]
            self.assertFalse(csc["allowPrivilegeEscalation"])
            self.assertTrue(csc["readOnlyRootFilesystem"])
            self.assertEqual(csc["capabilities"], {"drop": ["ALL"]})

    def test_intake_holds_no_privileged_credential_or_state(self):
        pod, env = self.pod(self.intake), self.env(self.intake)
        blob = json.dumps(pod)
        for forbidden in ("inbox-evaluator-key", "inbox-paseo-auth",
                          "inbox-state", "INBOX_EVALUATOR", "INBOX_PASEO",
                          "litellm", "opencode-paseo", "inbox-catalog",
                          "INBOX_CATALOG"):
            self.assertNotIn(forbidden, blob)
        self.assertEqual(env["INBOX_ROLE"], "intake")

    def test_dispatcher_never_serves_or_authenticates_sandbox_traffic(self):
        pod, env = self.pod(self.dispatcher), self.env(self.dispatcher)
        self.assertEqual(env["INBOX_ROLE"], "dispatcher")
        self.assertNotIn("ports", self.container(self.dispatcher))
        blob = json.dumps(pod)
        self.assertNotIn("INBOX_PRINCIPAL_ALLOWLIST", blob)
        self.assertNotIn("tokenreview", blob)
        self.assertEqual(self.pod(self.dispatcher)["serviceAccountName"],
                         "inbox-dispatcher")
        self.assertEqual(self.pod(self.intake)["serviceAccountName"], "inbox-intake")

    def test_databases_are_per_role_volumes(self):
        intake_claims = {v["persistentVolumeClaim"]["claimName"]
                         for v in self.pod(self.intake)["volumes"] if "persistentVolumeClaim" in v}
        dispatcher_claims = {v["persistentVolumeClaim"]["claimName"]
                             for v in self.pod(self.dispatcher)["volumes"]
                             if "persistentVolumeClaim" in v}
        self.assertEqual(intake_claims, {"inbox-intake-data"})
        self.assertEqual(dispatcher_claims, {"inbox-state"})

    def test_dispatcher_holds_the_privileged_mounts(self):
        secrets = {v["secret"]["secretName"] for v in self.pod(self.dispatcher)["volumes"]
                   if "secret" in v}
        self.assertEqual(secrets, {"inbox-evaluator-key", "inbox-paseo-auth"})

    def test_allowlist_admits_only_the_coding_sandbox(self):
        allowlist = json.loads(self.env(self.intake)["INBOX_PRINCIPAL_ALLOWLIST"])
        self.assertEqual(allowlist, {
            "system:serviceaccount:coding:default": "coding-sandbox"})

    def test_no_secret_values_in_env_only_file_paths(self):
        for deploy in self.by_name.values():
            for entry in self.container(deploy)["env"]:
                self.assertNotIn("secretKeyRef", json.dumps(entry))

    def test_intake_api_token_is_default_audience_and_short_lived(self):
        volume = next(v for v in self.pod(self.intake)["volumes"]
                      if v["name"] == "tokenreview-token")
        token = volume["projected"]["sources"][0]["serviceAccountToken"]
        self.assertNotIn("audience", token)
        self.assertLessEqual(token["expirationSeconds"], 3600)

    def test_internal_lane_token_is_scoped_audience_only(self):
        volume = next(v for v in self.pod(self.dispatcher)["volumes"]
                      if v["name"] == "internal-token")
        token = volume["projected"]["sources"][0]["serviceAccountToken"]
        self.assertEqual(token["audience"], "inbox-internal")
        self.assertLessEqual(token["expirationSeconds"], 3600)

    def test_intake_pins_listen_port_against_service_env_injection(self):
        env = self.env(self.intake)
        self.assertEqual(env["INBOX_LISTEN_PORT"], "8443")
        self.assertNotIn("INBOX_PORT", env)

    def test_intake_mounts_the_cluster_api_ca(self):
        pod = self.pod(self.intake)
        volume = next(v for v in pod["volumes"] if v["name"] == "kube-ca")
        self.assertEqual(volume["configMap"]["name"], "kube-root-ca.crt")
        mount = next(m for m in self.container(self.intake)["volumeMounts"]
                     if m["name"] == "kube-ca")
        self.assertTrue(mount["readOnly"])

    def test_both_lanes_pull_from_the_private_registry(self):
        for deploy in self.by_name.values():
            self.assertEqual(self.pod(deploy)["imagePullSecrets"],
                             [{"name": "inbox-registry-pull"}])

    def test_service_selects_only_the_intake(self):
        svc = by_kind(INBOX_APP / "service.yaml", "Service")[0]
        self.assertEqual(svc["spec"]["selector"],
                         {"app.kubernetes.io/name": "inbox-intake",
                          "app.kubernetes.io/instance": "inbox"})


class Network(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        policies = by_kind(INBOX_APP / "networkpolicy.yaml", "NetworkPolicy")
        cls.by_name = {p["metadata"]["name"]: p["spec"] for p in policies}
        cls.intake = cls.by_name["inbox-intake"]
        cls.dispatcher = cls.by_name["inbox-dispatcher"]

    def test_intake_ingress_only_coding_and_dispatcher_on_8443(self):
        peers = [peer for rule in self.intake["ingress"] for peer in rule["from"]]
        self.assertEqual(len(peers), 2)
        for rule in self.intake["ingress"]:
            self.assertEqual([(p["port"], p["protocol"]) for p in rule["ports"]],
                             [(8443, "TCP")])
        sources = {(peer["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"],
                    peer["podSelector"]["matchLabels"]["app.kubernetes.io/name"])
                   for rule in self.intake["ingress"] for peer in rule["from"]}
        self.assertEqual(sources, {("coding", "opencode-coding"),
                                   ("inbox", "inbox-dispatcher")})

    def test_intake_egress_is_dns_only_until_the_cnp_entity(self):
        ports = {p["port"] for rule in self.intake["egress"] for p in rule["ports"]}
        self.assertEqual(ports, {53})
        blob = json.dumps(self.intake["egress"])
        self.assertNotIn("litellm", blob)
        self.assertNotIn("6767", blob)
        self.assertNotIn("ipBlock", blob)
        self.assertNotIn("0.0.0.0/0", blob)

    def test_intake_kube_api_access_is_only_the_cnp_entity(self):
        cnp = by_kind(INBOX_APP / "ciliumnetworkpolicy.yaml",
                      "CiliumNetworkPolicy")[0]
        self.assertEqual(cnp["spec"]["endpointSelector"]["matchLabels"],
                         {"app.kubernetes.io/name": "inbox-intake",
                          "app.kubernetes.io/instance": "inbox"})
        self.assertEqual(cnp["spec"]["egress"], [{"toEntities": ["kube-apiserver"]}])

    def test_dispatcher_has_no_ingress_and_no_cluster_api_egress(self):
        self.assertEqual(self.dispatcher["ingress"], [])
        ports = {p["port"] for rule in self.dispatcher["egress"] for p in rule["ports"]}
        self.assertEqual(ports, {53, 8443, 4000, 6767})
        self.assertNotIn("6443", json.dumps(self.dispatcher["egress"]))
        self.assertNotIn("0.0.0.0/0", json.dumps(self.dispatcher["egress"]))
        self.assertNotIn("6765", json.dumps(self.dispatcher))

    def test_only_the_coding_netpol_gained_an_inbox_rule(self):
        coding_policies = docs(CODING_APP / "networkpolicy.yaml")
        inbox_rules = [rule for p in coding_policies for rule in p["spec"].get("egress", [])
                       if rule["to"][0].get("podSelector", {}).get("matchLabels")
                       == {"app.kubernetes.io/name": "inbox-intake"}]
        self.assertEqual(len(inbox_rules), 1)
        for other in (ROOT / "kubernetes/apps/llm").rglob("networkpolicy.yaml"):
            for p in docs(other):
                for rule in p["spec"].get("egress", []) + p["spec"].get("ingress", []):
                    self.assertNotIn("inbox", json.dumps(rule), str(other))


class KeyDelivery(unittest.TestCase):
    def test_pushsecret_and_externalsesecret_name_the_same_property(self):
        key = by_kind(VK / "inbox-evaluator.yaml", "LiteLLMVirtualKey")[0]
        pushed = by_kind(VK / "inbox-evaluator.yaml", "PushSecret")[0]
        external = by_kind(INBOX_APP / "externalsecret-evaluator-key.yaml",
                           "ExternalSecret")[0]
        self.assertEqual(key["spec"]["models"], ["gpt-6-astra"])
        property_name = pushed["spec"]["data"][0]["match"]["remoteRef"]["property"]
        self.assertEqual(external["spec"]["data"][0]["remoteRef"]["property"],
                         property_name)
        self.assertEqual(external["spec"]["data"][0]["remoteRef"]["key"], "litellm")

    def test_paseo_externalsecret_delivers_a_ready_bearer_header(self):
        external = by_kind(INBOX_APP / "externalsecret-paseo.yaml",
                           "ExternalSecret")[0]
        self.assertEqual(external["spec"]["target"]["template"]["data"]
                         ["authorization"], "Bearer {{ .password }}")
        self.assertEqual(external["spec"]["data"][0]["remoteRef"],
                         {"key": "paseo", "property": "server-password"})


if __name__ == "__main__":
    unittest.main()
