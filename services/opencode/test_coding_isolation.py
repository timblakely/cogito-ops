"""Coding-track isolation guards (kubernetes/apps/coding/opencode-coding).

The coding agent must be ABLE to clone/build/test unattended (public-web
egress, read-only GitHub credentials) while holding NO cluster-administration
capability. These static assertions pin both halves so a later edit cannot:

  * let the two catalogues drift apart (config <-> key scopes <-> admin),
  * re-introduce an admin capability (SA token, RBAC, kubeconfig, Camofox
    browser identity, the ToolHive fleet gateway, the GitHub App private key
    on the pod, or a write-scoped token) - the ONE sanctioned identity is the
    audience-bound `toolbridge` projected token for the tool-request inbox,
    which carries no RBAC grant anywhere in the coding track,
  * share a Secret/claim/vault-item name with the admin agent,
  * weaken the NetworkPolicy internet boundary — checked against the REAL
    substituted exclusion set (cluster-settings.yaml variables, Service CIDR
    from the Talos config) covering every concrete address the cluster
    publishes, not by pattern-matching the YAML's shape, or
  * skip registering the new namespace / keys / resources.

Live-cluster facts this file encodes (verified read-only 2026-11-29): every
node exposes ONLY a 192.168.42.x InternalIP and no ExternalIP; the
envoy-internal proxies, litellm pods, and CoreDNS pods carry exactly the label
pairs the policies select. Same style as test_glm_retirement.py: parse the
checked-in files; no cluster access at test time.
"""

import ipaddress
import json
import re
import unittest
from pathlib import Path

import yaml

from paseo_effective import (effective_paseo, profile_map, role_overlay,
                             shared_source, shared_source_text)

ROOT = Path(__file__).resolve().parents[2]
CODING = ROOT / "kubernetes/apps/coding"
CODING_APP = CODING / "opencode-coding/app"
ADMIN_APP = ROOT / "kubernetes/apps/llm/opencode/app"
VK = ROOT / "kubernetes/apps/llm/litellm/app/virtualkeys"
CLUSTER_SETTINGS = ROOT / "kubernetes/flux/meta/cluster-settings.yaml"
TALOS_BASE = ROOT / "talos/machineconfig/base.yaml.j2"

BUNDLED_PASEO_PROVIDERS = ["hermes", "claude", "codex", "copilot",
                           "pi", "omp", "muse"]
IPV4_TOKEN = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?\b")

def docs(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]

def by_kind(path, kind):
    return [d for d in docs(path) if d.get("kind") == kind]

def embedded(path, key):
    return json.loads(yaml.safe_load(path.read_text())["data"][key])

def coder_paseo():
    return effective_paseo(CODING_APP / "paseo-role-config.yaml")

def settings_values():
    """data map of the ClusterExternalSecret template in cluster-settings.yaml
    (the same literals Flux substitutes into every namespace, secret values
    from the 1Password item excepted)."""
    spec = yaml.safe_load(CLUSTER_SETTINGS.read_text())
    return spec["spec"]["externalSecretSpec"]["target"]["template"]["data"]

def talos_subnets():
    text = TALOS_BASE.read_text()
    pod = re.search(r"podSubnets:\s*\n\s*- (\S+)", text).group(1)
    svc = re.search(r"serviceSubnets:\s*\n\s*- (\S+)", text).group(1)
    return pod, svc

def key_specs(path):
    """{metadata.name: (LiteLLMVirtualKey spec, PushSecret property)} for one
    virtualkeys file. Files without a PushSecret report property None."""
    key = by_kind(path, "LiteLLMVirtualKey")[0]
    push_docs = by_kind(path, "PushSecret")
    prop = (push_docs[0]["spec"]["data"][0]["match"]["remoteRef"]["property"]
            if push_docs else None)
    return {key["metadata"]["name"]: (key["spec"], prop)}

def all_key_specs():
    merged = {}
    for f in sorted(VK.glob("*.yaml")):
        if f.name == "kustomization.yaml":
            continue
        for name, spec in key_specs(f).items():
            assert name not in merged, f"duplicate LiteLLMVirtualKey {name}"
            merged[name] = spec
    return merged

class Registration(unittest.TestCase):
    def test_namespace_and_flux_registration(self):
        self.assertEqual(by_kind(CODING / "ns.yaml", "Namespace")[0]["metadata"]["name"],
                         "coding")
        ks = by_kind(ROOT / "kubernetes/flux/cluster/coding.yaml", "Kustomization")[0]
        self.assertEqual(ks["metadata"]["name"], "coding")
        self.assertEqual(ks["spec"]["targetNamespace"], "coding")
        self.assertEqual(ks["spec"]["path"], "./kubernetes/apps/coding")
        listed = (ROOT / "kubernetes/flux/cluster/kustomization.yaml").read_text()
        self.assertIn("./coding.yaml", listed)

    def test_app_kustomization_lists_every_resource(self):
        k = yaml.safe_load((CODING_APP / "kustomization.yaml").read_text())
        listed = set(k["resources"])
        on_disk = {f"./{p.name}" for p in CODING_APP.glob("*.yaml")
                   if p.name != "kustomization.yaml"}
        self.assertEqual(listed, on_disk)

    def test_shared_profile_source_is_generated_in_both_namespaces(self):
        for kustomization in (CODING_APP / "kustomization.yaml",
                              ADMIN_APP / "kustomization.yaml"):
            with self.subTest(app=str(kustomization.parent)):
                generators = yaml.safe_load(kustomization.read_text())["configMapGenerator"]
                entry = next(g for g in generators if g["name"] == "opencode-profiles")
                self.assertTrue(any(f.startswith("profiles.json=") and
                                    f.endswith("services/opencode/profiles/profiles.json")
                                    for f in entry["files"]), entry["files"])
                self.assertTrue(entry["options"]["disableNameSuffixHash"])

    def test_wrapper_vars_and_cross_namespace_dependency(self):
        k = yaml.safe_load((CODING / "opencode-coding/kustomization.yaml").read_text())
        literals = k["configMapGenerator"][0]["literals"]
        self.assertIn("APP=opencode-coding", literals)
        self.assertIn("SUBDOMAIN=opencode-coding", literals)
        self.assertIn("../../../components/ks/app/subdomain", k["components"])
        self.assertIn("../../../components/kustomize/kopiur/deps", k["components"])
        depends = k["patches"][0]["patch"]
        self.assertIn("name: litellm", depends)
        self.assertIn("namespace: llm", depends)

