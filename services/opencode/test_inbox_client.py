"""Runtime contract for the sandbox-side tool-request inbox client.

A loopback stand-in for intake exercises the only behaviour the coding pod may
rely on: the two request shapes, per-call identity reads, fail-closed handling
of redirects and errors, and the guarantee that no identity value reaches
output, arguments, or a traceback.
"""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / "services/opencode/inbox/client.py"
GUIDE = ROOT / "services/opencode/inbox/README.md"

TOKEN_FIRST = "projected-identity-alpha"
TOKEN_SECOND = "projected-identity-bravo"
server = None
token_path = None


class IntakeStandIn(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _record(self):
        self.server.seen.append((self.command, self.path, self.headers.get("Authorization")))
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.bodies.append(json.loads(body) if body else None)

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._record()
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/sink")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/sink":
            self._send(200, {"redirected": True})
        elif self.path == "/v1/requests/7":
            self._send(200, {"request_id": 7, "status": "dispatched"})
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self):
        self._record()
        if self.path == "/v1/requests":
            self._send(201, {"request_id": 3, "status": "submitted", "deduplicated": False})
        elif self.path == "/reject":
            self._send(422, {"error": "purpose is required and must be 1-280 printable characters"})
        else:
            self._send(404, {"error": "not_found"})

    def log_message(self, fmt, *args):
        pass


def setUpModule():
    global server, token_path
    server = ThreadingHTTPServer(("127.0.0.1", 0), IntakeStandIn)
    server.seen = []
    server.bodies = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    scratch = tempfile.mkdtemp(prefix="inbox-client-test-")
    token_path = Path(scratch) / "token"
    token_path.write_text(TOKEN_FIRST + "\n")


def tearDownModule():
    server.shutdown()
    server.server_close()


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("inbox_client", CLIENT)
        cls.client = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.client)
        cls.server = server

    def setUp(self):
        token_path.write_text(TOKEN_FIRST + "\n")
        self.server.seen.clear()
        self.server.bodies.clear()
        for name, value in (("INBOX_URL", f"http://127.0.0.1:{server.server_address[1]}"),
                            ("INBOX_TOKEN_FILE", str(token_path))):
            previous = os.environ.get(name)
            os.environ[name] = value
            self.addCleanup(lambda key=name, was=previous:
                            os.environ.__setitem__(key, was) if was is not None
                            else os.environ.pop(key, None))

    def run_cli(self, *argv):
        return subprocess.run([sys.executable, str(CLIENT), *argv],
                              capture_output=True, text=True, timeout=60)

    def test_get_reads_back_only_your_own_request(self):
        self.assertEqual(self.client.request("/v1/requests/7"),
                         {"request_id": 7, "status": "dispatched"})
        self.assertEqual(self.server.seen[-1], ("GET", "/v1/requests/7", "Bearer " + TOKEN_FIRST))

    def test_post_carries_exactly_the_three_admitted_fields(self):
        result = self.client.request("/v1/requests", {"catalog_id": "jq", "version": "1.7.1",
                                                      "purpose": "Parse build metadata."})
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(sorted(self.server.bodies[-1]),
                         ["catalog_id", "purpose", "version"])
        self.assertEqual(self.server.seen[-1][0], "POST")

    def test_identity_is_reread_from_the_projected_file_on_every_call(self):
        self.client.request("/v1/requests/7")
        token_path.write_text(TOKEN_SECOND + "\n")
        self.client.request("/v1/requests/7")
        self.assertEqual([entry[2] for entry in self.server.seen],
                         ["Bearer " + TOKEN_FIRST, "Bearer " + TOKEN_SECOND])

    def test_redirects_are_refused_and_never_followed(self):
        with self.assertRaises(SystemExit) as caught:
            self.client.request("/redirect")
        self.assertIn("302", str(caught.exception))
        self.assertEqual([path for _, path, _ in self.server.seen], ["/redirect"])

    def test_refusals_surface_the_reason_and_never_the_identity(self):
        with self.assertRaises(SystemExit) as caught:
            self.client.request("/reject", {"catalog_id": "jq"})
        message = str(caught.exception)
        self.assertIn("422", message)
        self.assertIn("printable characters", message)
        self.assertNotIn(TOKEN_FIRST, message)
        os.environ["INBOX_TOKEN_FILE"] = "/var/run/secrets/inbox/absent"
        with self.assertRaises(SystemExit) as missing:
            self.client.request("/v1/requests/7")
        self.assertIn("/var/run/secrets/inbox/absent", str(missing.exception))
        self.assertNotIn("Traceback", str(missing.exception))

    def test_unreachable_inbox_is_reported_without_a_traceback(self):
        os.environ["INBOX_URL"] = "http://127.0.0.1:1"
        with self.assertRaises(SystemExit) as caught:
            self.client.request("/healthz")
        self.assertIn("inbox unreachable", str(caught.exception))
        self.assertNotIn(TOKEN_FIRST, str(caught.exception))

    def test_command_line_rejects_anything_but_a_positive_request_id(self):
        for argv in (["status", "0"], ["status", "-3"], ["status", "7;rm"], ["status", "../1"]):
            with self.subTest(argv=argv):
                result = self.run_cli(*argv)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(TOKEN_FIRST, result.stderr)
        self.assertEqual([path for _, path, _ in self.server.seen], [])

    def test_help_documents_the_two_commands_without_any_secret(self):
        top = self.run_cli("--help")
        self.assertEqual(top.returncode, 0)
        for advertised in ("submit", "status", "Tool-request inbox client"):
            self.assertIn(advertised, top.stdout)
        submit = self.run_cli("submit", "--help")
        self.assertEqual(submit.returncode, 0)
        for advertised in ("--catalog-id", "--version", "--purpose"):
            self.assertIn(advertised, submit.stdout)
        self.assertNotIn(TOKEN_FIRST, top.stdout + submit.stdout)

    def test_guide_documents_the_route_and_holds_no_secret(self):
        guide = GUIDE.read_text()
        for required in ("POST", "GET", "/v1/requests", "/healthz",
                         "http://inbox.inbox.svc.cluster.local:8443",
                         "Authorization: Bearer", "/var/run/secrets/inbox/token",
                         "INBOX_URL", "INBOX_TOKEN_FILE", "Redirects are refused",
                         "approved-sources.json", "expired-hold", "deduplicated"):
            self.assertIn(required, guide)
        for forbidden in (TOKEN_FIRST, TOKEN_SECOND, "4483", ":6767", ":4096",
                          "kubernetes.default", "toolhive", "vmcp", "camofox"):
            self.assertNotIn(forbidden, guide)


if __name__ == "__main__":
    unittest.main()
