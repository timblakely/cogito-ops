import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SHARED_PROFILES = ROOT / "services/opencode/profiles"


def assembler():
    spec = importlib.util.spec_from_file_location(
        "configure_paseo", ROOT / "services/opencode/configure-paseo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def shared_source():
    return json.loads((SHARED_PROFILES / "profiles.json").read_text())


def role_overlay(config_map_path):
    return json.loads(yaml.safe_load(Path(config_map_path).read_text())["data"]["config.json"])


def embedded_config(config_map_path, key):
    return json.loads(yaml.safe_load(Path(config_map_path).read_text())["data"][key])


def effective_paseo(role_overlay_path):
    managed, _, _ = assembler().build_managed(
        shared_source(), role_overlay(role_overlay_path), SHARED_PROFILES)
    return managed


def profile_map(config):
    return {profile["id"]: profile for profile in config["daemon"]["agentProfiles"]}


def shared_source_text():
    return "".join(path.read_text() for path in sorted(SHARED_PROFILES.iterdir()))