class Credentials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = all_key_specs()

    def test_coding_keys_exist_and_are_registered(self):
        listed = (VK / "kustomization.yaml").read_text()
        for f in ("opencode-coding.yaml", "opencode-coding-subscription.yaml"):
            self.assertIn(f"./{f}", listed)
        for name in ("opencode-coding", "opencode-coding-subscription"):
            self.assertIn(name, self.keys)

    def test_scopes_mirror_admin_keys_exactly(self):
        for pair in (("opencode-coding", "opencode"),
                     ("opencode-coding-subscription", "opencode-subscription")):
            with self.subTest(coding=pair[0], admin=pair[1]):
                self.assertEqual(sorted(self.keys[pair[0]][0]["models"]),
                                 sorted(self.keys[pair[1]][0]["models"]))

    def test_credentials_are_disjoint_from_admin(self):
        admin = {self.keys[k][0]["keyAlias"] for k in ("opencode", "opencode-subscription")}
        admin_secrets = {self.keys[k][0]["secretName"]
                         for k in ("opencode", "opencode-subscription")}
        admin_props = {self.keys[k][1] for k in ("opencode", "opencode-subscription")}
        coding = ("opencode-coding", "opencode-coding-subscription")
        self.assertFalse(admin & {self.keys[k][0]["keyAlias"] for k in coding})
        self.assertFalse(admin_secrets & {self.keys[k][0]["secretName"] for k in coding})
        self.assertFalse(admin_props & {self.keys[k][1] for k in coding})

    def test_all_key_alias_secret_and_property_names_unique(self):
        for field in (lambda spec, prop: spec["keyAlias"],
                      lambda spec, prop: spec["secretName"],
                      lambda spec, prop: prop):
            values = [field(spec, prop) for spec, prop in self.keys.values()]
            values = [v for v in values if v is not None]  # keys without a PushSecret
            self.assertEqual(len(values), len(set(values)))

    def test_transport_scopes_disjoint_within_coding(self):
        a = set(self.keys["opencode-coding"][0]["models"])
        b = set(self.keys["opencode-coding-subscription"][0]["models"])
        self.assertFalse(a & b)

    def test_vault_hop_secrets_match_pushed_properties(self):
        """The coding app reads exactly what the litellm PushSecrets write —
        a renamed property strands the coding pod on a missing vault field."""
        es = {d["metadata"]["name"]: d
              for d in by_kind(CODING_APP / "litellm-keys-externalsecret.yaml",
                               "ExternalSecret")}
        self.assertEqual(set(es), {"litellm-key-opencode-coding",
                                   "litellm-key-opencode-coding-subscription"})
        for name in es:
            spec = es[name]["spec"]
            prop = spec["data"][0]["remoteRef"]["property"]
            vk = next(v for v in self.keys.values() if v[0]["secretName"] == name)
            self.assertEqual(prop, vk[1])
            self.assertEqual(spec["target"]["name"], name)
            self.assertEqual(spec["data"][0]["remoteRef"]["key"], "litellm")

