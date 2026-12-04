#!/usr/bin/env python3
"""Print the temporary runtime objects while llmkube is unavailable; apply separately."""

import argparse
import copy
import json
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--kubeconfig")
parser.add_argument("--kubectl", default="kubectl")
options = parser.parse_args()
command = [options.kubectl]
if options.kubeconfig:
    command.extend(["--kubeconfig", options.kubeconfig])


def get(kind, name):
    return json.loads(subprocess.check_output(
        command + ["-n", "llm", "get", kind, name, "-o", "json"], text=True
    ))


target = get("inferenceservice", "radiance-hy4flash")
cfg = target["spec"]
assert not cfg["suspend"], "Publish the Hy4 enablement before materializing its runtime"
original = get("deployment", "radiance")
assert original["spec"]["replicas"] == 0, "Suspend and scale down original Radiance first"

name = target["metadata"]["name"]
owner = [{"apiVersion": target["apiVersion"], "kind": target["kind"],
          "name": name, "uid": target["metadata"]["uid"], "controller": True,
          "blockOwnerDeletion": True}]
labels = {"app": name, "inference.llmkube.dev/service": name}
metadata = {"name": name, "namespace": "llm", "labels": labels,
            "ownerReferences": owner}
deployment = {"apiVersion": "apps/v1", "kind": "Deployment",
              "metadata": metadata, "spec": copy.deepcopy(original["spec"])}
spec = deployment["spec"]
spec["replicas"] = cfg["replicas"]
spec["strategy"] = {"type": "Recreate"}
spec["selector"] = {"matchLabels": labels}
pod = spec["template"]
pod["metadata"]["labels"] = dict(labels, **{
    "inference.llmkube.dev/model": cfg["modelRef"],
    "inference.llmkube.dev/runtime": cfg["runtime"],
})
ps = pod["spec"]
ps["nodeSelector"] = cfg["nodeSelector"]
ps["imagePullSecrets"] = cfg["imagePullSecrets"]
ps["volumes"] = cfg["extraVolumes"]
ps["securityContext"] = cfg["podSecurityContext"]
ps["tolerations"] = cfg["tolerations"]
container = ps["containers"][0]
for key in ("image", "command", "args", "env"):
    container[key] = cfg[key]
container["volumeMounts"] = cfg["extraVolumeMounts"]
container["securityContext"] = cfg.get("securityContext", container["securityContext"])
resources = cfg["resources"]
container["resources"] = {
    "requests": {"cpu": resources["cpu"], "memory": resources["memory"]},
    "limits": {"memory": resources["memoryLimit"], "amd.com/gpu": str(resources["gpu"])},
}
for key, probe in cfg["probeOverrides"].items():
    container[key + "Probe"] = probe
service = {"apiVersion": "v1", "kind": "Service", "metadata": metadata,
           "spec": {"type": "ClusterIP", "selector": labels,
                    "ports": [{"name": "http", "port": 8080, "targetPort": 8080}]}}
print(json.dumps({"apiVersion": "v1", "kind": "List", "items": [deployment, service]}, indent=2))
