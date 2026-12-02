import base64
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, patch

import yaml


ROOT = Path(__file__).resolve().parents[2]
HANDOFF = Path(__file__).with_name("handoff")
MANIFEST = "kubernetes/apps/coding/opencode-coding/app/helmrelease.yaml"
REPOSITORY = "registry.timblakely.com/timblakely/coding/opencode-cogito"
DIGEST = "sha256:" + "a" * 64


def load(name):
    spec = importlib.util.spec_from_file_location("handoff_helmrelease_test_" + name, HANDOFF / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


broker = load("broker")
with patch.dict(sys.modules, {"broker": broker}):
    admin = load("admin")


def target_policy():
    return {
        "authorization": "opencode-coding-iteration", "expires": "2099-01-01T00:00:00+00:00",
        "repository": REPOSITORY, "manifest": MANIFEST,
        "render_path": "kubernetes/apps/coding/opencode-coding/app", "namespace": "coding",
        "workload": "opencode-coding", "kustomization": "opencode-coding",
        "controller": "opencode-coding", "resource_kind": "HelmRelease",
        "image_containers": ["main", "paseo"], "image_init_containers": ["configure-paseo"],
        "smoke_port": 4096, "smoke_path": "/api/info", "smoke_auth_secret": "opencode-coding-server",
        "smoke_auth_key": "server-password", "smoke_auth_username": "opencode",
    }


def source_fixture():
    return (ROOT / MANIFEST).read_text()


def selected_images(resource):
    controller = resource["spec"]["values"]["controllers"]["opencode-coding"]
    return [controller["containers"][name]["image"] for name in ("main", "paseo")] + [
        controller["initContainers"]["configure-paseo"]["image"]]


def request_payload(text=None):
    resource = yaml.safe_load(source_fixture() if text is None else text)
    image = selected_images(resource)[0]
    return {
        "target": "opencode-coding", "authorization": "opencode-coding-iteration",
        "image": REPOSITORY + "@" + DIGEST,
        "expected_image": image["repository"] + ":" + image["tag"],
        "source_revision": "b" * 40, "snapshot_sha256": "c" * 64,
    }


def helmrelease_fixture(text, generation=17):
    resource = yaml.safe_load(text)
    resource["metadata"].update(namespace="coding", generation=generation)
    resource["status"] = {
        "observedGeneration": generation,
        "conditions": [{"type": "Ready", "status": "True", "observedGeneration": generation}],
    }
    return resource


def deployment_fixture(image):
    return {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": "opencode-coding", "namespace": "coding", "generation": 23},
        "spec": {"replicas": 1, "template": {"spec": {
            "containers": [{"name": name, "image": image} for name in ("main", "paseo")],
            "initContainers": [{"name": "install-buildctl", "image": "docker.io/moby/buildkit@sha256:" + "f" * 64},
                               {"name": "configure-paseo", "image": image}],
        }}},
        "status": {"observedGeneration": 23, "replicas": 1, "updatedReplicas": 1,
                   "readyReplicas": 1, "availableReplicas": 1},
    }


def pod_fixture(image):
    template = deployment_fixture(image)["spec"]["template"]
    return {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": "opencode-coding-test-pod", "namespace": "coding"},
        "spec": template["spec"],
        "status": {
            "phase": "Running", "conditions": [{"type": "Ready", "status": "True"}],
            "containerStatuses": [
                {"name": name, "ready": True, "imageID": "containerd://" + image.split("@")[1],
                 "state": {"running": {}}} for name in ("main", "paseo")],
            "initContainerStatuses": [
                {"name": "install-buildctl", "ready": True,
                 "imageID": "containerd://sha256:" + "f" * 64,
                 "state": {"terminated": {"exitCode": 0}}},
                {"name": "configure-paseo", "ready": True,
                 "imageID": "containerd://" + image.split("@")[1],
                 "state": {"terminated": {"exitCode": 0}}}],
        },
    }


class HelmReleaseFixtures(unittest.TestCase):
    def test_checked_in_policy_pins_coding_helmrelease_and_authenticated_smoke(self):
        policy = json.loads((HANDOFF / "policy.json").read_text())
        target = policy["targets"]["opencode-coding"]
        for field, value in target_policy().items():
            if field not in ("authorization", "expires"):
                with self.subTest(field=field):
                    self.assertEqual(target[field], value)
        value = dict(request_payload(), authorization=target["authorization"])
        self.assertEqual(broker.validate(value, policy), target)

    def test_real_source_has_shared_selected_image_and_independent_buildctl(self):
        text = source_fixture()
        resource = yaml.safe_load(text)
        self.assertEqual(resource["kind"], "HelmRelease")
        self.assertEqual(resource["metadata"]["name"], "opencode-coding")
        self.assertEqual(text.count("&image"), 1)
        self.assertEqual(text.count("*image"), 2)
        images = selected_images(resource)
        self.assertIs(images[0], images[1])
        self.assertIs(images[0], images[2])
        buildctl = resource["spec"]["values"]["controllers"]["opencode-coding"]["initContainers"]["install-buildctl"]
        self.assertEqual(buildctl["image"]["repository"], "docker.io/moby/buildkit")
        self.assertIsNot(buildctl["image"], images[0])

    def test_broker_accepts_raw_tagged_expected_pin_and_exact_candidate_repository(self):
        value = request_payload()
        self.assertIn(":", value["expected_image"].split("@")[0])
        self.assertEqual(broker.validate(value, {"targets": {"opencode-coding": target_policy()}}), target_policy())

    def test_broker_rejects_candidate_outside_exact_authorized_repository(self):
        for repository in (
                "registry.timblakely.com/timblakely/opencode-cogito",
                REPOSITORY + "-other", REPOSITORY + "/nested",
                "registry.example.test/timblakely/coding/opencode-cogito"):
            with self.subTest(repository=repository):
                value = dict(request_payload(), image=repository + "@" + DIGEST)
                with self.assertRaises(ValueError):
                    broker.validate(value, {"targets": {"opencode-coding": target_policy()}})


class HelmReleaseManifestUpdates(unittest.TestCase):
    def setUp(self):
        self.text = source_fixture()
        self.target = target_policy()
        self.payload = request_payload(self.text)

    def test_real_manifest_changes_only_anchored_repository_and_tag(self):
        before = yaml.safe_load(self.text)
        old_image = selected_images(before)[0]
        updated = admin.update_manifest(self.text, self.target, self.payload)
        new_tag = "candidate-" + DIGEST[7:19] + "@" + DIGEST
        expected_text = self.text.replace("repository: " + old_image["repository"], "repository: " + REPOSITORY, 1)
        expected_text = expected_text.replace("tag: " + old_image["tag"], "tag: " + new_tag, 1)
        self.assertEqual(updated, expected_text)
        after = yaml.safe_load(updated)
        expected = copy.deepcopy(before)
        selected_images(expected)[0].update(repository=REPOSITORY, tag=new_tag)
        self.assertEqual(after, expected)
        self.assertEqual(updated.count("&image"), 1)
        self.assertEqual(updated.count("*image"), 2)
        images = selected_images(after)
        self.assertIs(images[0], images[1])
        self.assertIs(images[0], images[2])
        self.assertEqual(after["spec"]["values"]["controllers"]["opencode-coding"]["initContainers"]["install-buildctl"],
                         before["spec"]["values"]["controllers"]["opencode-coding"]["initContainers"]["install-buildctl"])

    def test_quoted_image_scalars_keep_their_styles(self):
        old_image = selected_images(yaml.safe_load(self.text))[0]
        for quote in ("'", '"'):
            with self.subTest(quote=quote):
                text = self.text.replace("repository: " + old_image["repository"],
                                         "repository: " + quote + old_image["repository"] + quote, 1)
                text = text.replace("tag: " + old_image["tag"], "tag: " + quote + old_image["tag"] + quote, 1)
                updated = admin.update_manifest(text, self.target, self.payload)
                self.assertIn("repository: " + quote + REPOSITORY + quote, updated)
                self.assertIn("tag: " + quote + "candidate-" + DIGEST[7:19] + "@" + DIGEST + quote, updated)

    def test_selected_image_divergence_is_rejected(self):
        for group, name in (("containers", "main"), ("containers", "paseo"), ("initContainers", "configure-paseo")):
            with self.subTest(group=group, name=name):
                resource = yaml.safe_load(self.text)
                entry = resource["spec"]["values"]["controllers"]["opencode-coding"][group][name]
                entry["image"] = dict(entry["image"], tag="different@sha256:" + "d" * 64)
                with self.assertRaises(ValueError):
                    admin.update_manifest(yaml.safe_dump(resource), self.target, self.payload)

    def test_equal_but_unshared_image_mappings_are_rejected(self):
        resource = json.loads(json.dumps(yaml.safe_load(self.text)))
        with self.assertRaisesRegex(ValueError, "share one image anchor"):
            admin.update_manifest(yaml.safe_dump(resource), self.target, self.payload)

    def test_extra_alias_cannot_mutate_an_unauthorized_path(self):
        with self.assertRaisesRegex(ValueError, "outside authorized image paths"):
            admin.update_manifest(self.text + "\nunexpectedImage: *image\n", self.target, self.payload)

    def test_wrong_namespace_name_or_kind_is_rejected(self):
        for field, value in (("namespace", "llm"), ("name", "opencode"), ("kind", "Deployment")):
            with self.subTest(field=field):
                resource = yaml.safe_load(self.text)
                if field == "kind":
                    resource[field] = value
                else:
                    resource["metadata"][field] = value
                with self.assertRaisesRegex(ValueError, "manifest identity"):
                    admin.update_manifest(yaml.safe_dump(resource), self.target, self.payload)

    def test_source_compare_and_swap_requires_exact_raw_full_reference(self):
        image = selected_images(yaml.safe_load(self.text))[0]
        canonical = image["repository"] + "@" + image["tag"].split("@")[1]
        for expected in (canonical, REPOSITORY + "@" + DIGEST):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, "desired image changed"):
                    admin.update_manifest(self.text, self.target, dict(self.payload, expected_image=expected))


