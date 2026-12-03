"""Strict request schema. Everything here is data, never instruction.

The sandbox may submit exactly: catalog_id, version, purpose. Any other key
(including requester, callback, approval, or anything carrying a command) is
rejected. Purpose is bounded text that is quoted to the evaluator and never
reaches an admin session.
"""

import re

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
PURPOSE_MAX = 280
ALLOWED_KEYS = frozenset({"catalog_id", "version", "purpose"})


class RequestError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _clean_str(value):
    if not isinstance(value, str):
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        return None
    return value


def parse_request(payload):
    if not isinstance(payload, dict):
        raise RequestError("request must be a JSON object")
    extra = set(payload) - ALLOWED_KEYS
    if extra:
        raise RequestError("request contains unsupported fields")
    catalog_id = _clean_str(payload.get("catalog_id"))
    version = _clean_str(payload.get("version"))
    purpose = _clean_str(payload.get("purpose"))
    if catalog_id is None or not ID_RE.match(catalog_id):
        raise RequestError("catalog_id is required and must be a lowercase slug")
    if version is None or not VERSION_RE.match(version):
        raise RequestError("version is required and must be a pinned version")
    if purpose is None or not 1 <= len(purpose.strip()) <= PURPOSE_MAX:
        raise RequestError("purpose is required and must be 1-280 printable characters")
    return {"catalog_id": catalog_id, "version": version, "purpose": purpose.strip()}
