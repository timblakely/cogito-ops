#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request


def request(path, payload=None):
    token = Path(os.environ.get("HANDOFF_TOKEN_FILE", "/var/run/secrets/coding-handoff/token")).read_text().strip()
    url = os.environ.get("HANDOFF_URL", "http://opencode-handoff.llm.svc.cluster.local:8080")
    req = urllib.request.Request(url + path, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def build(context, repository, revision, output, recipe=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", repository):
        raise ValueError("repository must be a single lowercase image name")
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("source revision must be a full commit SHA")
    if recipe not in (None, "opencode"):
        raise ValueError("unknown build recipe")
    with tempfile.TemporaryDirectory(prefix="coding-build-") as scratch:
        snapshot = Path(scratch) / "context"
        shutil.copytree(context, snapshot, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", ".jj", ".env", ".env.*", "*.pem"))
        if recipe == "opencode":
            helper = snapshot / "recovery/op-headless"
            helper_destination = snapshot / "op-headless"
            if (snapshot / "recovery").is_symlink() or helper.is_symlink() or not helper.is_file() or not helper.resolve().is_relative_to(snapshot):
                raise ValueError("OpenCode recipe requires a regular recovery/op-headless file")
            if helper_destination.exists() or helper_destination.is_symlink():
                raise ValueError("OpenCode recipe context must not already contain op-headless at its root")
            shutil.copy2(helper, helper_destination)
        entries = []
        for file in sorted(snapshot.rglob("*")):
            relative = file.relative_to(snapshot).as_posix()
            entry = [relative, file.lstat().st_mode]
            if file.is_symlink():
                if not file.resolve().is_relative_to(snapshot):
                    raise ValueError("symlinks must stay inside the build context")
                entry.extend(["symlink", os.readlink(file)])
            elif file.is_file():
                digest = hashlib.sha256()
                with file.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1048576), b""):
                        digest.update(chunk)
                entry.extend(["file", digest.hexdigest()])
            elif not file.is_dir():
                raise ValueError("build contexts may contain only regular files, directories and internal symlinks")
            entries.append(entry)
        snapshot_hash = hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()
        registry = os.environ.get("CODING_REGISTRY", "registry.timblakely.com")
        destination = os.environ.get("CODING_REGISTRY_UPLOAD", "registry.cluster-infra.svc.cluster.local:8080")
        image = f"{destination}/timblakely/coding/{repository}:snapshot-{snapshot_hash[:20]}"
        tls = os.environ.get("BUILDKIT_TLS", "/var/run/secrets/coding-buildkit")
        metadata = Path(scratch) / "metadata.json"
        env = dict(os.environ, DOCKER_CONFIG="/var/run/secrets/coding-registry")
        subprocess.run(["/usr/local/bin/buildctl", "--addr", "tcp://coding-buildkit.coding.svc.cluster.local:1234",
                        "--tlscacert", tls + "/ca.crt", "--tlscert", tls + "/tls.crt", "--tlskey", tls + "/tls.key",
                        "build", "--frontend", "dockerfile.v0", "--local", f"context={snapshot}",
                        "--local", f"dockerfile={snapshot}", "--opt", "platform=linux/amd64",
                        "--output", f"type=image,name={image},push=true", "--metadata-file", str(metadata)],
                       check=True, env=env, timeout=3600)
        published = json.loads(metadata.read_text())["containerimage.digest"]
        result = {"image": f"{registry}/timblakely/coding/{repository}@{published}",
                  "source_revision": revision, "snapshot_sha256": snapshot_hash}
        Path(output).write_text(json.dumps(result, indent=2) + "\n")
        return result


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    b = commands.add_parser("build")
    b.add_argument("context", type=Path)
    b.add_argument("--repository", required=True)
    b.add_argument("--revision", required=True)
    b.add_argument("--output", required=True)
    b.add_argument("--recipe", choices=["opencode"])
    r = commands.add_parser("rollout")
    r.add_argument("receipt", type=Path)
    r.add_argument("--target", required=True)
    r.add_argument("--authorization", required=True)
    r.add_argument("--expected-image", required=True)
    s = commands.add_parser("status")
    s.add_argument("id")
    args = parser.parse_args()
    if args.command == "build":
        result = build(args.context, args.repository, args.revision, args.output, args.recipe)
    elif args.command == "rollout":
        result = request("/v1/rollouts", dict(json.loads(args.receipt.read_text()), target=args.target,
                         authorization=args.authorization, expected_image=args.expected_image))
    else:
        result = request("/v1/rollouts/" + args.id)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
