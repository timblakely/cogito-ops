"""Owner-filtered full render: selection, JSON output, and the error path."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]

STUB = """#!/usr/bin/env python3
import sys
if "--version" in sys.argv:
    print("flate version 0.8.0")
    sys.exit(0)
print('''apiVersion: v1
kind: ConfigMap
metadata:
  name: filter-me
  namespace: llm
  labels:
    kustomize.toolkit.fluxcd.io/name: test-app
    kustomize.toolkit.fluxcd.io/namespace: llm
data:
  key: value
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: not-mine
  namespace: llm
  labels:
    kustomize.toolkit.fluxcd.io/name: other-app
    kustomize.toolkit.fluxcd.io/namespace: llm
data:
  key: other
''')
"""


PASS_STUB = """#!/usr/bin/env python3
import sys
sys.stderr.write("ARGS=" + " ".join(sys.argv[1:]) + "\\n")
if "--version" in sys.argv:
    print("flate version 0.8.0")
    sys.exit(0)
print('''apiVersion: v1
kind: ConfigMap
metadata:
  name: filter-me
  namespace: llm
  labels:
    kustomize.toolkit.fluxcd.io/name: test-app
    kustomize.toolkit.fluxcd.io/namespace: llm
''')
"""


class RenderKsPassthroughTests(unittest.TestCase):
    def test_skip_kinds_flag_reaches_native_flate(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "flate"
            binary.write_text(PASS_STUB)
            binary.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith("FLATE_")}
            env["FLATE_BIN"] = str(binary)
            result = subprocess.run(
                [str(ROOT / "scripts/flate.sh"), "build", "ks", "test-app", "-n", "llm", "--skip-kinds", "ConfigMap"],
                cwd=tmp, env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0)
            self.assertIn("--skip-kinds ConfigMap", result.stderr)


class RenderKsTests(unittest.TestCase):
    def run_build(self, name, namespace, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "flate"
            binary.write_text(STUB)
            binary.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith("FLATE_")}
            env["FLATE_BIN"] = str(binary)
            return subprocess.run(
                [str(ROOT / "scripts/flate.sh"), "build", "ks", name, "-n", namespace, *extra],
                cwd=tmp,  # foreign cwd must not affect root recognition
                env=env, capture_output=True, text=True,
            )

    def test_filters_to_named_owner(self):
        result = self.run_build("test-app", "llm")
        self.assertEqual(result.returncode, 0)
        docs = list(yaml.safe_load_all(result.stdout))
        self.assertEqual([doc["metadata"]["name"] for doc in docs], ["filter-me"])

    def test_json_output_is_valid(self):
        result = self.run_build("test-app", "llm", "-o", "json")
        self.assertEqual(result.returncode, 0)
        docs = json.loads(result.stdout)
        self.assertEqual([doc["metadata"]["name"] for doc in docs], ["filter-me"])

    def test_unknown_name_fails_with_message(self):
        result = self.run_build("bogus", "llm")
        self.assertEqual(result.returncode, 1)
        self.assertIn("No rendered objects owned by Kustomization llm/bogus", result.stderr)

    def test_other_namespace_is_not_selected(self):
        result = self.run_build("test-app", "network")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("filter-me", result.stdout)


if __name__ == "__main__":
    unittest.main()


HR_STUB = """#!/usr/bin/env python3
import sys
if "--version" in sys.argv:
    print("flate version 0.8.0")
    sys.exit(0)
