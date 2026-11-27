"""Offline topology follows repository namespaces and fails on unknown template inputs."""

import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("flate_inputs", Path(__file__).with_name("flate-inputs.py"))
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)


class InputTests(unittest.TestCase):
    def test_public_topology_and_synthetic_domain(self):
        docs, version = fixtures.inputs(ROOT)
        namespaces = {doc["metadata"]["namespace"] for doc in docs}
        self.assertIn("llm", namespaces)
        self.assertIn("home-infra", namespaces)
        self.assertEqual(len(namespaces), len(docs))
        self.assertTrue(version.startswith("1."))
        for doc in docs:
            self.assertEqual(doc["stringData"]["DOMAIN_NAME"], "example.invalid")
            self.assertEqual(doc["stringData"]["KUBE_VERSION"], "v" + version)

    def test_new_namespace_alias_is_supplied_without_fixture_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("kubernetes/flux/meta", "kubernetes/validation"):
                shutil.copytree(ROOT / folder, root / folder)
            cluster = root / "kubernetes/flux/cluster"
            cluster.mkdir(parents=True)
            (cluster / "new.yaml").write_text(
                "apiVersion: kustomize.toolkit.fluxcd.io/v1\nkind: Kustomization\n"
                "metadata: {name: &ns new-team, namespace: flux-system}\n"
                "spec: {targetNamespace: *ns}\n"
            )
            docs, _ = fixtures.inputs(root)
            self.assertEqual({doc["metadata"]["namespace"] for doc in docs}, {"flux-system", "new-team"})


    def test_unknown_template_value_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("kubernetes/flux/meta", "kubernetes/validation"):
                shutil.copytree(ROOT / folder, root / folder)
            cluster_settings = root / "kubernetes/flux/meta/cluster-settings.yaml"
            data = yaml.safe_load(cluster_settings.read_text())
            data["spec"]["externalSecretSpec"]["target"]["template"]["data"]["MISSING_TEMPLATE"] = "{{ " + "%" + " MISSING_TEMPLATE " + "%}}"
            cluster_settings.write_text(yaml.safe_dump(data))
            with self.assertRaises(ValueError) as ctx:
                fixtures.inputs(root)
            self.assertIn("MISSING_TEMPLATE", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