class HelmReleaseRuntimeVerification(unittest.TestCase):
    def setUp(self):
        self.target = target_policy()
        self.image = REPOSITORY + "@" + DIGEST
        self.tagged = REPOSITORY + ":runtime-tag@" + DIGEST

    def test_canonical_and_tagged_pins_have_the_same_identity(self):
        self.assertEqual(admin.image_identity(self.image), (REPOSITORY, DIGEST))
        self.assertEqual(admin.image_identity(self.tagged), (REPOSITORY, DIGEST))
        for value in ("preview:latest", self.image + "\n", REPOSITORY + "@sha256:" + "A" * 64):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    admin.image_identity(value)

    def test_deployment_selects_runtime_and_init_by_name_not_position(self):
        resource = deployment_fixture(self.tagged)
        resource["spec"]["template"]["spec"]["containers"].reverse()
        images = admin.deployment_images(resource, self.target)
        self.assertEqual(images, {("containers", "main"): self.tagged,
                                  ("containers", "paseo"): self.tagged,
                                  ("initContainers", "configure-paseo"): self.tagged})

    def test_missing_or_duplicate_deployment_paths_are_rejected(self):
        for group, name in (("containers", "main"), ("containers", "paseo"), ("initContainers", "configure-paseo")):
            for duplicate in (False, True):
                with self.subTest(group=group, name=name, duplicate=duplicate):
                    resource = deployment_fixture(self.image)
                    entries = resource["spec"]["template"]["spec"][group]
                    entry = next(item for item in entries if item["name"] == name)
                    entries.append(copy.deepcopy(entry)) if duplicate else entries.remove(entry)
                    with self.assertRaises(ValueError):
                        admin.deployment_images(resource, self.target)

    def test_every_selected_pod_image_and_runtime_digest_is_verified(self):
        pod = pod_fixture(self.tagged)
        pod["spec"]["containers"].reverse()
        pod["status"]["containerStatuses"].reverse()
        self.assertEqual(set(admin.verify_pod_images(pod, self.target, self.image)), {
            "containers/main", "containers/paseo", "initContainers/configure-paseo"})
        for group, field, name in (("containers", "containerStatuses", "main"),
                                   ("containers", "containerStatuses", "paseo"),
                                   ("initContainers", "initContainerStatuses", "configure-paseo")):
            for mutation in ("spec", "imageID", "missing-status", "duplicate-status", "state"):
                with self.subTest(name=name, mutation=mutation):
                    pod = pod_fixture(self.image)
                    entry = next(item for item in pod["status"][field] if item["name"] == name)
                    if mutation == "spec":
                        next(item for item in pod["spec"][group] if item["name"] == name)["image"] = REPOSITORY + "@sha256:" + "d" * 64
                    elif mutation == "imageID":
                        entry["imageID"] = "containerd://sha256:" + "d" * 64
                    elif mutation == "missing-status":
                        pod["status"][field].remove(entry)
                    elif mutation == "duplicate-status":
                        pod["status"][field].append(copy.deepcopy(entry))
                    else:
                        entry["state"] = {"terminated": {"exitCode": 1}} if group == "initContainers" else {"waiting": {}}
                    with self.assertRaises(ValueError):
                        admin.verify_pod_images(pod, self.target, self.image)

    def test_live_helmrelease_must_be_ready_at_current_observed_generation(self):
        text = admin.update_manifest(source_fixture(), self.target, request_payload())
        resource = helmrelease_fixture(text)
        admin.verify_helm_ready(resource, self.target, self.image)
        for mutation in ("observedGeneration", "condition-generation", "not-ready", "missing-ready", "namespace", "image"):
            with self.subTest(mutation=mutation):
                changed = copy.deepcopy(resource)
                if mutation == "observedGeneration":
                    changed["status"]["observedGeneration"] -= 1
                elif mutation == "condition-generation":
                    changed["status"]["conditions"][0]["observedGeneration"] -= 1
                elif mutation == "not-ready":
                    changed["status"]["conditions"][0]["status"] = "False"
                elif mutation == "missing-ready":
                    changed["status"]["conditions"] = []
                elif mutation == "namespace":
                    changed["metadata"]["namespace"] = "llm"
                else:
                    selected_images(changed)[0]["tag"] = "wrong@sha256:" + "d" * 64
                with self.assertRaises(ValueError):
                    admin.verify_helm_ready(changed, self.target, self.image)