print('''apiVersion: v1
kind: Deployment
metadata:
  name: mine-deployment
  namespace: llm
  labels:
    helm.sh/chart: app-template-4.6.0
    helm.toolkit.fluxcd.io/name: opencode
    helm.toolkit.fluxcd.io/namespace: llm
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: not-mine-configmap
  namespace: llm
  labels:
    helm.sh/chart: app-template-4.6.0
    helm.toolkit.fluxcd.io/name: cilium
    helm.toolkit.fluxcd.io/namespace: llm
''')
"""


class RenderHrTests(unittest.TestCase):
    def run_build(self, name, namespace, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "flate"
            binary.write_text(HR_STUB)
            binary.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith("FLATE_")}
            env["FLATE_BIN"] = str(binary)
            return subprocess.run(
                [str(ROOT / "scripts/flate.sh"), "build", "hr", name, "-n", namespace, *extra],
                cwd=tmp,
                env=env, capture_output=True, text=True,
            )

    def test_filters_to_named_owner(self):
        result = self.run_build("opencode", "llm")
        self.assertEqual(result.returncode, 0)
        docs = list(yaml.safe_load_all(result.stdout))
        self.assertEqual([doc["metadata"]["name"] for doc in docs], ["mine-deployment"])

    def test_json_output_is_valid(self):
        result = self.run_build("opencode", "llm", "-o", "json")
        self.assertEqual(result.returncode, 0)
        docs = json.loads(result.stdout)
        self.assertEqual([doc["metadata"]["name"] for doc in docs], ["mine-deployment"])

    def test_unknown_name_fails_with_message(self):
        result = self.run_build("bogus", "llm")
        self.assertEqual(result.returncode, 1)
        self.assertIn("No rendered objects owned by HelmRelease llm/bogus", result.stderr)

    def test_other_namespace_is_not_selected(self):
        result = self.run_build("opencode", "network")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("mine-deployment", result.stdout)


HR_TWO_NAMESPACE_STUB = """#!/usr/bin/env python3
import sys
if "--version" in sys.argv:
    print("flate version 0.8.0")
    sys.exit(0)
print('''apiVersion: v1
kind: Deployment
metadata:
  name: mine-deployment
  namespace: llm
  labels:
    helm.sh/chart: app-template-4.6.0
    helm.toolkit.fluxcd.io/name: opencode
    helm.toolkit.fluxcd.io/namespace: llm
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: network-configmap
  namespace: network
  labels:
    helm.sh/chart: b-1.0.0
    helm.toolkit.fluxcd.io/name: other-release
    helm.toolkit.fluxcd.io/namespace: network
''')
"""

HR_EMPTY_STUB = """#!/usr/bin/env python3
import sys
if "--version" in sys.argv:
    print("flate version 0.8.0")
    sys.exit(0)
print('''apiVersion: v1
kind: ConfigMap
metadata:
  name: not-chart
  namespace: llm
  labels:
    kustomize.toolkit.fluxcd.io/name: test-app
    kustomize.toolkit.fluxcd.io/namespace: llm
''')
"""


class RenderHrUnscopedTests(unittest.TestCase):
    def run_build(self, stub, *args):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "flate"
            binary.write_text(stub)
            binary.chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith("FLATE_")}
            env["FLATE_BIN"] = str(binary)
            return subprocess.run(
                [str(ROOT / "scripts/flate.sh"), "build", "hr", *args],
                cwd=tmp, env=env, capture_output=True, text=True,
            )

    def test_unscoped_hr_renders_all_chart_outputs(self):
        result = self.run_build(HR_STUB)
        self.assertEqual(result.returncode, 0)
        docs = list(yaml.safe_load_all(result.stdout))
        self.assertEqual(sorted(doc["metadata"]["name"] for doc in docs), ["mine-deployment", "not-mine-configmap"])

    def test_unscoped_hr_namespace_filters_outputs(self):
        result = self.run_build(HR_TWO_NAMESPACE_STUB, "-n", "network")
        self.assertEqual(result.returncode, 0)
        docs = list(yaml.safe_load_all(result.stdout))
        self.assertEqual([doc["metadata"]["name"] for doc in docs], ["network-configmap"])

    def test_named_hr_requires_namespace(self):
        result = self.run_build(HR_STUB, "opencode")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--namespace is required for a named HelmRelease", result.stderr)

    def test_unscoped_hr_empty_selection_fails_loudly(self):
        result = self.run_build(HR_EMPTY_STUB)
        self.assertEqual(result.returncode, 1)
        self.assertIn("No chart-produced objects", result.stderr)

    def test_unscoped_hr_json_output_is_valid(self):
        result = self.run_build(HR_STUB, "-o", "json")
        self.assertEqual(result.returncode, 0)
        docs = json.loads(result.stdout)
        self.assertEqual(sorted(doc["metadata"]["name"] for doc in docs), ["mine-deployment", "not-mine-configmap"])
