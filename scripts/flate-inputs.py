#!/usr/bin/env python3
"""Build reference-only cluster-settings inputs from public topology and dummy values."""

import copy
from pathlib import Path
import sys

import yaml


def inputs(root: Path):
    public = yaml.safe_load((root / "kubernetes/flux/meta/cluster-settings.yaml").read_text())
    template = public["spec"]["externalSecretSpec"]["target"]["template"]["data"]
    synthetic = yaml.safe_load((root / "kubernetes/validation/flate-inputs.yaml").read_text())
    values = {key: str(value) for key, value in template.items() if "{{" not in str(value)}
    values.update({key: str(value) for key, value in synthetic.items()})
    missing = set(template) - values.keys()
    if missing:
        raise ValueError(f"Provide offline values for templated settings: {sorted(missing)}")

    namespaces = {"flux-system"}
    for path in sorted((root / "kubernetes/flux/cluster").glob("*.yaml")):
        for obj in yaml.safe_load_all(path.read_text()):
            if not isinstance(obj, dict) or not obj.get("apiVersion", "").startswith("kustomize.toolkit.fluxcd.io/"):
                continue
            namespaces.add(obj["metadata"].get("namespace", "flux-system"))
            if target := obj.get("spec", {}).get("targetNamespace"):
                namespaces.add(target)
    docs = [
        {"apiVersion": "v1", "kind": "Secret",
         "metadata": {"name": "cluster-settings", "namespace": namespace},
         "stringData": copy.deepcopy(values)}
        for namespace in sorted(namespaces)
    ]
    return docs, values["KUBE_VERSION"].removeprefix("v")


def main():
    root, output, version = map(Path, sys.argv[1:])
    docs, kube_version = inputs(root)
    output.write_text(yaml.safe_dump_all(docs, explicit_start=True, sort_keys=False))
    version.write_text(kube_version)


if __name__ == "__main__":
    main()