class ModelCatalogue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = embedded(ADMIN_APP / "opencode-config.yaml", "opencode.json")
        cls.coding = embedded(CODING_APP / "opencode-config.yaml", "opencode.json")
        cls.paseo = coder_paseo()
        cls.profiles = profile_map(cls.paseo)

    def test_provider_blocks_match_admin_except_credentials(self):
        self.assertEqual(list(self.coding["providers"]), list(self.admin["providers"]))
        for name, block in self.coding["providers"].items():
            with self.subTest(provider=name):
                admin_block = self.admin["providers"][name]
                self.assertEqual(block["package"], admin_block["package"])
                self.assertEqual(block["settings"], admin_block["settings"])
                self.assertEqual(block["env"], admin_block["env"])
                self.assertEqual(list(block["models"]), list(admin_block["models"]))
                for alias, model in block["models"].items():
                    self.assertEqual(model, admin_block["models"][alias],
                                     f"{name}/{alias} drifted from the admin file")
        self.assertEqual(self.coding["model"], self.admin["model"])

    def test_key_scopes_cover_exactly_the_picker(self):
        """Wire names (modelID, not the picker key) must match the key scope
        byte-for-byte — same rule the admin trio documents."""
        keys = all_key_specs()
        for pair in (("cogito", "opencode-coding"),
                     ("cogito-sub", "opencode-coding-subscription")):
            with self.subTest(provider=pair[0]):
                self.assertEqual(
                    sorted(m["modelID"]
                           for m in self.coding["providers"][pair[0]]["models"].values()),
                    sorted(keys[pair[1]][0]["models"]))

    def test_no_mcp_servers_and_local_plugin_only(self):
        self.assertEqual(self.coding["mcp"], {"servers": {}})
        self.assertEqual(self.coding["plugin"],
                         ["/home/opencode/.config/opencode/plugins/paseo-opencode-bridge"])
        for blob in (json.dumps(self.coding), json.dumps(self.paseo),
                     shared_source_text(),
                     json.dumps(role_overlay(CODING_APP / "paseo-role-config.yaml"))):
            for forbidden in ("camofox", "vmcp", "toolhive", "kubeconfig",
                              "flux-mcp", "github"):
                self.assertNotIn(forbidden, blob.lower())

    def test_permissions_match_the_structural_boundary(self):
        perms = {(p["action"], p["resource"]): p["effect"]
                 for p in self.coding["permissions"]}
        self.assertEqual(perms[("shell", "*")], "allow")
        self.assertNotIn(("shell", "kubectl *"), perms)
        self.assertNotIn("kubectl", json.dumps(self.coding["permissions"]))
        self.assertEqual(perms[("shell", "git push *")], "deny")
        self.assertEqual(perms[("read", "*.env")], "deny")
        self.assertEqual(perms[("read", "*.pem")], "deny")

    def test_paseo_offers_exactly_the_coding_catalogue(self):
        """The shared source drives both provider entries; only notes are role-owned."""
        providers = self.paseo["agents"]["providers"]
        self.assertEqual(sorted(n for n, p in providers.items() if p.get("enabled")),
                         ["antigravity", "opencode", "opencode-worker"])
        for disabled in BUNDLED_PASEO_PROVIDERS:
            self.assertEqual(providers[disabled], {"enabled": False})
        self.assertEqual([m["id"] for m in providers["antigravity"]["models"]],
                         ["gemini-4-neon"])
        self.assertEqual(self.profiles["lead-neon"]["provider"], "antigravity")
        self.assertEqual(self.profiles["lead-neon"]["model"], "gemini-4-neon")
        self.assertEqual(self.profiles["lead-neon"]["modeId"], "full-access")
        self.assertEqual(self.profiles["lead-neon"]["thinkingOptionId"], "high")
        self.assertEqual(self.profiles["lead-neon"]["systemPrompt"],
                         self.profiles["lead"]["systemPrompt"])
        worker = providers["opencode-worker"]
        self.assertEqual(worker["extends"], "opencode")
        self.assertFalse(worker["paseoTools"]["enabled"])
        self.assertEqual([(model["id"], [option["id"] for option in model["thinkingOptions"]])
                          for model in worker["models"]],
                         [(model["id"], [option["id"] for option in model["thinkingOptions"]])
                          for model in providers["opencode"]["models"]])

        expected = {}
        for provider, block in self.coding["providers"].items():
            for alias, model in block["models"].items():
                reasoning = model["capabilities"].get("reasoning", {})
                if "variants" in model:
                    efforts = [v["id"] for v in model["variants"]]
                else:
                    efforts = reasoning.get("effort", [])
                expected[f"{provider}/{alias}"] = efforts
        for provider_id in ("opencode", "opencode-worker"):
            offered = providers[provider_id]["models"]
            with self.subTest(provider=provider_id):
                self.assertEqual(sorted(m["id"] for m in offered), sorted(expected))
                for model in offered:
                    self.assertEqual([t["id"] for t in model["thinkingOptions"]],
                                     expected[model["id"]])
                default = [m["id"] for m in offered if m.get("isDefault")]
                profile = self.profiles["lead" if provider_id == "opencode" else "worker"]
                self.assertEqual(default, [profile["model"]])
                self.assertEqual(profile["provider"], provider_id)
                self.assertEqual(profile["modeId"], "build")
                self.assertTrue(profile["options"]["auto_accept"])
        self.assertNotIn("systemPrompt", self.profiles["worker"])
        self.assertEqual(self.profiles["lead"]["thinkingOptionId"], "high")
        self.assertEqual(self.profiles["worker"]["thinkingOptionId"], "high")

    def test_worker_notes_stay_on_native_tools(self):
        for blob in (self.profiles["worker"]["notes"],
                     self.profiles["worker-qwen4"]["notes"], self.profiles["lead"]["notes"],
                     self.profiles["lead-neon"]["notes"]):
            for forbidden in ("find_tool", "call_tool", "vmcp", "4483",
                              "cluster.local"):
                self.assertNotIn(forbidden, blob)
        self.assertIn("native OpenCode tools", self.profiles["worker"]["notes"])
        self.assertIn("native OpenCode tools", self.profiles["worker-qwen4"]["notes"])

    def test_relay_off_and_local_server_only(self):
        self.assertFalse(self.paseo["daemon"]["relay"]["enabled"])
        self.assertEqual(
            self.paseo["agents"]["providers"]["opencode"]["env"],
            {"PASEO_OPENCODE_SERVER_URL": "http://127.0.0.1:4096"})

