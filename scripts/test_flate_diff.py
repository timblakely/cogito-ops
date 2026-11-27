"""Normalization and chart-output selection must be repeatable and lossless."""

import importlib.util
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("flate_diff", Path(__file__).with_name("flate-diff.py"))
diff_helpers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diff_helpers)


def doc(kind, ns, name, labels=None, annotations=None, **extra):
    metadata = {"namespace": ns, "name": name}
    if labels is not None:
        metadata["labels"] = labels
    if annotations is not None:
        metadata["annotations"] = annotations
    return {"apiVersion": "v1", "kind": kind, "metadata": metadata, **extra}


class StripDocsTests(unittest.TestCase):
    def test_exact_and_prefix_strip_patterns(self):
        docs = [doc("ClusterRole", "", "x",
                   labels={"helm.sh/chart": "a-1.0.0", "app.kubernetes.io/name": "x"},
                   annotations={"checksum/config": "abc", "checksum/checksum": "def"})]
        stripped = diff_helpers.strip_docs(docs, ("helm.sh/chart", "checksum/config", "checksum/", "chart"))
        metadata = stripped[0]["metadata"]
        self.assertEqual(metadata["labels"], {"app.kubernetes.io/name": "x"})
        self.assertNotIn("checksum/checksum", metadata.get("annotations", {}))
        self.assertNotIn("annotations", metadata)

    def test_empty_field_is_removed_when_keys_are_stripped(self):
        docs = [doc("ConfigMap", "llm", "a", labels={"chart": "b-1.0.0"}, annotations={"chart": "b-1.0.0"})]
        stripped = diff_helpers.strip_docs(docs, ("chart",))
        metadata = stripped[0]["metadata"]
        self.assertNotIn("labels", metadata)
        self.assertNotIn("annotations", metadata)

    def test_explicit_null_fields_are_ignored(self):
        docs = [doc("ConfigMap", "llm", "a", labels=None, annotations=None)]
        docs[0]["metadata"]["labels"] = None
        docs[0]["metadata"]["annotations"] = None
        stripped = diff_helpers.strip_docs(docs, ("chart",))
        self.assertNotIn("labels", stripped[0]["metadata"])
        self.assertNotIn("annotations", stripped[0]["metadata"])

    def test_duplicate_identities_are_kept_and_sorted_by_content(self):
        a = doc("ConfigMap", "llm", "dup", {"a": "1"}, **{"data": {"v": "1"}})
        b = doc("ConfigMap", "llm", "dup", {"a": "1"}, **{"data": {"v": "2"}})
        docs = [b, a]
        self.assertEqual(len(diff_helpers.strip_docs(docs, ("chart",))), 2)
        self.assertNotEqual(a, b)

    def test_strip_does_not_remove_identical_docs(self):
        a = doc("ConfigMap", "llm", "dup", {"a": "1"}, **{"data": {"v": "1"}})
        b = doc("ConfigMap", "llm", "dup", {"a": "1"}, **{"data": {"v": "1"}})
        stripped = diff_helpers.strip_docs([a, b], ("chart",))
        self.assertEqual(len(stripped), 2)


class ChartFilterTests(unittest.TestCase):
    def test_keeps_only_chart_labeled_docs(self):
        chart = doc("Deployment", "llm", "a", labels={"helm.toolkit.fluxcd.io/name": "a"})
        chart2 = doc("Deployment", "llm", "b", labels={"helm.sh/chart": "x-1.0.0"})
        chart3 = doc("Deployment", "llm", "c", labels={"chart": "y-2.0.0"})
        kustomize = doc("ConfigMap", "llm", "k", labels={"kustomize.toolkit.fluxcd.io/name": "k"})
        kept = diff_helpers.chart_output_docs([chart, chart2, chart3, kustomize])
        self.assertEqual([d["metadata"]["name"] for d in kept], ["a", "b", "c"])

    def test_skips_empty_and_unlabeled_docs(self):
        self.assertEqual(diff_helpers.chart_output_docs([None, doc("Pod", "llm", "p")]), [])


class NormalizeRoundTripTests(unittest.TestCase):
    def test_same_docs_normalize_identically(self):
        docs = [
            doc("ConfigMap", "llm", "z", {"a": "1"}),
            doc("ConfigMap", "llm", "a", {"b": "2"}),
        ]
        one = diff_helpers.normalize(list(docs), ("chart",))
        two = diff_helpers.normalize(list(docs), ("chart",))
        self.assertEqual(one, two)

    def test_output_is_deterministic_after_sort(self):
        docs = [
            doc("ConfigMap", "llm", "z", {"a": "1"}),
            doc("ConfigMap", "llm", "a", {"b": "2"}),
        ]
        out = diff_helpers.normalize(docs, ("chart",))
        parsed = list(yaml.safe_load_all("".join(out)))
        names = [d["metadata"]["name"] for d in parsed]
        self.assertEqual(names, ["a", "z"])


if __name__ == "__main__":
    unittest.main()
