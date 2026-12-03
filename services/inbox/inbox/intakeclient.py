"""Dispatcher-side client for the intake internal lane."""

import json
import urllib.error
import urllib.request


class IntakeUnavailable(Exception):
    pass


class IntakeClient:
    def __init__(self, base_url, token_file, timeout=10):
        self._base = base_url.rstrip("/")
        self._token_file = token_file
        self._timeout = timeout

    def _token(self):
        with open(self._token_file, "r", encoding="utf-8") as handle:
            return handle.read().strip()

    def _call(self, method, path, body=None):
        req = urllib.request.Request(
            self._base + path, method=method,
            data=None if body is None else json.dumps(body).encode("utf-8"),
            headers={"Authorization": "Bearer " + self._token(),
                     **({} if body is None else {"Content-Type": "application/json"})})
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError,
                json.JSONDecodeError) as error:
            raise IntakeUnavailable(str(error)) from error

    def pending(self):
        return self._call("GET", "/internal/pending")["requests"]

    def mirror(self, request_id, status, reason_code):
        self._call("POST", "/internal/status", {"request_id": request_id,
                                                "status": status,
                                                "reason_code": reason_code})