class PodCapability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hr = yaml.safe_load((CODING_APP / "helmrelease.yaml").read_text())
        cls.admin_hr = yaml.safe_load((ADMIN_APP / "helmrelease.yaml").read_text())
        cls.values = cls.hr["spec"]["values"]
        cls.controller = cls.values["controllers"]["opencode-coding"]

    def test_shared_image_family_is_digest_pinned_per_environment(self):
        admin_image = self.admin_hr["spec"]["values"]["controllers"]["opencode"] \
            ["initContainers"]["configure-paseo"]["image"]
        coding_image = self.controller["initContainers"]["configure-paseo"]["image"]
        original_repository = "registry.timblakely.com/timblakely/opencode-cogito"
        self.assertEqual(admin_image["repository"], original_repository)
        self.assertIn(coding_image["repository"], {
            original_repository,
            "registry.timblakely.com/timblakely/coding/opencode-cogito"})
        for image in (admin_image, coding_image):
            self.assertRegex(image["tag"], r"@sha256:[a-f0-9]{64}$")
        for container in (self.controller["initContainers"]["configure-paseo"],
                          self.controller["containers"]["main"],
                          self.controller["containers"]["paseo"]):
            self.assertEqual(container["image"], coding_image)

    def test_main_has_cpu_floor_and_bounded_memory_ceiling(self):
        main = self.controller["containers"]["main"]
        resources = main["resources"]
        self.assertEqual(resources["requests"]["cpu"], "8")
        self.assertEqual(resources["requests"]["memory"], "16Gi")
        self.assertEqual(resources["limits"]["memory"], "64Gi")
        self.assertNotIn("cpu", resources["limits"])
        sidecar = self.controller["containers"]["paseo"]["resources"]
        self.assertEqual(sidecar["requests"], {"cpu": "100m", "memory": "256Mi"})
        self.assertEqual(sidecar["limits"], {"memory": "2Gi"})

    def test_service_account_stays_off_except_one_inbox_identity_token(self):
        self.assertNotIn("serviceAccount", self.controller)
        self.assertIs(self.controller["pod"]["automountServiceAccountToken"], False)
        blob = json.dumps(self.values)
        self.assertEqual(blob.count("serviceAccountToken"), 1,
                         "coding may hold exactly one projected token: the "
                         "audience-bound inbox identity")
        volume = self.values["persistence"]["inbox-identity"]
        token = volume["volumeSpec"]["projected"]["sources"][0]["serviceAccountToken"]
        self.assertEqual(token["audience"], "toolbridge")
        self.assertLessEqual(token["expirationSeconds"], 3600)
        mounts = volume["advancedMounts"]["opencode-coding"]["main"]
        self.assertTrue(all(m.get("readOnly") for m in mounts))
        forbidden_kinds = {"ServiceAccount", "Role", "RoleBinding",
                           "ClusterRole", "ClusterRoleBinding"}
        for f in sorted(CODING.rglob("*.yaml")):
            for d in docs(f):
                self.assertNotIn(d.get("kind"), forbidden_kinds, f"{f}")

    def test_inbox_egress_is_the_one_new_cluster_peer_allowance(self):
        policies = docs(CODING_APP / "networkpolicy.yaml")
        egress = next(p for p in policies if "Egress" in p["spec"]["policyTypes"])
        matches = [rule for rule in egress["spec"]["egress"]
                   if rule["to"][0].get("podSelector", {}).get("matchLabels")
                   == {"app.kubernetes.io/name": "inbox-intake"}]
        self.assertEqual(len(matches), 1)
        rule = matches[0]
        self.assertEqual(rule["to"][0]["namespaceSelector"]["matchLabels"],
                         {"kubernetes.io/metadata.name": "inbox"})
        self.assertEqual([(p["port"], p["protocol"]) for p in rule["ports"]],
                         [(8443, "TCP")])

    def test_only_coding_scoped_secrets_are_consumed(self):
        allowed_env = {"opencode-coding-server", "paseo-coding-server",
                       "litellm-key-opencode-coding",
                       "litellm-key-opencode-coding-subscription"}
        refs = set()
        for group in ("initContainers", "containers"):
            for c in self.controller.get(group, {}).values():
                for env in c.get("env", {}).values():
                    if isinstance(env, dict) and "secretKeyRef" in env:
                        refs.add(env["secretKeyRef"]["name"])
        self.assertTrue(refs)
        self.assertLessEqual(refs, allowed_env)
        mounted = {v["name"] for v in self.values["persistence"].values()
                   if v.get("type") == "secret"}
        self.assertEqual(mounted, {"opencode-coding-github-token",
                                   "coding-buildkit-client", "coding-registry",
                                   "coding-handoff"})
        self.assertEqual(self.controller["pod"]["imagePullSecrets"],
                          [{"name": "registry-pull-auth"}])

    def test_build_and_handoff_secrets_are_read_only_and_main_only(self):
        persistence = self.values["persistence"]
        for volume, secret, path in (
                ("buildkit-client", "coding-buildkit-client", "/var/run/secrets/coding-buildkit"),
                ("registry-build", "coding-registry", "/var/run/secrets/coding-registry"),
                ("handoff-token", "coding-handoff", "/var/run/secrets/coding-handoff")):
            with self.subTest(volume=volume):
                self.assertEqual(persistence[volume]["type"], "secret")
                self.assertEqual(persistence[volume]["name"], secret)
                self.assertEqual(persistence[volume]["defaultMode"], 0o440)
                self.assertEqual(persistence[volume]["advancedMounts"], {
                    "opencode-coding": {"main": [{"path": path, "readOnly": True}]}})

    def test_buildctl_install_is_unprivileged_and_pinned(self):
        installer = self.controller["initContainers"]["install-buildctl"]
        self.assertEqual(installer["image"]["repository"], "docker.io/moby/buildkit")
        self.assertRegex(installer["image"]["tag"], r"@sha256:[a-f0-9]{64}$")
        self.assertIs(installer["securityContext"]["allowPrivilegeEscalation"], False)
        self.assertIs(installer["securityContext"]["readOnlyRootFilesystem"], True)
        self.assertEqual(installer["securityContext"]["capabilities"], {"drop": ["ALL"]})
        self.assertEqual(self.values["persistence"]["buildctl"]["advancedMounts"]
                         ["opencode-coding"]["main"],
                         [{"path": "/usr/local/bin/buildctl", "subPath": "buildctl", "readOnly": True}])

    def test_admin_secret_names_are_never_referenced(self):
        text = (CODING_APP / "helmrelease.yaml").read_text()
        for pattern in (r"\bopencode-server\b", r"\bpaseo-server\b",
                        r"\blitellm-key-opencode(?!-coding)",
                        r"camofox-secrets", r"opencode-github-token\b",
                        r"opencode-github-app-auth\b",
                        r"opencode-1password\b"):
            self.assertIsNone(re.search(pattern, text), pattern)

    def test_no_admin_mounts_and_own_claims(self):
        persistence = self.values["persistence"]
        self.assertEqual({v.get("existingClaim") for v in persistence.values()
                          if v.get("existingClaim")},
                         {"opencode-coding-home", "opencode-coding-workspace"})
        for absent in ("kubeconfig", "flux-mcp-bridge", "flux-mcp-identity",
                       "camofox-mcp"):
            self.assertNotIn(absent, persistence)
        env_names = set(self.controller["containers"]["main"].get("env", {}))
        self.assertFalse({n for n in env_names if "KUBE" in n or "CAMOFOX" in n})

    def test_init_assembler_assembles_from_shared_source_and_role_overlay(self):
        args = self.controller["initContainers"]["configure-paseo"]["args"][0]
        self.assertIn("/opt/paseo-compat/configure-paseo.py /etc/opencode/profiles "
                      "/etc/paseo/role.json /home/opencode/.paseo/config.json", args)
        persistence = self.values["persistence"]
        for volume, name, path in (("shared-profiles", "opencode-profiles", "/etc/opencode/profiles"),
                                   ("paseo-role-config", "paseo-role-config", "/etc/paseo/role.json")):
            with self.subTest(volume=volume):
                mount = persistence[volume]
                self.assertEqual(mount["type"], "configMap")
                self.assertEqual(mount["name"], name)
                containers = {container
                              for groups in mount["advancedMounts"].values()
                              for container in groups}
                self.assertEqual(containers, {"configure-paseo"})
                entry = mount["advancedMounts"]["opencode-coding"]["configure-paseo"][0]
                self.assertEqual(entry["path"], path)
                self.assertTrue(entry["readOnly"])
        self.assertNotIn("paseo-config", persistence)

    def test_legacy_full_config_map_is_retained_unmounted_for_rollback(self):
        legacy = embedded(CODING_APP / "paseo-config.yaml", "config.json")
        self.assertEqual(legacy["version"], 1)
        self.assertTrue(legacy["daemon"]["agentProfiles"])
        self.assertTrue(legacy["agents"]["providers"]["opencode"]["models"])
        self.assertNotIn("profileNotes", legacy)

    def test_no_admin_helper_scripts_beyond_the_github_helper(self):
        for f in CODING.rglob("*.mjs"):
            self.fail(f"unexpected script mounted into the coding app: {f}")
        helpers = [f.name for f in CODING.rglob("*")
                   if f.suffix in (".py", ".gitconfig")]
        self.assertEqual(sorted(helpers),
                         ["github-credential-helper.py", "github.gitconfig"])

