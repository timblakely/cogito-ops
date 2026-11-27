#!/usr/bin/env python3
"""Locate Flate 0.8.0 or install its checksum-verified release into a writable bin directory."""

import argparse
import hashlib
import io
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import tempfile
from urllib.request import urlopen

VERSION = "0.8.0"
CHECKSUMS = {
    "x86_64": ("amd64", "76940fb6ff060e09a40e1a835fc9c5cd24e18fdd29e4e79382852821e0ac01c2"),
    "aarch64": ("arm64", "4ae502e56054ee9c5019995554856c1f6f8f44b3f6fef087704b2d31c27ab9c6"),
}


def matches(binary):
    try:
        result = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=10)
        return result.returncode == 0 and result.stdout.strip() == f"flate version {VERSION}"
    except (OSError, subprocess.TimeoutExpired):
        return False


def install(directory):
    for binary in (shutil.which("flate"), directory / "flate"):
        if binary and matches(binary):
            return Path(binary).resolve()
    if platform.system() != "Linux" or platform.machine() not in CHECKSUMS:
        raise RuntimeError("This installer supports Linux amd64/arm64; use mise on other platforms")
    arch, expected = CHECKSUMS[platform.machine()]
    url = f"https://github.com/home-operations/flate/releases/download/v{VERSION}/flate_{VERSION}_linux_{arch}.tar.gz"
    with urlopen(url, timeout=60) as response:
        archive = response.read()
    if hashlib.sha256(archive).hexdigest() != expected:
        raise RuntimeError("Flate release archive checksum mismatch")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        member = tar.getmember("flate")
        if not member.isfile():
            raise RuntimeError("Flate archive does not contain a regular binary")
        binary = tar.extractfile(member).read()
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as target:
        temporary = Path(target.name)
        target.write(binary)
    try:
        temporary.chmod(0o755)
        if not matches(temporary):
            raise RuntimeError("Downloaded Flate failed its version check")
        destination = directory / "flate"
        os.replace(temporary, destination)
        return destination.resolve()
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path.home() / ".local/bin")
    print(install(parser.parse_args().directory))
