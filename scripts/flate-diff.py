#!/usr/bin/env python3
"""Diff two complete Flate renders; do not prune component-generated dependencies."""

import argparse
import difflib
import json
from pathlib import Path
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STRIP = ("helm.sh/chart", "checksum/config", "app.kubernetes.io/version", "chart")
# Chart-output provenance labels, detected before normalization strips the older
# Helm-style keys for comparison: helm.toolkit.fluxcd.io/name marks chart output
# from the HelmRelease reconciliation, helm.sh/chart and the bare chart key mark
# older Helm-style chart output.
CHART_LABEL_KEYS = ("helm.toolkit.fluxcd.io/name", "helm.sh/chart", "chart")


def strip_docs(docs, strip):
    for doc in docs:
        metadata = doc.get("metadata", {})
        for field in ("labels", "annotations"):
            entries = metadata.get(field) or {}
            for key in list(entries):
                if any(key == pattern or (pattern.endswith("/") and key.startswith(pattern)) for pattern in strip):
                    del entries[key]
            if field in metadata and not entries:
                del metadata[field]
    # Include canonical content as a tie-breaker: duplicate identities from separate
    # producers must not be silently discarded by a dictionary keyed on name.
    docs.sort(key=lambda d: (d.get("apiVersion", ""), d.get("kind", ""),
                            d.get("metadata", {}).get("namespace", ""),
                            d.get("metadata", {}).get("name", ""), json.dumps(d, sort_keys=True)))
    return docs


def chart_output_docs(docs):
    kept = []
    for doc in docs:
        if not doc:
            continue
        labels = doc.get("metadata", {}).get("labels") or {}
        if any(key in labels for key in CHART_LABEL_KEYS):
            kept.append(doc)
    return kept


def normalize(docs, strip):
    return yaml.safe_dump_all(strip_docs(docs, strip), explicit_start=True, sort_keys=True).splitlines(keepends=True)


def render_side(args, path):
    """Render one side and return its normalized output, or an exit code."""
    command = [str(ROOT / "scripts/flate.sh"), "build", "all" if args.kind == "hr" else args.kind,
               "--path", str(path), *args.extra]
    result = subprocess.run(command, cwd=path, stdout=subprocess.PIPE, text=True)
    if result.returncode:
        return None, result.returncode
    docs = [doc for doc in yaml.safe_load_all(result.stdout) if doc]
    if args.kind == "hr":
        # Flate 0.8.0's `build hr` discovers HelmReleases only through static
        # forward references and misses this tree's HelmReleases nested inside
        # Kustomizations, so render the full tree and keep chart-produced objects.
        docs = chart_output_docs(docs)
    return normalize(docs, args.strip_attr if args.strip_attr is not None else DEFAULT_STRIP), 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("ks", "hr"))
    parser.add_argument("-p", "--path", type=Path, default=ROOT / "kubernetes/flux")
    parser.add_argument("-P", "--path-orig", type=Path, required=True)
    parser.add_argument("--strip-attr", action="append")
    parser.add_argument("-o", "--output", choices=("diff",), default="diff")
    args, extra = parser.parse_known_args()
    args.extra = extra
    if any(arg in ("-n", "--namespace", "--base") or arg.startswith(("--namespace=", "--base=")) for arg in extra):
        parser.error("Use full-tree rendering and --path-orig for repository diffs")
    renders = []
    for path in (args.path_orig, args.path):
        path = path.resolve(strict=True)
        normalized, status = render_side(args, path)
        if status:
            return status
        renders.append(normalized)
    sys.stdout.writelines(difflib.unified_diff(*renders, fromfile=f"baseline/{args.kind}", tofile=f"current/{args.kind}", n=6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