class InboxDiscoverability(unittest.TestCase):
    """A constrained route the sandbox cannot find is a route it works around.

    The inbox is the only sanctioned way for a coding session to obtain a tool,
    so its endpoint, contract and status vocabulary must live where the session
    actually looks: this pod's own managed filesystem and its lead notes.
    """

    @classmethod
    def setUpClass(cls):
        cls.inbox = ROOT / "services/opencode/inbox"
        cls.client = (cls.inbox / "client.py").read_text()
        cls.guide = (cls.inbox / "README.md").read_text()
        cls.persistence = yaml.safe_load((CODING_APP / "helmrelease.yaml").read_text()) \
            ["spec"]["values"]["persistence"]
        cls.notes = role_overlay(CODING_APP / "paseo-role-config.yaml")["profileNotes"]

    def test_client_and_guide_are_generated_and_mounted_read_only(self):
        kustomization = yaml.safe_load((CODING_APP / "kustomization.yaml").read_text())
        entry = next(g for g in kustomization["configMapGenerator"]
                     if g["name"] == "coding-inbox-client")
        self.assertEqual(sorted(f.split("=")[0] for f in entry["files"]),
                         ["README.md", "client.py"])
        for shipped in entry["files"]:
            self.assertTrue((CODING_APP / shipped.split("=", 1)[1]).resolve().is_file(),
                            shipped)
        mount = self.persistence["inbox-client"]
        self.assertEqual(mount["type"], "configMap")
        self.assertEqual(mount["name"], "coding-inbox-client")
        self.assertEqual(mount["advancedMounts"],
                         {"opencode-coding": {"main": [
                             {"path": "/etc/opencode/inbox", "readOnly": True}]}})

    def test_client_is_stdlib_and_never_handles_a_credential_value(self):
        self.assertIn("/var/run/secrets/inbox/token", self.client)
        self.assertIn('"/v1/requests"', self.client)
        self.assertIn("inbox.inbox.svc.cluster.local:8443", self.client)
        modules = set(re.findall(r"^(?:import|from) ([a-z_][a-z_0-9]*)", self.client, re.M))
        self.assertTrue(modules <= {"argparse", "json", "os", "pathlib", "urllib"}, modules)
        self.assertNotIn("--token", self.client)
        self.assertNotRegex(self.client, r"print\([^)]*token", re.I)
        self.assertNotIn('"""', self.client)
        for forbidden in ("subprocess", "kubectl", "config.json", "opencode-home"):
            self.assertNotIn(forbidden, self.client)

    def test_guide_states_the_contract_without_privileged_endpoints(self):
        for required in ("client.py submit", "--catalog-id", "--version", "--purpose",
                         "POST", "GET", "/v1/requests", "/healthz",
                         "http://inbox.inbox.svc.cluster.local:8443",
                         "Authorization: Bearer", "/var/run/secrets/inbox/token",
                         "INBOX_URL", "INBOX_TOKEN_FILE",
                         "approved-sources.json", "expired-hold", "dispatched",
                         "deduplicated"):
            self.assertIn(required, self.guide)
        for privileged in ("vmcp", "toolhive", "camofox", "4483", ":6767", ":4096",
                           "kubernetes.default", "svc.cluster.local:6", "Bearer <token>="):
            self.assertNotIn(privileged, self.guide)

    def test_lead_notes_point_at_the_route_without_a_credential(self):
        self.assertIn("/etc/opencode/inbox/client.py", self.notes["lead"])
        self.assertIn("/etc/opencode/inbox/README.md", self.notes["lead"])
        self.assertNotIn("token", self.notes["lead"])


