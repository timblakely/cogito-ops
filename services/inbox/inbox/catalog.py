"""The closed install catalog: the only executable vocabulary.

The catalog is repo-owned and delivered only through the human jj/Flux path;
the pipeline reads it and can never widen it. A request names a catalog entry
by ``catalog_id`` + ``version`` and the catalog's own content hash is the
authorization epoch: if the entry is removed or changed between evaluation and
dispatch, the standing authorization no longer holds and the request holds.
"""

import hashlib
import json

METHODS = ("mise-install", "pip-hash-install", "npm-ignore-scripts-install",
           "static-binary-fetch")

_REQUIRED = ("id", "version", "method", "sha256", "target")


class CatalogError(Exception):
    pass


def _require(condition, message):
    if not condition:
        raise CatalogError(message)


def parse_catalog(raw):
    try:
        doc = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as error:
        raise CatalogError(f"catalog is not valid JSON: {error}")
    _require(isinstance(doc, dict), "catalog must be a JSON object")
    _require(doc.get("version") == 1, "catalog must declare version 1")
    entries = doc.get("entries")
    _require(isinstance(entries, list) and entries, "catalog needs a non-empty entries list")
    by_id = {}
    for entry in entries:
        _require(isinstance(entry, dict), f"catalog entry is not an object: {entry!r}")
        for key in _REQUIRED:
            _require(isinstance(entry.get(key), str) and entry[key].strip(),
                     f"catalog entry {entry.get('id')} needs a non-empty {key}")
        _require(entry["method"] in METHODS,
                 f"catalog entry {entry['id']} has unknown method {entry['method']}")
        sha = entry["sha256"]
        _require(len(sha) == 64 and all(c in "0123456789abcdef" for c in sha.lower()),
                 f"catalog entry {entry['id']} sha256 is not 64 hex chars")
        _require(entry["target"].startswith("$HOME/"),
                 f"catalog entry {entry['id']} target must be $HOME-scoped")
        if entry["method"] == "pip-hash-install":
            _require(entry.get("require_hashes") is True,
                     f"catalog entry {entry['id']} must pin require_hashes")
        if entry["method"] == "npm-ignore-scripts-install":
            _require(entry.get("ignore_scripts") is True,
                     f"catalog entry {entry['id']} must pin ignore_scripts")
        if entry["method"] == "static-binary-fetch":
            _require(isinstance(entry.get("source"), str) and entry["source"].startswith("https://"),
                     f"catalog entry {entry['id']} must pin an https source")
            _require(entry.get("owner_verified") is True,
                     f"catalog entry {entry['id']} must pin owner_verified provenance")
        eid = entry["id"]
        _require(eid not in by_id, f"duplicate catalog id {eid}")
        by_id[eid] = entry
    return by_id


def load_catalog(path):
    with open(path, "r", encoding="utf-8") as handle:
        raw = handle.read()
    return parse_catalog(raw)


def catalog_epoch(entries):
    return hashlib.sha256(
        json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


class Catalog:
    def __init__(self, entries):
        self._entries = entries
        self.epoch = catalog_epoch(entries)

    @classmethod
    def from_path(cls, path):
        return cls(load_catalog(path))

    @classmethod
    def from_json(cls, raw):
        return cls(parse_catalog(raw))

    def get(self, catalog_id):
        return self._entries.get(catalog_id)

    def matches(self, catalog_id, version):
        entry = self._entries.get(catalog_id)
        return entry is not None and entry["version"] == version
