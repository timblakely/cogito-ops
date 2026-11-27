#!/usr/bin/env python3
"""Select an owner's objects after Flate has rendered its complete dependency graph."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART_LABEL_KEYS = ("helm.toolkit.fluxcd.io/name", "helm.sh/chart", "chart")


def is_chart_output_doc(doc):
    labels = doc.get("metadata", {}).get("labels") or {}
    return any(key in labels for key in CHART_LABEL_KEYS)


def select_ks(documents, name, namespace):
    return [doc for doc in documents if doc and
            doc.get("metadata", {}).get("labels", {}).get("kustomize.toolkit.fluxcd.io/name") == name and
            doc.get("metadata", {}).get("labels", {}).get("kustomize.toolkit.fluxcd.io/namespace") == namespace]


def select_hr(documents, name, namespace):
    return [doc for doc in documents if doc and
            doc.get("metadata", {}).get("labels", {}).get("helm.toolkit.fluxcd.io/name") == name and
            doc.get("metadata", {}).get("labels", {}).get("helm.toolkit.fluxcd.io/namespace") == namespace]


def namespace_matches(doc, namespace):
    metadata = doc.get("metadata", {})
    return metadata.get("namespace") == namespace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=("ks", "hr"), required=True)
    parser.add_argument("name", nargs="?")
    parser.add_argument("-n", "--namespace")
    parser.add_argument("-o", "--output", choices=("yaml", "json"), default="yaml")
    args, extra = parser.parse_known_args()

    if args.kind == "ks" and not args.name:
        parser.error("NAME is required for a name-scoped Kustomization build")
    if args.name and not args.namespace:
        subject = "Kustomization" if args.kind == "ks" else "HelmRelease"
        parser.error(f"--namespace is required for a named {subject}")

    build_kind = "all" if args.kind == "hr" else "ks"
    result = subprocess.run([str(ROOT / "scripts/flate.sh"), "build", build_kind, *extra], stdout=subprocess.PIPE, text=True)
    if result.returncode:
        return result.returncode
    docs = list(yaml.safe_load_all(result.stdout))
    if args.kind == "hr":
        # Flate 0.8.0's `build hr` discovers HelmReleases only through static
        # forward references and misses this tree's HelmReleases nested inside
        # Kustomizations, so render the full tree and keep chart-produced objects.
        # The chart label is deliberately NOT provenance-filtered here: flate
        # omits the helm.toolkit.fluxcd.io/name label from chart-produced hooks
        # (cert-manager startupapicheck, kube-prometheus-stack admission,
        # node-feature-discovery prune, envoy-gateway certgen, openebs
        # pre-upgrade-hook, spegel cleanup), and those docs are the only
        # chart-labeled objects in the render, so the filter cannot add
        # authored static resources either.
        docs = [doc for doc in docs if doc and is_chart_output_doc(doc)]
        if args.name:
            # Named selection follows the HelmRelease's flux ownership labels.
            selected = select_hr(docs, args.name, args.namespace)
        elif args.namespace:
            selected = [doc for doc in docs if namespace_matches(doc, args.namespace)]
        else:
            selected = docs
    else:
        selected = select_ks(docs, args.name, args.namespace)

    if not selected:
        if args.kind == "hr":
            if args.name:
                print(f"No rendered objects owned by HelmRelease {args.namespace}/{args.name}", file=sys.stderr)
            elif args.namespace:
                print(f"No chart-produced objects in namespace {args.namespace}", file=sys.stderr)
            else:
                print("No chart-produced objects found in the rendered tree", file=sys.stderr)
        else:
            print(f"No rendered objects owned by Kustomization {args.namespace}/{args.name}", file=sys.stderr)
        return 1
    if args.output == "json":
        print(json.dumps(selected, indent=2))
    else:
        yaml.safe_dump_all(selected, sys.stdout, explicit_start=True, sort_keys=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