class BuildKitCapability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = CODING_APP / "buildkit.yaml"
        cls.deployment = by_kind(cls.path, "Deployment")[0]
        cls.pod = cls.deployment["spec"]["template"]["spec"]
        cls.container = cls.pod["containers"][0]

    def test_rootless_buildkit_uses_exact_overlayfs_snapshotter_flag(self):
        snapshotter = [arg for arg in self.container["args"] if arg.startswith("--oci-worker-snapshotter")]
        self.assertEqual(snapshotter, ["--oci-worker-snapshotter=overlayfs"])
        self.assertRegex(self.container["image"], r"^docker\.io/moby/buildkit:[^@]+-rootless@sha256:[a-f0-9]{64}$")
        self.assertEqual(self.pod["nodeSelector"], {"kubernetes.io/hostname": "kristeva"})

    def test_overlayfs_does_not_grant_root_host_access_or_service_account_credentials(self):
        self.assertEqual(self.pod["securityContext"], {"runAsUser": 1000, "runAsGroup": 1000, "fsGroup": 1000})
        self.assertIs(self.pod["automountServiceAccountToken"], False)
        self.assertFalse(self.container.get("securityContext", {}).get("privileged", False))
        for field in ("hostNetwork", "hostPID", "hostIPC"):
            self.assertFalse(self.pod.get(field, False), field)
        self.assertTrue(all("hostPath" not in volume for volume in self.pod["volumes"]))

    def test_overlayfs_retains_bounded_private_cache(self):
        claim = by_kind(self.path, "PersistentVolumeClaim")[0]
        self.assertEqual(claim["metadata"]["name"], "coding-buildkit-cache")
        self.assertEqual(claim["spec"]["resources"]["requests"]["storage"], "25Gi")
        self.assertIn("--oci-worker-gc-keepstorage=16000", self.container["args"])
        cache = next(volume for volume in self.pod["volumes"] if volume["name"] == "cache")
        self.assertEqual(cache["persistentVolumeClaim"], {"claimName": "coding-buildkit-cache"})


class NetworkBoundary(unittest.TestCase):
    """Checks the REAL boundary, not its shape: substitute the policy's
    ${...} tokens from the same literals Flux injects (cluster-settings.yaml)
    and require every address the cluster publishes to fall inside the
    internet rule's except set."""

    @classmethod
    def setUpClass(cls):
        cls.policies = by_kind(CODING_APP / "networkpolicy.yaml", "NetworkPolicy")
        cls.values = settings_values()
        pod_cidr, svc_cidr = talos_subnets()
        cls.internet = next(
            rule for p in cls.policies if "Egress" in p["spec"]["policyTypes"]
            for rule in p["spec"]["egress"]
            if any("ipBlock" in to for to in rule["to"]))
        cls.excepted = []
        for entry in cls.internet["to"][0]["ipBlock"]["except"]:
            entry = (entry.replace("${CLUSTER_CIDR}", cls.values["CLUSTER_CIDR"])
                            .replace("${LAN_CIDR}", cls.values["LAN_CIDR"]))
            cls.excepted.append(ipaddress.ip_network(entry))
        cls.svc_cidr = svc_cidr
        cls.pod_cidr = pod_cidr

    def covered(self, addr):
        ip = ipaddress.ip_address(addr)
        return any(ip in net for net in self.excepted)

    def test_policies_select_only_the_coding_pod(self):
        self.assertEqual(len(self.policies), 2)
        for p in self.policies:
            self.assertEqual(
                p["spec"]["podSelector"]["matchLabels"],
                {"app.kubernetes.io/name": "opencode-coding",
                 "app.kubernetes.io/instance": "opencode-coding"})

    def test_cluster_subnets_match_the_talos_source_of_truth(self):
        self.assertEqual(self.pod_cidr, self.values["CLUSTER_CIDR"])
        self.assertIn(ipaddress.ip_network(self.svc_cidr), self.excepted,
                      "Service CIDR from talos serviceSubnets must be excepted")

    def test_every_published_cluster_address_is_excluded(self):
        """Real-boundary check: every IPv4 (bare or CIDR) that
        cluster-settings.yaml publishes — API LB, gateway LBs, node/DNS/gateway
        IPs, and the LAN/server/IoT/BGP/VPN/trusted/noads/link-local CIDRs —
        must be covered by the internet rule's except list."""
        tokens = set(IPV4_TOKEN.findall(CLUSTER_SETTINGS.read_text()))
        self.assertGreaterEqual(len(tokens), 18, "tokenizer regressed against the file")
        for token in tokens:
            with self.subTest(addr=token):
                if "/" in token:
                    net = ipaddress.ip_network(token)
                    self.assertTrue(any(net.subnet_of(e) for e in self.excepted
                                        if net.version == e.version),
                                    f"{token} not inside the except set")
                else:
                    self.assertTrue(self.covered(token),
                                    f"{token} not inside the except set")

    def test_nodes_and_management_are_covered(self):
        self.assertTrue(ipaddress.ip_network(self.values["SERVER_CIDR"]).subnet_of(
            ipaddress.ip_network(self.values["LAN_CIDR"])))
        for probe in ("192.168.42.10", "192.168.42.16"):  # live node range
            self.assertTrue(self.covered(probe), probe)
        self.assertTrue(self.covered("169.254.255.20"))  # TB_RING / metadata space
        self.assertTrue(self.covered("100.100.100.100"))  # tailnet CGNAT
        self.assertTrue(self.covered("10.43.0.1"))  # kube API via ClusterIP
        self.assertTrue(self.covered("10.42.7.7"))  # any pod IP (admin agent)

    def test_web_rule_excludes_private_and_special_ipv4_ranges(self):
        for probe in ("0.0.0.1", "10.1.2.3", "127.0.0.1", "172.16.1.2",
                      "192.168.250.1", "224.0.0.1", "255.255.255.255"):
            with self.subTest(probe=probe):
                self.assertTrue(self.covered(probe))

    def test_public_internet_is_allowed_for_web_work(self):
        self.assertEqual(self.internet["to"][0]["ipBlock"]["cidr"], "0.0.0.0/0")
        self.assertEqual({(p["port"], p["protocol"]) for p in self.internet["ports"]},
                         {(80, "TCP"), (443, "TCP")})
        for banned in (22, 6443, 10250):
            self.assertNotIn(banned, [p["port"] for p in self.internet["ports"]])
        self.assertFalse(self.covered("140.82.112.0"))

    def test_egress_keeps_dns_and_narrow_litellm_allows(self):
        egress = next(p for p in self.policies if "Egress" in p["spec"]["policyTypes"])
        self.assertEqual(egress["spec"]["policyTypes"], ["Egress"])
        rules = egress["spec"]["egress"]
        self.assertEqual(len(rules), 7)
        dns = next(rule for rule in rules if rule["to"][0].get("podSelector", {})
                   .get("matchLabels") == {"k8s-app": "kube-dns"})
        model = next(rule for rule in rules if rule["to"][0].get("podSelector", {})
                     .get("matchLabels") == {"app.kubernetes.io/name": "litellm"})
        self.assertEqual(len(dns["to"]), 1)
        self.assertEqual(len(model["to"]), 1)
        self.assertEqual(dns["to"][0]["namespaceSelector"]["matchLabels"],
                         {"kubernetes.io/metadata.name": "kube-system"})
        self.assertEqual(dns["to"][0]["podSelector"]["matchLabels"],
                         {"k8s-app": "kube-dns"})
        self.assertEqual({(p["port"], p["protocol"]) for p in dns["ports"]},
                         {(53, "UDP"), (53, "TCP")})
        self.assertEqual(model["to"][0]["namespaceSelector"]["matchLabels"],
                         {"kubernetes.io/metadata.name": "llm"})
        self.assertEqual(model["to"][0]["podSelector"]["matchLabels"],
                         {"app.kubernetes.io/name": "litellm"})
        self.assertEqual([(p["port"], p["protocol"]) for p in model["ports"]],
                          [(4000, "TCP")])

    def test_build_registry_and_handoff_egress_are_exact_scoped_exceptions(self):
        egress = next(p for p in self.policies if "Egress" in p["spec"]["policyTypes"])
        expected = {
            "coding-buildkit": (None, 1234),
            "opencode-handoff": ("llm", 8080),
            "registry": ("cluster-infra", 8080),
        }
        for app, (namespace, port) in expected.items():
            with self.subTest(app=app):
                matches = [rule for rule in egress["spec"]["egress"]
                           if rule["to"][0].get("podSelector", {}).get("matchLabels")
                           == {"app.kubernetes.io/name": app}]
                self.assertEqual(len(matches), 1)
                peer = {"podSelector": {"matchLabels": {"app.kubernetes.io/name": app}}}
                if namespace:
                    peer["namespaceSelector"] = {"matchLabels": {
                        "kubernetes.io/metadata.name": namespace}}
                self.assertEqual(matches[0]["to"], [peer])
                self.assertEqual(len(matches[0]["ports"]), 1)
                self.assertEqual(matches[0]["ports"][0]["port"], port)
                self.assertEqual(matches[0]["ports"][0].get("protocol", "TCP"), "TCP")

    def test_ingress_is_internal_gateway_only(self):
        ingress = next(p for p in self.policies if "Ingress" in p["spec"]["policyTypes"])
        self.assertEqual(ingress["spec"]["policyTypes"], ["Ingress"])
        self.assertEqual(len(ingress["spec"]["ingress"]), 1)
        rule = ingress["spec"]["ingress"][0]
        self.assertEqual(len(rule["from"]), 1)
        peer = rule["from"][0]
        self.assertEqual(peer["namespaceSelector"]["matchLabels"],
                         {"kubernetes.io/metadata.name": "envoy-system"})
        self.assertEqual(peer["podSelector"]["matchLabels"],
                         {"app.kubernetes.io/name": "envoy",
                          "gateway.envoyproxy.io/owning-gateway-name": "envoy-internal"})
        self.assertEqual({(p["port"], p["protocol"]) for p in rule["ports"]},
                         {(4096, "TCP"), (6767, "TCP")})
        self.assertNotIn("ipBlock", json.dumps(ingress))