class HelmReleaseExecution(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.id = "f" * 64
        self.workspace = self.root / ("rollout-" + self.id)
        self.logs = self.root / "results"
        self.target = target_policy()
        self.text = source_fixture()
        self.payload = request_payload(self.text)
        self.row = {"id": self.id, "status": "dispatched", "payload": self.payload}
        self.original = "1" * 40
        self.revision = "2" * 40
        self.password = "test-only-smoke-password-never-log"
        self.headers = {"Authorization": "Basic " + base64.b64encode(("opencode:" + self.password).encode()).decode()}
        self.live_hr = helmrelease_fixture(self.text)
        self.live_deployment = deployment_fixture(self.payload["expected_image"])
        self.final_hr = helmrelease_fixture(self.text, generation=18)
        selected_images(self.final_hr)[0].update(repository=REPOSITORY, tag="candidate-" + DIGEST[7:19] + "@" + DIGEST)
        self.final_deployment = deployment_fixture(REPOSITORY + ":runtime-tag@" + DIGEST)
        self.final_pod = pod_fixture(REPOSITORY + "@" + DIGEST)
        self.published = False
        self.commands = []
        self.transitions = []
        (self.root / "policy.json").write_text(json.dumps({"targets": {"opencode-coding": self.target}}))

    def path(self, value):
        value = Path(value)
        if value == Path(admin.__file__):
            return self.root / "admin.py"
        if str(value) == "/workspace/worktrees/rollout-" + self.id:
            return self.workspace
        if str(value) == "/workspace/handoff-results":
            return self.logs
        if value.is_relative_to(self.root):
            return value
        raise AssertionError("unexpected file access: " + str(value))

    def prepare(self, workspace, log):
        self.assertEqual(workspace, self.workspace)
        file = workspace / MANIFEST
        file.parent.mkdir(parents=True)
        file.write_text(self.text)
        return self.original

    def api(self, path, body=None):
        self.assertEqual(path, "/admin/requests/" + self.id)
        if body:
            self.assertEqual(body["expected"], self.row["status"])
            self.row["status"] = body["status"]
            self.transitions.append(copy.deepcopy(body))
        return copy.deepcopy(self.row)

    def run_command(self, command, cwd, log, timeout=120):
        self.assertEqual(cwd, self.workspace)
        self.commands.append(command)
        if command[:3] == ["kubectl", "get", "helmrelease"]:
            return json.dumps(self.final_hr if self.published else self.live_hr)
        if command[:3] == ["kubectl", "get", "deployment"]:
            return json.dumps(self.final_deployment if self.published else self.live_deployment)
        if command[:3] == ["kubectl", "get", "kustomization"]:
            return json.dumps({"status": {"lastAppliedRevision": "main@sha1:" + self.revision,
                                          "conditions": [{"type": "Ready", "status": "True"}]}})
        if command[:3] == ["kubectl", "get", "pods"]:
            return json.dumps({"items": [self.final_pod]})
        if command[:2] == ["jj", "log"]:
            return self.original if "main@origin" in command else self.revision
        if command == ["jj", "diff", "--name-only"]:
            return MANIFEST
        if command[:3] == ["flux", "build", "kustomization"]:
            text = (self.workspace / MANIFEST).read_text()
            resource = yaml.safe_load(text.replace("${APP_URL}", "opencode-coding.example.test")
                                      .replace("${DOMAIN_NAME}", "example.test"))
            resource["metadata"]["namespace"] = "coding"
            return yaml.safe_dump(resource)
        if command[:2] == ["kubectl", "apply"]:
            rendered = Path(command[command.index("-f") + 1]).read_text()
            self.assertNotIn("${", rendered)
            self.assertNotIn("example.invalid", rendered)
            self.assertEqual(yaml.safe_load(rendered)["metadata"]["namespace"], "coding")
            return ""
        if command[:3] == ["jj", "git", "push"]:
            self.published = True
            return ""
        if command[:2] in (["jj", "describe"], ["jj", "bookmark"], ["jj", "git"],
                           ["kubectl", "apply"], ["kubectl", "rollout"], ["flux", "reconcile"]):
            return ""
        if command == ["scripts/flate.sh", "test"]:
            self.assertEqual(timeout, 900)
            return ""
        raise AssertionError("unexpected command: " + repr(command))

    def subprocess_run(self, command, **kwargs):
        self.commands.append(command)
        self.assertEqual(kwargs["cwd"], self.workspace)
        if command[:2] == ["kubectl", "diff"]:
            return SimpleNamespace(returncode=1)
        self.assertEqual(command, ["kubectl", "get", "secret", "opencode-coding-server", "-n", "coding", "-o", "json"])
        return SimpleNamespace(returncode=0, stdout=json.dumps({"data": {
            "server-password": base64.b64encode(self.password.encode()).decode()}}))

    def execute(self):
        with patch.object(admin, "Path", side_effect=self.path), \
                patch.object(admin, "api", side_effect=self.api), \
                patch.object(admin, "verify_registry") as registry, \
                patch.object(admin, "prepare_workspace", side_effect=self.prepare), \
                patch.object(admin, "run", side_effect=self.run_command), \
                patch.object(admin.subprocess, "run", side_effect=self.subprocess_run), \
                patch.object(admin, "smoke_check") as smoke:
            admin.execute(self.id)
        return registry, smoke

    def assert_failed_before_publication(self):
        self.assertFalse(self.published)
        self.assertEqual(self.row["status"], "needs-inspection")
        self.assertFalse(any(command[:3] == ["jj", "git", "push"] for command in self.commands))

    def test_real_helmrelease_rollout_checks_all_images_and_authenticated_trusted_smoke(self):
        registry, smoke = self.execute()
        registry.assert_called_once_with(self.payload["image"])
        self.assertTrue(self.published)
        self.assertEqual([item["status"] for item in self.transitions], ["running", "succeeded"])
        result = self.transitions[-1]["result"]
        self.assertEqual(result["revision"], self.revision)
        self.assertEqual(set(result["image_ids"]), {
            "containers/main", "containers/paseo", "initContainers/configure-paseo"})
        self.assertIn(["flux", "build", "kustomization", "opencode-coding", "-n", "coding", "--path",
                       self.target["render_path"], "--strict-substitute"], self.commands)
        self.assertLess(self.commands.index(["scripts/flate.sh", "test"]), next(
            index for index, command in enumerate(self.commands) if command[:3] == ["flux", "build", "kustomization"]))
        self.assertFalse(any(command[:2] == ["kubectl", "exec"] for command in self.commands))
        smoke.assert_called_once_with("coding", "opencode-coding-test-pod", "/api/info", self.workspace,
                                      ANY, remote_port=4096, headers=self.headers)
        content = (self.logs / (self.id + ".log")).read_text() + json.dumps(self.transitions) + repr(self.commands)
        for secret in (self.password, self.headers["Authorization"], base64.b64encode(self.password.encode()).decode()):
            self.assertNotIn(secret, content)

    def test_source_pin_mismatch_prevents_all_cluster_write_and_publication(self):
        self.payload["expected_image"] = REPOSITORY + ":other@sha256:" + "d" * 64
        with self.assertRaisesRegex(ValueError, "desired image changed"):
            self.execute()
        self.assert_failed_before_publication()
        self.assertEqual(self.commands, [])

    def test_live_helmrelease_pin_mismatch_prevents_publication(self):
        selected_images(self.live_hr)[0]["tag"] = "other@sha256:" + "d" * 64
        with self.assertRaisesRegex(ValueError, "live HelmRelease image"):
            self.execute()
        self.assert_failed_before_publication()

    def test_second_runtime_container_expected_pin_mismatch_prevents_publication(self):
        self.live_deployment["spec"]["template"]["spec"]["containers"][1]["image"] = REPOSITORY + "@sha256:" + "d" * 64
        with self.assertRaisesRegex(ValueError, "live image"):
            self.execute()
        self.assert_failed_before_publication()

    def test_init_expected_pin_mismatch_prevents_publication(self):
        self.live_deployment["spec"]["template"]["spec"]["initContainers"][1]["image"] = REPOSITORY + "@sha256:" + "d" * 64
        with self.assertRaisesRegex(ValueError, "live image"):
            self.execute()
        self.assert_failed_before_publication()

    def test_live_helmrelease_namespace_mismatch_prevents_publication(self):
        self.live_hr["metadata"]["namespace"] = "llm"
        with self.assertRaisesRegex(ValueError, "manifest identity"):
            self.execute()
        self.assert_failed_before_publication()

    def test_stale_helmrelease_observed_generation_cannot_report_success(self):
        self.final_hr["status"]["observedGeneration"] -= 1
        with self.assertRaisesRegex(ValueError, "observed generation"):
            self.execute()
        self.assertEqual(self.row["status"], "needs-inspection")

    def test_second_runtime_digest_mismatch_cannot_report_success(self):
        self.final_pod["status"]["containerStatuses"][1]["imageID"] = "containerd://sha256:" + "d" * 64
        with self.assertRaisesRegex(ValueError, "exactly one ready pod"):
            self.execute()
        self.assertEqual(self.row["status"], "needs-inspection")

    def test_init_digest_mismatch_cannot_report_success(self):
        self.final_pod["status"]["initContainerStatuses"][1]["imageID"] = "containerd://sha256:" + "d" * 64
        with self.assertRaisesRegex(ValueError, "exactly one ready pod"):
            self.execute()
        self.assertEqual(self.row["status"], "needs-inspection")


if __name__ == "__main__":
    unittest.main()
