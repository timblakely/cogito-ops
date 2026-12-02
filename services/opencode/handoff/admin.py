#!/usr/bin/env python3
import base64
import fcntl
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time
import urllib.error
import urllib.request

import yaml

from broker import validate


def api(path, body=None):
    token = Path("/var/run/secrets/handoff-admin/admin").read_text().strip()
    req = urllib.request.Request("http://opencode-handoff.llm.svc.cluster.local:8080" + path,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def run(command, cwd, log, timeout=120):
    log.write("$ " + " ".join(command) + "\n")
    log.flush()
    process = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, timeout=timeout, env=dict(os.environ, KUBECONFIG="/etc/opencode/kube/config"))
    log.write(process.stdout)
    log.flush()
    if process.returncode:
        raise RuntimeError(f"{command[0]} exited {process.returncode}; see durable admin log")
    return process.stdout.strip()


def verify_registry(image):
    host, repository = image.split("/", 1)
    name, digest = repository.split("@")
    auth = json.loads(Path("/var/run/secrets/handoff-registry/.dockerconfigjson").read_text())["auths"][host]["auth"]
    req = urllib.request.Request(f"https://{host}/v2/{name}/manifests/{digest}", method="HEAD",
                                 headers={"Authorization": "Basic " + auth,
                                          "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.index.v1+json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        if response.headers.get("Docker-Content-Digest") != digest:
            raise ValueError("registry digest readback did not match requested image")


def image_identity(image):
    if not isinstance(image, str) or image.count("@") != 1:
        raise ValueError("expected a digest-pinned image")
    reference, digest = image.split("@")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("expected a SHA256 image digest")
    repository = reference[:reference.rfind(":")] if reference.rfind(":") > reference.rfind("/") else reference
    if not re.fullmatch(r"[a-z0-9][a-z0-9./:_-]*", repository):
        raise ValueError("invalid image repository")
    return repository, digest


def helm_image_paths(target):
    controller = target["controller"]
    paths = {}
    for group, field in (("containers", "image_containers"), ("initContainers", "image_init_containers")):
        names = target.get(field, [])
        if not isinstance(names, list) or len(set(names)) != len(names) or not all(isinstance(n, str) and n for n in names):
            raise ValueError("invalid authorized HelmRelease image paths")
        for name in names:
            paths[(group, name)] = ("spec", "values", "controllers", controller, group, name, "image")
    if not target.get("image_containers"):
        raise ValueError("HelmRelease must authorize runtime image paths")
    return paths


def path_value(resource, path):
    for key in path:
        resource = resource[key]
    return resource


def helm_images(resource, target):
    images = {}
    for key, path in helm_image_paths(target).items():
        value = path_value(resource, path)
        if not isinstance(value, dict) or not isinstance(value.get("repository"), str) or not isinstance(value.get("tag"), str):
            raise ValueError("authorized HelmRelease image must have repository and tag")
        reference = value["repository"] + ":" + value["tag"]
        if image_identity(reference)[0] != value["repository"]:
            raise ValueError("HelmRelease image repository contains a tag")
        images[key] = reference
    if len(set(images.values())) != 1:
        raise ValueError("authorized HelmRelease image paths diverged")
    return images


def semantic_changes(before, after, path=()):
    if type(before) is not type(after):
        return {path}
    if isinstance(before, dict):
        if before.keys() != after.keys():
            return {path}
        return set().union(*(semantic_changes(before[k], after[k], path + (k,)) for k in before))
    if isinstance(before, list):
        if len(before) != len(after):
            return {path}
        return set().union(*(semantic_changes(a, b, path + (i,)) for i, (a, b) in enumerate(zip(before, after))))
    return set() if before == after else {path}


def yaml_node(node, path):
    for key in path:
        if not isinstance(node, yaml.MappingNode):
            raise ValueError("authorized image path is not a YAML mapping")
        matches = [value for name, value in node.value if name.value == key]
        if len(matches) != 1:
            raise ValueError("authorized image path is missing or ambiguous")
        node = matches[0]
    return node


def verify_resource_identity(resource, target):
    kind = target.get("resource_kind", "Deployment")
    if kind not in ("Deployment", "HelmRelease"):
        raise ValueError("unsupported authorized resource kind")
    metadata = resource["metadata"]
    if (resource["kind"], metadata["name"], metadata.get("namespace", target["namespace"])) != (kind, target["workload"], target["namespace"]):
        raise ValueError("target manifest identity does not match trusted policy")


def update_manifest(text, target, payload):
    resource = yaml.safe_load(text)
    verify_resource_identity(resource, target)
    if target.get("resource_kind", "Deployment") == "HelmRelease":
        if any(image != payload["expected_image"] for image in helm_images(resource, target).values()):
            raise ValueError("desired image changed since request; inspect and resubmit")
        document = yaml.compose(text, Loader=yaml.SafeLoader)
        paths = helm_image_paths(target)
        nodes = [yaml_node(document, path) for path in paths.values()]
        if not all(node is nodes[0] for node in nodes):
            raise ValueError("authorized HelmRelease image paths must share one image anchor")
        repository, digest = image_identity(payload["image"])
        replacements = []
        for key, value in (("repository", repository), ("tag", "candidate-" + digest[7:19] + "@" + digest)):
            node = yaml_node(nodes[0], (key,))
            if not isinstance(node, yaml.ScalarNode) or node.tag != "tag:yaml.org,2002:str":
                raise ValueError("image repository and tag must be YAML strings")
            if node.style == '"':
                value = json.dumps(value)
            elif node.style == "'":
                value = "'" + value.replace("'", "''") + "'"
            elif node.style is not None:
                raise ValueError("image repository and tag must be inline scalars")
            replacements.append((node.start_mark.index, node.end_mark.index, value))
        updated = text
        for start, end, value in sorted(replacements, reverse=True):
            updated = updated[:start] + value + updated[end:]
        allowed = {path + (field,) for path in paths.values() for field in ("repository", "tag")}
        result = yaml.safe_load(updated)
        if any(image_identity(image) != image_identity(payload["image"]) for image in helm_images(result, target).values()):
            raise ValueError("updated HelmRelease image identity does not match request")
    else:
        containers = resource["spec"]["template"]["spec"]["containers"]
        if len(containers) != 1 or containers[0]["image"] != payload["expected_image"]:
            raise ValueError("desired image changed since request; submit a new request after inspection")
        if text.count(payload["expected_image"]) != 1:
            raise ValueError("expected one unambiguous image replacement")
        updated = text.replace(payload["expected_image"], payload["image"])
        allowed = {("spec", "template", "spec", "containers", 0, "image")}
        result = yaml.safe_load(updated)
    if not semantic_changes(resource, result).issubset(allowed):
        raise ValueError("manifest has semantic changes outside authorized image paths")
    return updated


def deployment_images(resource, target):
    spec = resource["spec"]["template"]["spec"]
    if target.get("resource_kind", "Deployment") != "HelmRelease":
        if len(spec["containers"]) != 1:
            raise ValueError("expected exactly one deployment container")
        return {("containers", spec["containers"][0].get("name", "preview")): spec["containers"][0]["image"]}
    images = {}
    for group, name in helm_image_paths(target):
        matches = [container for container in spec.get(group, []) if container.get("name") == name]
        if len(matches) != 1:
            raise ValueError("authorized deployment container is missing or ambiguous")
        images[(group, name)] = matches[0]["image"]
    return images


def verify_pod_images(pod, target, image):
    images = deployment_images({"spec": {"template": {"spec": pod["spec"]}}}, target)
    status = pod.get("status", {})
    strict = target.get("resource_kind", "Deployment") == "HelmRelease"
    image_ids = {}
    for (group, name), actual in images.items():
        if image_identity(actual) != image_identity(image):
            raise ValueError("pod container image does not match requested identity")
        field = "containerStatuses" if group == "containers" else "initContainerStatuses"
        statuses = status.get(field, [])
        matches = [entry for entry in statuses if entry.get("name") == name] if strict else statuses
        if len(matches) != 1:
            raise ValueError("authorized pod container status is missing or ambiguous")
        entry = matches[0]
        if group == "initContainers":
            if entry.get("state", {}).get("terminated", {}).get("exitCode") != 0:
                raise ValueError("authorized init container did not complete successfully")
        elif not entry.get("ready") or (strict and "running" not in entry.get("state", {})):
            raise ValueError("authorized runtime container is not ready and running")
        image_id = entry.get("imageID", "")
        if not image_id.endswith(image_identity(image)[1]):
            raise ValueError("running image ID does not match requested digest")
        image_ids[group + "/" + name] = image_id
    return image_ids


def verify_helm_ready(resource, target, image):
    verify_resource_identity(resource, target)
    if any(image_identity(actual) != image_identity(image) for actual in helm_images(resource, target).values()):
        raise ValueError("live HelmRelease image does not match requested identity")
    generation = resource["metadata"].get("generation")
    status = resource.get("status", {})
    if generation is None or status.get("observedGeneration") != generation or not any(
            c.get("type") == "Ready" and c.get("status") == "True" and c.get("observedGeneration", generation) == generation
            for c in status.get("conditions", [])):
        raise ValueError("HelmRelease is not Ready at its current observed generation")


def smoke_auth(target, workspace):
    if not target.get("smoke_auth_secret"):
        return None
    if target["namespace"] != "coding":
        raise ValueError("smoke authentication must use a policy-named coding Secret")
    process = subprocess.run(["kubectl", "get", "secret", target["smoke_auth_secret"], "-n", "coding", "-o", "json"],
                             cwd=workspace, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=30,
                             env=dict(os.environ, KUBECONFIG="/etc/opencode/kube/config"))
    if process.returncode:
        raise RuntimeError("could not read policy-named smoke authentication Secret")
    try:
        secret = json.loads(process.stdout)["data"][target["smoke_auth_key"]]
        password = base64.b64decode(secret, validate=True).decode()
        username = target.get("smoke_auth_username", "opencode")
        if not password or ":" in username:
            raise ValueError("invalid smoke authentication")
        authorization = base64.b64encode((username + ":" + password).encode()).decode()
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise ValueError("invalid configured smoke authentication") from None
    return {"Authorization": "Basic " + authorization}


def prepare_workspace(workspace, log):
    if workspace.exists() or workspace.is_symlink():
        raise ValueError("request workspace already exists; inspect before retrying")
    workspace.parent.mkdir(parents=True, exist_ok=True)
    run(["jj", "git", "clone", "--colocate", "https://github.com/timblakely/cogito-ops.git", str(workspace)],
        workspace.parent, log, timeout=600)
    run(["jj", "git", "fetch", "--remote", "origin"], workspace, log)
    original = run(["jj", "log", "--no-graph", "-r", "main@origin", "-T", "commit_id"], workspace, log)
    run(["jj", "new", original], workspace, log)
    return original


def publish(workspace, original, revision, payload, target, log):
    run(["jj", "git", "fetch", "--remote", "origin"], workspace, log)
    if run(["jj", "log", "--no-graph", "-r", "main@origin", "-T", "commit_id"], workspace, log) != original:
        raise ValueError("deployment branch moved during validation; inspect and resubmit")
    if validate(payload, json.loads(Path(__file__).with_name("policy.json").read_text())) != target:
        raise ValueError("authorization changed during validation")
    run(["jj", "bookmark", "set", "main", "-r", revision], workspace, log)
    run(["jj", "git", "push", "--remote", "origin", "--bookmark", "main"], workspace, log)


def forwarded_port(process, log, timeout=30, remote_port=8080):
    deadline = time.monotonic() + timeout
    output = b""
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while time.monotonic() < deadline:
            if not selector.select(max(0, deadline - time.monotonic())):
                break
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                raise RuntimeError("port-forward exited before opening its loopback listener")
            log.write(chunk.decode(errors="replace"))
            log.flush()
            output += chunk
            if len(output) > 65536:
                raise ValueError("port-forward startup output exceeded limit")
            match = re.search(rb"(?m)^Forwarding from 127\.0\.0\.1:([0-9]+) -> " + str(remote_port).encode() + rb"\r?$", output)
            if match and 0 < int(match[1]) < 65536:
                return int(match[1])
    raise TimeoutError("port-forward did not open its loopback listener")


class RejectRedirects(urllib.request.HTTPRedirectHandler):
    handler_order = 100

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "HTTP smoke redirects are forbidden", headers, fp)


def probe_http(port, path, log, headers=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), RejectRedirects())
    url = f"http://127.0.0.1:{port}" + path
    try:
        response = opener.open(urllib.request.Request(url, headers=headers) if headers else url, timeout=10)
    except urllib.error.HTTPError as error:
        error.close()
        raise
    with response:
        if not 200 <= response.status < 300:
            raise ValueError("HTTP smoke check did not return a 2xx response")
        body = response.read(65537)
        if len(body) > 65536:
            raise ValueError("HTTP smoke response exceeded 65536 bytes")
        if path == "/api/info":
            info = json.loads(body)
            if not isinstance(info, dict) or not isinstance(info.get("version"), str) or not info["version"] or info.get("healthy", True) is not True or info.get("ready", True) is not True:
                raise ValueError("OpenCode info response is not healthy")
        log.write(f"HTTP smoke status={response.status} bytes={len(body)}\n")
        log.flush()


