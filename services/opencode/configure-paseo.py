#!/usr/bin/env python3
"""Seed managed Paseo settings while preserving user-owned profiles and plugins."""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

OVERLAY_KEYS = {"profileNotes", "removeProfiles", "host"}
PROFILE_ORDER = ("id", "name", "provider", "model", "modeId",
                 "thinkingOptionId", "options", "systemPrompt", "notes")


class ConfigError(Exception):
    pass


def read_json(path, label):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        raise ConfigError(f"{label} not found: {path}")
    except json.JSONDecodeError as error:
        raise ConfigError(f"{label} is not valid JSON: {path}: {error}")


def require(condition, message):
    if not condition:
        raise ConfigError(message)


def advertised_models(providers, provider_id):
    require(provider_id in providers, f"profile provider is not declared: {provider_id}")
    provider = providers[provider_id]
    require(isinstance(provider, dict) and provider.get("enabled", True) is not False,
            f"profile provider is disabled: {provider_id}")
    models = provider.get("models")
    require(isinstance(models, list) and models,
            f"profile provider advertises no models: {provider_id}")
    return {model.get("id"): model for model in models if isinstance(model, dict)}


def prompt_text(shared_dir, filename):
    require(isinstance(filename, str) and filename and "/" not in filename and "\\" not in filename
            and filename not in (os.curdir, os.pardir) and Path(filename).name == filename,
            f"systemPromptFile must be a plain file name in the shared directory: {filename!r}")
    path = Path(shared_dir) / filename
    require(path.is_file(), f"systemPromptFile is missing from the shared directory: {filename}")
    text = path.read_text()
    require(text.strip(), f"systemPromptFile is empty: {filename}")
    return text[:-1] if text.endswith("\n") else text


def build_profile(profile, shared, overlay_notes, shared_dir):
    require(isinstance(profile, dict), f"profile is not an object: {profile!r}")
    for key in ("id", "name", "provider"):
        require(isinstance(profile.get(key), str) and profile[key].strip(),
                f"profile {profile.get('id')} needs a non-empty {key}")
    profile_id = profile["id"]
    overlay_notes = overlay_notes.get(profile_id)
    require(isinstance(overlay_notes, str) and overlay_notes.strip(),
            f"role overlay must supply non-empty profileNotes for the managed profile: {profile_id}")
    require("notes" not in profile and "systemPrompt" not in profile,
            f"managed profile {profile_id} must carry notes only in the role overlay "
            f"and a prompt only via systemPromptFile")
    models = advertised_models(shared["providers"], profile["provider"])
    if "model" in profile:
        require(profile["model"] in models,
                f"profile {profile_id} model is not advertised by {profile['provider']}: {profile['model']}")
        thinking = profile.get("thinkingOptionId")
        if thinking is not None:
            options = models[profile["model"]].get("thinkingOptions", [])
            ids = [option.get("id") for option in options if isinstance(option, dict)]
            require(thinking in ids,
                    f"profile {profile_id} thinkingOptionId is not advertised for {profile['model']}: {thinking}")
    if "options" in profile:
        require(isinstance(profile["options"], dict), f"profile {profile_id} options must be an object")
    if "modeId" in profile:
        require(isinstance(profile["modeId"], str) and profile["modeId"].strip(),
                f"profile {profile_id} modeId must be a non-empty string")
    built = {key: profile[key] for key in ("id", "name", "provider", "model", "modeId",
                                           "thinkingOptionId", "options") if key in profile}
    if "systemPromptFile" in profile:
        built["systemPrompt"] = prompt_text(shared_dir, profile["systemPromptFile"])
    built["notes"] = overlay_notes
    return built


def host_visible(profile, overlay_host):
    hosts = profile.get("hosts")
    if hosts is None:
        return True
    require(isinstance(hosts, list) and hosts
            and all(isinstance(host, str) and host.strip() for host in hosts),
            f"profile {profile.get('id')} hosts must be a non-empty list of host role names")
    return isinstance(overlay_host, str) and overlay_host in hosts


