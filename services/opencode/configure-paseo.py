#!/usr/bin/env python3
"""Seed managed Paseo settings while preserving user-owned profiles and plugins."""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path


def configure(template, destination):
    managed = json.loads(template.read_text())
    original = destination.read_bytes() if destination.exists() else None
    previous = json.loads(original) if original is not None else {}
    managed["plugins"] = {**previous.get("plugins", {}), **managed.get("plugins", {})}
    if "agentProfiles" in previous.get("daemon", {}):
        managed.setdefault("daemon", {})["agentProfiles"] = previous["daemon"]["agentProfiles"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    if original is not None:
        backup_directory = destination.parent / "config-backups"
        backup_directory.mkdir(mode=0o700, exist_ok=True)
        backup = backup_directory / f"{destination.name}.{hashlib.sha256(original).hexdigest()}.json"
        try:
            with backup.open("xb") as handle:
                os.chmod(backup, 0o600)
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            if backup.read_bytes() != original:
                raise ValueError(f"Existing configuration backup is incomplete: {backup}")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=destination.parent, prefix=".paseo-config-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(managed, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        current = destination.read_bytes() if destination.exists() else None
        if current != original:
            raise RuntimeError("Paseo configuration changed during startup; refusing to overwrite it")
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    configure(Path(sys.argv[1]), Path(sys.argv[2]))