def smoke_check(namespace, pod, path, workspace, log, remote_port=8080, headers=None):
    if not isinstance(remote_port, int) or not 0 < remote_port < 65536:
        raise ValueError("invalid configured smoke port")
    command = ["kubectl", "port-forward", "--address=127.0.0.1", "-n", namespace, "pod/" + pod, ":" + str(remote_port)]
    log.write("$ " + " ".join(command) + "\n")
    log.flush()
    process = subprocess.Popen(command, cwd=workspace, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               env=dict(os.environ, KUBECONFIG="/etc/opencode/kube/config"))
    try:
        port = forwarded_port(process, log) if remote_port == 8080 else forwarded_port(process, log, remote_port=remote_port)
        if headers:
            probe_http(port, path, log, headers=headers)
        else:
            probe_http(port, path, log)
    finally:
        try:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        finally:
            process.stdout.close()


def execute(id):
    if not re.fullmatch(r"[a-f0-9]{64}", id):
        raise ValueError("invalid request ID")
    row = api("/admin/requests/" + id)
    if row["status"] not in ("dispatching", "dispatched"):
        raise ValueError("request is not claimable; inspect its recorded outcome before retrying")
    payload = row["payload"]
    try:
        target = validate(payload, json.loads(Path(__file__).with_name("policy.json").read_text()))
    except (ValueError, KeyError, TypeError, OSError) as error:
        api("/admin/requests/" + id, {"expected": row["status"], "status": "needs-inspection",
                                      "result": {"error": str(error)}})
        raise
    workspace = Path("/workspace/worktrees/rollout-" + id)
    logs = Path("/workspace/handoff-results")
    logs.mkdir(exist_ok=True)
    with (logs / (payload["target"] + ".lock")).open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        api("/admin/requests/" + id, {"expected": row["status"], "status": "running"})
        try:
            with (logs / (id + ".log")).open("a") as log:
                verify_registry(payload["image"])
                original = prepare_workspace(workspace, log)
                file = workspace / target["manifest"]
                updated = update_manifest(file.read_text(), target, payload)
                helm = target.get("resource_kind", "Deployment") == "HelmRelease"
                if helm:
                    live_hr = json.loads(run(["kubectl", "get", "helmrelease", target["workload"], "-n", target["namespace"], "-o", "json"], workspace, log))
                    verify_resource_identity(live_hr, target)
                    if any(image != payload["expected_image"] for image in helm_images(live_hr, target).values()):
                        raise ValueError("live HelmRelease image does not match expected image")
                live = json.loads(run(["kubectl", "get", "deployment", target["workload"], "-n", target["namespace"], "-o", "json"], workspace, log))
                if any(image != payload["expected_image"] for image in deployment_images(live, target).values()):
                    raise ValueError("live image does not match expected image")
                file.write_text(updated)
                run(["scripts/flate.sh", "test"], workspace, log, timeout=900)
                if helm:
                    rendered = run(["flux", "build", "kustomization", target["kustomization"], "-n", target["namespace"], "--path", target["render_path"], "--strict-substitute"], workspace, log)
                else:
                    rendered = run(["kustomize", "build", target["render_path"], "--load-restrictor=LoadRestrictionsNone"], workspace, log)
                manifest = logs / (id + ".yaml")
                manifest.write_text(rendered + "\n")
                run(["kubectl", "apply", "--dry-run=server", "-f", str(manifest)], workspace, log)
                diff = subprocess.run(["kubectl", "diff", "-f", str(manifest)], cwd=workspace, stdout=log, stderr=log,
                                      env=dict(os.environ, KUBECONFIG="/etc/opencode/kube/config"), timeout=120)
                if diff.returncode not in (0, 1):
                    raise ValueError("server-side diff failed")
                changed = run(["jj", "diff", "--name-only"], workspace, log).splitlines()
                if changed != [target["manifest"]]:
                    raise ValueError("workspace contains changes outside the authorized image manifest")
                run(["jj", "describe", "-m", "vibe(" + payload["target"] + "): deploy candidate " + payload["image"].split("sha256:")[1][:12]], workspace, log)
                revision = run(["jj", "log", "--no-graph", "-r", "@", "-T", "commit_id"], workspace, log)
                publish(workspace, original, revision, payload, target, log)
                run(["flux", "reconcile", "kustomization", target["kustomization"], "-n", target["namespace"], "--with-source"], workspace, log, timeout=600)
                run(["kubectl", "rollout", "status", "deployment/" + target["workload"], "-n", target["namespace"], "--timeout=300s"], workspace, log, timeout=330)
                ks = json.loads(run(["kubectl", "get", "kustomization", target["kustomization"], "-n", target["namespace"], "-o", "json"], workspace, log))
                if not ks["status"]["lastAppliedRevision"].endswith(revision) or not any(c["type"] == "Ready" and c["status"] == "True" for c in ks["status"]["conditions"]):
                    raise ValueError("Flux has not applied the exact published revision")
                if helm:
                    live_hr = json.loads(run(["kubectl", "get", "helmrelease", target["workload"], "-n", target["namespace"], "-o", "json"], workspace, log))
                    verify_helm_ready(live_hr, target, payload["image"])
                    live = json.loads(run(["kubectl", "get", "deployment", target["workload"], "-n", target["namespace"], "-o", "json"], workspace, log))
                    if any(image_identity(image) != image_identity(payload["image"]) for image in deployment_images(live, target).values()):
                        raise ValueError("live deployment has not adopted requested image identity")
                pods = json.loads(run(["kubectl", "get", "pods", "-n", target["namespace"], "-l", "app.kubernetes.io/name=" + target["workload"], "-o", "json"], workspace, log))
                ready = []
                for pod in pods["items"]:
                    if pod["metadata"].get("deletionTimestamp"):
                        continue
                    try:
                        image_ids = verify_pod_images(pod, target, payload["image"])
                    except (ValueError, KeyError, TypeError):
                        continue
                    ready.append((pod, image_ids))
                if len(ready) != 1:
                    raise ValueError("expected exactly one ready pod on requested image")
                pod, image_ids = ready[0]
                if target.get("smoke_path"):
                    if helm or target.get("smoke_auth_secret") or target.get("smoke_port"):
                        smoke_check(target["namespace"], pod["metadata"]["name"], target["smoke_path"], workspace, log,
                                    remote_port=target.get("smoke_port", 8080), headers=smoke_auth(target, workspace))
                    else:
                        smoke_check(target["namespace"], pod["metadata"]["name"], target["smoke_path"], workspace, log)
                result = {"revision": revision, "image": payload["image"], "image_id": next(iter(image_ids.values())), "image_ids": image_ids,
                          "log": str(logs / (id + ".log")), "health": "Ready; smoke check passed"}
                api("/admin/requests/" + id, {"expected": "running", "status": "succeeded", "result": result})
        except Exception as error:
            api("/admin/requests/" + id, {"expected": "running", "status": "needs-inspection", "result": {"error": str(error), "log": str(logs / (id + ".log"))}})
            raise


if __name__ == "__main__":
    execute(sys.argv[1])