def build_managed(shared, overlay, shared_dir):
    require(isinstance(shared, dict), "shared source must be a JSON object")
    require(shared.get("version") == 1, "shared source must declare version 1")
    require(isinstance(overlay, dict), "role overlay must be a JSON object")
    unknown = sorted(set(overlay) - OVERLAY_KEYS)
    require(not unknown, f"role overlay has unsupported keys: {unknown} "
                         f"(only {sorted(OVERLAY_KEYS)} are allowed)")
    for key in ("plugins", "providers"):
        require(isinstance(shared.get(key), dict) and shared[key],
                f"shared source needs a non-empty object at {key}")
    require(isinstance(shared.get("daemon"), dict), "shared source needs a daemon object")
    profiles = shared.get("agentProfiles")
    require(isinstance(profiles, list) and profiles, "shared source needs a non-empty agentProfiles list")
    managed_ids = shared.get("managedProfiles")
    require(isinstance(managed_ids, list) and managed_ids,
            "shared source needs a non-empty managedProfiles ownership list")
    require(len(managed_ids) == len(set(managed_ids)), "managedProfiles contains duplicate ids")
    ids = [profile.get("id") for profile in profiles if isinstance(profile, dict)]
    require(len(ids) == len(profiles) and len(ids) == len(set(ids)),
            "agentProfiles entries must be objects with unique ids")
    require(set(ids) == set(managed_ids),
            f"agentProfiles and managedProfiles must name the same ids: {sorted(set(ids) ^ set(managed_ids))}")
    overlay_notes = overlay.get("profileNotes", {})
    require(isinstance(overlay_notes, dict), "profileNotes must be an object keyed by profile id")
    unknown_notes = sorted(set(overlay_notes) - set(ids))
    require(not unknown_notes, f"profileNotes references unknown managed profiles: {unknown_notes}")
    host = overlay.get("host")
    require(host is None or (isinstance(host, str) and host.strip()),
            "role overlay host must be a non-empty string when present")
    visible = [profile for profile in profiles if host_visible(profile, host)]
    absent_notes = sorted(p["id"] for p in visible if p["id"] not in overlay_notes)
    require(not absent_notes,
            f"role overlay is missing profileNotes for host-visible managed profiles: {absent_notes}")
    remove = shared.get("removeProfiles", [])
    overlay_remove = overlay.get("removeProfiles", [])
    for candidate in (remove, overlay_remove):
        require(isinstance(candidate, list) and all(isinstance(x, str) and x.strip() for x in candidate),
                "removeProfiles must be a list of profile ids")
    require(len(remove + overlay_remove) == len(set(remove + overlay_remove)),
            "removeProfiles contains duplicate ids")
    overlap = sorted(set(remove + overlay_remove) & set(managed_ids))
    require(not overlap, f"removeProfiles cannot remove managed profiles: {overlap}")

    built = [build_profile(profile, shared, overlay_notes, shared_dir) for profile in visible]
    built.sort(key=lambda profile: managed_ids.index(profile["id"]))
    daemon = {key: value for key, value in shared["daemon"].items() if key != "agentProfiles"}
    daemon["agentProfiles"] = [{key: profile[key] for key in PROFILE_ORDER if key in profile}
                               for profile in built]
    managed = {}
    if "$schema" in shared:
        managed["$schema"] = shared["$schema"]
    managed["version"] = 1
    managed["pluginsEnabled"] = shared.get("pluginsEnabled", True)
    managed["plugins"] = shared["plugins"]
    managed["daemon"] = daemon
    managed["agents"] = {"providers": shared["providers"]}
    return managed, set(managed_ids), set(remove) | set(overlay_remove)


def snapshot(destination):
    return destination.read_bytes() if destination.exists() else None


def parse_saved(original):
    if original is None:
        return {}
    try:
        saved = json.loads(original)
    except json.JSONDecodeError as error:
        raise ConfigError(f"existing Paseo configuration is not valid JSON: {error}")
    require(isinstance(saved, dict), "existing Paseo configuration is not a JSON object")
    return saved


def saved_profiles(saved):
    profiles = saved.get("daemon", {}).get("agentProfiles", [])
    require(isinstance(profiles, list), "existing daemon.agentProfiles is not a list")
    require(all(isinstance(profile, dict) and isinstance(profile.get("id"), str) and profile["id"].strip()
                for profile in profiles),
            "existing daemon.agentProfiles entries need non-empty string ids")
    ids = [profile["id"] for profile in profiles]
    require(len(ids) == len(set(ids)), "existing daemon.agentProfiles contains duplicate ids")
    return profiles


def backup_existing(destination, original):
    if original is None:
        return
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
            raise ConfigError(f"Existing configuration backup is incomplete: {backup}")


def write_atomic(config, destination, original):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=destination.parent,
                                         prefix=".paseo-config-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(config, handle, indent=2)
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


def install(managed, destination, original):
    backup_existing(destination, original)
    write_atomic(managed, destination, original)


def configure(template, destination):
    original = snapshot(destination)
    managed = read_json(template, "managed template")
    saved = parse_saved(original)
    managed["plugins"] = {**saved.get("plugins", {}), **managed.get("plugins", {})}
    if "agentProfiles" in saved.get("daemon", {}):
        managed.setdefault("daemon", {})["agentProfiles"] = saved["daemon"]["agentProfiles"]
    install(managed, destination, original)


def configure_managed(shared_dir, overlay_path, destination):
    shared = read_json(Path(shared_dir) / "profiles.json", "shared profile source")
    overlay = read_json(overlay_path, "role overlay")
    managed, managed_ids, remove_ids = build_managed(shared, overlay, Path(shared_dir))
    original = snapshot(destination)
    saved = parse_saved(original)
    managed["plugins"] = {**saved.get("plugins", {}), **managed["plugins"]}
    drop = managed_ids | remove_ids
    managed["daemon"]["agentProfiles"] = [
        *managed["daemon"]["agentProfiles"],
        *[profile for profile in saved_profiles(saved) if profile["id"] not in drop],
    ]
    json.dumps(managed)
    install(managed, destination, original)


def main(argv):
    if len(argv) == 3:
        configure(Path(argv[1]), Path(argv[2]))
    elif len(argv) == 4:
        configure_managed(Path(argv[1]), Path(argv[2]), Path(argv[3]))
    else:
        print("usage: configure-paseo.py SHARED_DIR ROLE_OVERLAY DESTINATION | "
              "configure-paseo.py TEMPLATE DESTINATION", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except ConfigError as error:
        print(f"configure-paseo: {error}", file=sys.stderr)
        sys.exit(1)
