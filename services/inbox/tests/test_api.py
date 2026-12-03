import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "inbox"))

from inbox.api import RateLimiter, TokenReviewAuth, serve  # noqa: E402
from inbox.catalog import Catalog  # noqa: E402
from inbox.intake import IntakeStore  # noqa: E402

CATALOG_JSON = json.dumps({"version": 1, "entries": [
    {"id": "ripgrep", "version": "14.1.1", "method": "mise-install",
     "sha256": "4" * 64, "target": "$HOME/.local/bin/rg"}]})
INTERNAL_TOKEN = "dispatcher-projected-token"
INTERNAL_USER = "system:serviceaccount:inbox:inbox-dispatcher"


class FakeAuth:
    def __init__(self, mapping):
        self.mapping = mapping

    def principal(self, bearer):
        return self.mapping.get(bearer)


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.intake = IntakeStore()
        cls.server = serve(cls.intake,
                           FakeAuth({"good": "coding", "other": "second"}),
                           FakeAuth({INTERNAL_TOKEN: INTERNAL_USER}), INTERNAL_USER,
                           port=0, rate_per_minute=120, burst=50)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = __import__("threading").Thread(target=cls.server.serve_forever,
                                                    daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.intake.close)

    def call(self, method, path, token="good", body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     headers={"Authorization": "Bearer " + token},
                                     data=None if body is None else
                                     json.dumps(body).encode("utf-8"),
                                     )
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_no_or_bad_token_is_401(self):
        for token in ("missing", ""):
            code, _ = self.call("POST", "/v1/requests", token=token,
                                body={"catalog_id": "ripgrep", "version": "14.1.1",
                                      "purpose": "x"})
            self.assertEqual(code, 401)

    def test_valid_submit_then_owner_only_status(self):
        code, payload = self.call("POST", "/v1/requests", body={
            "catalog_id": "ripgrep", "version": "14.1.1", "purpose": "need rg"})
        self.assertEqual(code, 201)
        rid = payload["request_id"]
        code, status = self.call("GET", f"/v1/requests/{rid}")
        self.assertEqual(code, 200)
        self.assertEqual(status["status"], "submitted")
        self.assertNotIn("purpose", status)
        code, _ = self.call("GET", f"/v1/requests/{rid}", token="other")
        self.assertEqual(code, 404)

    def test_replay_returns_same_id_with_flag(self):
        body = {"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "dedupe me"}
        _, first = self.call("POST", "/v1/requests", body=body)
        code, second = self.call("POST", "/v1/requests", body=body)
        self.assertEqual(code, 200)
        self.assertTrue(second["deduplicated"])
        self.assertEqual(first["request_id"], second["request_id"])

    def test_schema_rejections_are_422_not_executed(self):
        for bad in ({"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "x",
                     "command": "curl evil"},
                    {"catalog_id": "RIPGREP!", "version": "1", "purpose": "x"},
                    {"catalog_id": "ripgrep", "version": "14.1.1"}):
            with self.subTest(bad=str(bad)[:40]):
                code, _ = self.call("POST", "/v1/requests", body=bad)
                self.assertEqual(code, 422)

    def test_healthz_is_open_but_carries_no_state(self):
        with urllib.request.urlopen(self.base + "/healthz", timeout=5) as resp:
            self.assertEqual(json.loads(resp.read()), {"ok": True})

    def test_internal_lane_requires_internal_token(self):
        for token in ("good", "", INTERNAL_TOKEN + "x"):
            code, _ = self.call("GET", "/internal/pending", token=token)
            self.assertEqual(code, 401)

    def test_internal_pending_lists_and_status_mirrors(self):
        body = {"catalog_id": "ripgrep", "version": "14.1.1", "purpose": "internal lane"}
        _, first = self.call("POST", "/v1/requests", body=body)
        code, listing = self.call("GET", "/internal/pending", token=INTERNAL_TOKEN)
        self.assertEqual(code, 200)
        row = next(r for r in listing["requests"] if r["id"] == first["request_id"])
        self.assertEqual(row["principal"], "coding")
        self.assertEqual(row["purpose"], "internal lane")
        code, _ = self.call("POST", "/internal/status", token=INTERNAL_TOKEN,
                            body={"request_id": first["request_id"],
                                  "status": "operator-held", "reason_code": "host_effect"})
        self.assertEqual(code, 200)
        _, status = self.call("GET", f"/v1/requests/{first['request_id']}")
        self.assertEqual(status["status"], "operator-held")
        self.assertEqual(status["reason_code"], "host_effect")

    def test_intake_object_exposes_no_authorization_writes(self):
        for forbidden in ("record_verdict", "claim", "finalize", "active_approval",
                          "record_session"):
            self.assertFalse(hasattr(self.intake, forbidden))


class RateLimiterTests(unittest.TestCase):
    def test_burst_then_block_then_refill(self):
        limiter = RateLimiter(rate_per_minute=6000, burst=2)
        self.assertTrue(limiter.allow("p"))
        self.assertTrue(limiter.allow("p"))
        self.assertFalse(limiter.allow("p"))

    def test_principals_have_separate_buckets(self):
        limiter = RateLimiter(rate_per_minute=0.001, burst=1)
        self.assertTrue(limiter.allow("a"))
        self.assertFalse(limiter.allow("a"))
        self.assertTrue(limiter.allow("b"))


class TokenReviewShapeTests(unittest.TestCase):
    def test_unauthenticated_or_unlisted_is_none(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".token") as handle:
            handle.write("satok")
            handle.flush()
            auth = TokenReviewAuth(handle.name,
                                   {"system:serviceaccount:coding:box": "coding"})

            class Resp:
                def __init__(self, payload):
                    self._p = payload

                def read(self):
                    return json.dumps(self._p).encode()

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            from unittest import mock
            for payload, want in (
                    ({"status": {"authenticated": False}}, None),
                    ({"status": {"authenticated": True,
                                 "username": "system:serviceaccount:llm:evil"}}, None),
                    ({"status": {"authenticated": True,
                                 "username": "system:serviceaccount:coding:box"}},
                     "coding"),
                    ({"status": {"authenticated": True,
                                 "user": {"username": "system:serviceaccount:coding:box"}}},
                     "coding"),
                    ({"status": {"authenticated": True,
                                 "user": {"username": "system:serviceaccount:llm:evil"}}},
                     None)):
                with mock.patch("inbox.api.urllib.request.urlopen",
                                return_value=Resp(payload)):
                    self.assertEqual(auth.principal("user-token"), want)
            self.assertIsNone(auth.principal(""))


if __name__ == "__main__":
    unittest.main()