class GitHubReadOnly(unittest.TestCase):
    """The dedicated read-only path: private clone of cogito-ops without any
    write authority and without the App private key inside the pod."""

    @classmethod
    def setUpClass(cls):
        cls.docs = docs(CODING_APP / "github-app.yaml")
        cls.gen = next(d for d in cls.docs
                       if d["kind"] == "GithubAccessToken")["spec"]
        cls.admin_docs = docs(ADMIN_APP / "github-app.yaml")
        cls.admin_gen = next(d for d in cls.admin_docs
                             if d["kind"] == "GithubAccessToken")["spec"]

    def test_same_app_and_installation_as_admin(self):
        for field in ("appID", "installID"):
            self.assertEqual(self.gen[field], self.admin_gen[field])
        self.assertEqual(self.gen["repositories"], self.admin_gen["repositories"])

    def test_token_is_read_only(self):
        self.assertEqual(self.gen["permissions"], {"contents": "read"})

    def test_private_key_source_shared_but_namespaced_separately(self):
        es = next(d for d in self.docs if d["kind"] == "ExternalSecret"
                  and d["metadata"]["name"] == "opencode-coding-github-app-auth")
        admin_es = next(d for d in self.admin_docs if d["kind"] == "ExternalSecret"
                        and "app-auth" in d["metadata"]["name"])
        self.assertEqual(es["spec"]["data"][0]["remoteRef"],
                         admin_es["spec"]["data"][0]["remoteRef"])  # same source
        self.assertNotEqual(es["spec"]["target"]["name"],
                            admin_es["spec"]["target"]["name"])  # separate Secret
        gen_es = next(d for d in self.docs if d["kind"] == "ExternalSecret"
                      and d["metadata"]["name"] == "opencode-coding-github-token")
        self.assertEqual(gen_es["spec"]["dataFrom"][0]["sourceRef"]
                         ["generatorRef"]["name"], "opencode-coding")
        self.assertEqual(gen_es["spec"]["target"]["name"],
                         "opencode-coding-github-token")
        self.assertEqual(gen_es["spec"]["target"]["template"]["metadata"]
                         ["annotations"]["reloader.stakater.com/ignore"], "true")

    def test_private_key_never_reaches_the_pod(self):
        hr = yaml.safe_load((CODING_APP / "helmrelease.yaml").read_text())
        blob = json.dumps(hr["spec"]["values"])
        self.assertNotIn("opencode-coding-github-app-auth", blob)
        self.assertNotIn("private-key", blob)

    def test_helper_is_repository_scoped(self):
        helper = (CODING_APP / "github-credential-helper.py").read_text()
        gitconfig = (CODING_APP / "github.gitconfig").read_text()
        self.assertIn("timblakely/cogito-ops", helper)
        self.assertIn("github.com", helper)
        self.assertIn("useHttpPath = true", gitconfig)
        self.assertIn("/etc/opencode/github/github-credential-helper.py", gitconfig)

