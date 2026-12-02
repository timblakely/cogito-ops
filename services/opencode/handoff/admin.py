#!/usr/bin/env python3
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


def forwarded_port(process, log, timeout=30):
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
            match = re.search(rb"(?m)^Forwarding from 127\.0\.0\.1:([0-9]+) -> 8080\r?$", output)
            if match and 0 < int(match[1]) < 65536:
                return int(match[1])
    raise TimeoutError("port-forward did not open its loopback listener")


class RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe_http(port, path, log):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), RejectRedirects())
    url = f"http://127.0.0.1:{port}" + path
    try:
        response = opener.open(url, timeout=10)
    except urllib.error.HTTPError as error:
        error.close()
        raise
    with response:
        if not 200 <= response.status < 300:
            raise ValueError("HTTP smoke check did not return a 2xx response")
        body = response.read(65537)
        if len(body) > 65536:
            raise ValueError("HTTP smoke response exceeded 65536 bytes")
        log.write(f"HTTP smoke status={response.status} bytes={len(body)}\n")
        log.flush()


def smoke_check(namespace, pod, path, workspace, log):
    command = ["kubectl", "port-forward", "--address=127.0.0.1", "-n", namespace, "pod/" + pod, ":8080"]
    log.write("$ " + " ".join(command) + "\n")
    log.flush()
    process = subprocess.Popen(command, cwd=workspace, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               env=dict(os.environ, KUBECONFIG="/etc/opencode/kube/config"))
    try:
        probe_http(forwarded_port(process, log), path, log)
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
                resource = yaml.safe_load(file.read_text())
                if (resource["kind"], resource["metadata"]["name"], resource["metadata"]["namespace"]) != ("Deployment", target["workload"], target["namespace"]):
                    raise ValueError("target manifest identity does not match trusted policy")
                containers = resource["spec"]["template"]["spec"]["containers"]
                if len(containers) != 1 or containers[0]["image"] != payload["expected_image"]:
                    raise ValueError("desired image changed since request; submit a new request after inspection")
                live = json.loads(run(["kubectl", "get", "deployment", target["workload"], "-n", target["namespace"], "-o", "json"], workspace, log))
                if live["spec"]["template"]["spec"]["containers"][0]["image"] != payload["expected_image"]:
                    raise ValueError("live image does not match expected image")
                text = file.read_text()
                if text.count(payload["expected_image"]) != 1:
                    raise ValueError("expected one unambiguous image replacement")
                file.write_text(text.replace(payload["expected_image"], payload["image"]))
                run(["scripts/flate.sh", "test"], workspace, log, timeout=900)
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
                run(["jj", "describe", "-m", "vibe(coding-preview): deploy candidate " + payload["image"].split("sha256:")[1][:12]], workspace, log)
                revision = run(["jj", "log", "--no-graph", "-r", "@", "-T", "commit_id"], workspace, log)
                publish(workspace, original, revision, payload, target, log)
                run(["flux", "reconcile", "kustomization", target["kustomization"], "-n", target["namespace"], "--with-source"], workspace, log, timeout=600)
                run(["kubectl", "rollout", "status", "deployment/" + target["workload"], "-n", target["namespace"], "--timeout=300s"], workspace, log, timeout=330)
                ks = json.loads(run(["kubectl", "get", "kustomization", target["kustomization"], "-n", target["namespace"], "-o", "json"], workspace, log))
                if not ks["status"]["lastAppliedRevision"].endswith(revision) or not any(c["type"] == "Ready" and c["status"] == "True" for c in ks["status"]["conditions"]):
                    raise ValueError("Flux has not applied the exact published revision")
                pods = json.loads(run(["kubectl", "get", "pods", "-n", target["namespace"], "-l", "app.kubernetes.io/name=" + target["workload"], "-o", "json"], workspace, log))
                ready = [p for p in pods["items"] if not p["metadata"].get("deletionTimestamp") and p["spec"]["containers"][0]["image"] == payload["image"] and all(c["ready"] for c in p["status"].get("containerStatuses", []))]
                if len(ready) != 1 or not ready[0]["status"].get("containerStatuses"):
                    raise ValueError("expected exactly one ready pod on requested image")
                image_id = ready[0]["status"]["containerStatuses"][0]["imageID"]
                if payload["image"].split("@")[1] not in image_id:
                    raise ValueError("running image ID does not match requested digest")
                if target.get("smoke_path"):
                    pod = ready[0]["metadata"]["name"]
                    smoke_check(target["namespace"], pod, target["smoke_path"], workspace, log)
                result = {"revision": revision, "image": payload["image"], "image_id": image_id,
                          "log": str(logs / (id + ".log")), "health": "Ready; smoke check passed"}
                api("/admin/requests/" + id, {"expected": "running", "status": "succeeded", "result": result})
        except Exception as error:
            api("/admin/requests/" + id, {"expected": "running", "status": "needs-inspection", "result": {"error": str(error), "log": str(logs / (id + ".log"))}})
            raise


if __name__ == "__main__":
    execute(sys.argv[1])