class StateAndHostnames(unittest.TestCase):
    def test_claims_and_backup_identity_are_coding_scoped(self):
        pvcs = by_kind(CODING_APP / "pvc.yaml", "PersistentVolumeClaim")
        names = {p["metadata"]["name"] for p in pvcs}
        self.assertEqual(names, {"opencode-coding-home", "opencode-coding-workspace"})
        for p in pvcs:
            self.assertEqual(p["metadata"]["annotations"],
                             {"kustomize.toolkit.fluxcd.io/prune": "disabled"})
        self.assertEqual(by_kind(CODING_APP / "kopiur.yaml", "Repository"), [])
        policies = by_kind(CODING_APP / "kopiur.yaml", "SnapshotPolicy")
        self.assertEqual({p["spec"]["sources"][0]["pvc"]["name"] for p in policies},
                         names)
        for p in policies:
            self.assertEqual(p["spec"]["repository"],
                             {"kind": "ClusterRepository", "name": "nas"})
            self.assertTrue(p["spec"]["credentialProjection"]["enabled"])
            self.assertEqual(p["spec"]["identity"],
                             {"username": "opencode-coding", "hostname": "coding"})

    def test_hostnames_and_backends(self):
        hr = yaml.safe_load((CODING_APP / "helmrelease.yaml").read_text())
        route = hr["spec"]["values"]["route"]["main"]
        self.assertEqual(route["hostnames"], ["${APP_URL}"])
        self.assertEqual(route["parentRefs"],
                         [{"name": "envoy-internal", "namespace": "envoy-system",
                           "sectionName": "https"}])
        paseo_route = by_kind(CODING_APP / "paseo-gateway.yaml", "HTTPRoute")[0]
        self.assertEqual(paseo_route["spec"]["hostnames"],
                         ["paseo-coding.${DOMAIN_NAME}"])
        backend = paseo_route["spec"]["rules"][0]["backendRefs"][0]
        self.assertEqual((backend["name"], backend["port"]),
                         ("opencode-coding-paseo", 6767))
        self.assertEqual(paseo_route["spec"]["rules"][0]["timeouts"],
                         {"request": "0s", "backendRequest": "0s"})
        env = hr["spec"]["values"]["controllers"]["opencode-coding"] \
            ["containers"]["paseo"]["env"]
        self.assertEqual(env["PASEO_HOSTNAMES"], "paseo-coding.${DOMAIN_NAME}")
        self.assertEqual(env["PASEO_RELAY_ENABLED"], "false")

    def test_ui_auth_is_separate(self):
        client = by_kind(CODING_APP / "gateway-auth.yaml", "PocketIDOIDCClient")[0]
        self.assertEqual(client["spec"]["clientID"], "opencode-coding")
        self.assertEqual(client["spec"]["secret"]["name"], "opencode-coding-oidc")
        self.assertEqual(client["spec"]["allowedUserGroups"],
                         [{"name": "opencode-coding", "namespace": "coding"}])
        policy = by_kind(CODING_APP / "gateway-auth.yaml", "SecurityPolicy")[0]
        self.assertEqual(policy["spec"]["targetRefs"][0]["name"], "opencode-coding")
        self.assertEqual(policy["spec"]["oidc"]["clientIDRef"]["name"],
                         "opencode-coding-oidc")

    def test_server_credentials_are_generated_and_pushed_to_own_items(self):
        for filename, secret in (("externalsecret.yaml", "opencode-coding-server"),
                                 ("paseo-externalsecret.yaml", "paseo-coding-server")):
            with self.subTest(secret=secret):
                es = by_kind(CODING_APP / filename, "ExternalSecret")[0]
                self.assertEqual(es["spec"]["target"]["name"], secret)
                self.assertEqual(
                    es["spec"]["dataFrom"][0]["sourceRef"]["generatorRef"]["name"],
                    "cnpg-pass-generator")
                push = by_kind(CODING_APP / filename, "PushSecret")[0]
                remote = push["spec"]["data"][0]["match"]["remoteRef"]
                self.assertNotIn(remote["remoteKey"], {"opencode", "paseo"})

class LeadDefaultsLaunchDefaultOnCoding(unittest.TestCase):
    """The shared plugin block enables lead-defaults on this host too, so a fresh
    opencode-provider session launches as Lead. This is accepted design, recorded
    in the namespace README with its probe line; these assertions make a silent
    reversal of that default impossible."""

    def setUp(self):
        self.paseo = coder_paseo()

    def test_lead_defaults_plugin_is_enabled_for_coding_sessions(self):
        self.assertTrue(self.paseo["pluginsEnabled"])
        self.assertEqual(self.paseo["plugins"]["lead-defaults"],
                         {"source": "directory",
                          "path": "/opt/paseo-lead-defaults/lead-defaults",
                          "enabled": True})

    def test_lead_is_a_managed_profile_and_coding_is_not(self):
        self.assertIn("lead", shared_source()["managedProfiles"])
        self.assertNotIn("coding", shared_source()["managedProfiles"])
        self.assertIn("lead", profile_map(self.paseo))

    def test_genui_plugin_survives_alongside_lead_defaults(self):
        self.assertIn("genui", self.paseo["plugins"])


if __name__ == "__main__":
    unittest.main()
