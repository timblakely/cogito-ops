from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import ANY, Mock, call, patch
import urllib.error

import yaml


HANDOFF = Path(__file__).with_name("handoff")


def load(name):
    spec = importlib.util.spec_from_file_location("handoff_admin_test_" + name, HANDOFF / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


with patch.dict(sys.modules, {"broker": load("broker")}):
    admin = load("admin")


class PrivatePublication(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.addCleanup(self.scratch.cleanup)
        self.workspace = Path(self.scratch.name) / ("rollout-" + "a" * 64)
        self.log = io.StringIO()
        self.original = "b" * 40
        self.revision = "c" * 40

    def test_clone_has_private_store_and_pinned_upstream_parent(self):
        with patch.object(admin, "run", side_effect=["", "", self.original, ""]) as run:
            self.assertEqual(admin.prepare_workspace(self.workspace, self.log), self.original)
        self.assertEqual(run.call_args_list, [
            call(["jj", "git", "clone", "--colocate", "https://github.com/timblakely/cogito-ops.git",
                  str(self.workspace)], self.workspace.parent, self.log, timeout=600),
            call(["jj", "git", "fetch", "--remote", "origin"], self.workspace, self.log),
            call(["jj", "log", "--no-graph", "-r", "main@origin", "-T", "commit_id"], self.workspace, self.log),
            call(["jj", "new", self.original], self.workspace, self.log),
        ])

    def test_workspace_with_stale_deleted_file_is_never_reused(self):
        self.workspace.mkdir()
        stale = self.workspace / "deleted-upstream.yaml"
        stale.write_text("stale manifest\n")
        with patch.object(admin, "run") as run:
            with self.assertRaisesRegex(ValueError, "already exists"):
                admin.prepare_workspace(self.workspace, self.log)
        run.assert_not_called()
        self.assertEqual(stale.read_text(), "stale manifest\n")

    def test_dangling_workspace_symlink_is_not_reused(self):
        self.workspace.symlink_to(Path(self.scratch.name) / "missing")
        with patch.object(admin, "run") as run:
            with self.assertRaisesRegex(ValueError, "already exists"):
                admin.prepare_workspace(self.workspace, self.log)
        run.assert_not_called()

    def test_publication_pins_validated_revision_in_private_repository(self):
        target = {"namespace": "coding"}
        with patch.object(admin, "run", side_effect=["", self.original, "", ""]) as run, \
                patch.object(admin, "validate", return_value=target) as validate:
            admin.publish(self.workspace, self.original, self.revision, {}, target, self.log)
        validate.assert_called_once_with({}, json.loads((HANDOFF / "policy.json").read_text()))
        self.assertTrue(all(entry.args[1] == self.workspace for entry in run.call_args_list))
        self.assertEqual(run.call_args_list[-2:], [
            call(["jj", "bookmark", "set", "main", "-r", self.revision], self.workspace, self.log),
            call(["jj", "git", "push", "--remote", "origin", "--bookmark", "main"], self.workspace, self.log),
        ])

    def test_remote_movement_blocks_bookmark_and_push(self):
        with patch.object(admin, "run", side_effect=["", "d" * 40]) as run, \
                patch.object(admin, "validate") as validate:
            with self.assertRaisesRegex(ValueError, "branch moved"):
                admin.publish(self.workspace, self.original, self.revision, {}, {}, self.log)
        self.assertEqual(run.call_count, 2)
        validate.assert_not_called()

    def test_changed_or_expired_policy_blocks_publication(self):
        for outcome in ({"changed": True}, ValueError("authorization expired")):
            with self.subTest(outcome=outcome), \
                    patch.object(admin, "run", side_effect=["", self.original]) as run, \
                    patch.object(admin, "validate", side_effect=[outcome]):
                with self.assertRaises(ValueError):
                    admin.publish(self.workspace, self.original, self.revision, {}, {}, self.log)
                self.assertEqual(run.call_count, 2)


class TrustedHttpSmoke(unittest.TestCase):
    def setUp(self):
        self.requests = []
        requests = self.requests

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                body = b"x" * 65537 if self.path == "/oversize" else b"response"
                status = 503 if self.path == "/error" else 302 if self.path == "/redirect" else 200
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/ok")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.log = io.StringIO()

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_trusted_client_accepts_2xx_and_ignores_proxy_environment(self):
        with patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1", "no_proxy": ""}):
            admin.probe_http(self.port, "/ok", self.log)
        self.assertEqual(self.requests, ["/ok"])
        self.assertIn("status=200 bytes=8", self.log.getvalue())

    def test_http_failure_cannot_be_hidden_by_candidate_wget(self):
        process = Mock()
        process.poll.return_value = None
        with patch.object(admin.subprocess, "Popen", return_value=process) as popen, \
                patch.object(admin, "forwarded_port", return_value=self.port):
            with self.assertRaises(urllib.error.HTTPError):
                admin.smoke_check("coding", "preview-123", "/error", Path("/private"), self.log)
        self.assertEqual(popen.call_args.args[0], [
            "kubectl", "port-forward", "--address=127.0.0.1", "-n", "coding", "pod/preview-123", ":8080",
        ])
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=5)
        process.stdout.close.assert_called_once()
        self.assertEqual(self.requests, ["/error"])
        self.assertNotIn("HTTP smoke status=", self.log.getvalue())

    def test_redirect_cannot_turn_admin_into_an_ssrf_client(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            admin.probe_http(self.port, "/redirect", self.log)
        self.assertEqual(error.exception.code, 302)
        self.assertEqual(self.requests, ["/redirect"])

    def test_response_body_is_bounded(self):
        with self.assertRaisesRegex(ValueError, "exceeded 65536 bytes"):
            admin.probe_http(self.port, "/oversize", self.log)

    def test_listener_failure_still_cleans_up_port_forward(self):
        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired("kubectl", 5), 0]
        with patch.object(admin.subprocess, "Popen", return_value=process), \
                patch.object(admin, "forwarded_port", side_effect=TimeoutError("listener unavailable")):
            with self.assertRaisesRegex(TimeoutError, "listener unavailable"):
                admin.smoke_check("coding", "preview-123", "/", Path("/private"), self.log)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()
        process.stdout.close.assert_called_once()


class PortForwardReadiness(unittest.TestCase):
    def forward_output(self, output, timeout=1):
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, "rb", buffering=0) as stream:
            os.write(write_fd, output)
            os.close(write_fd)
            return admin.forwarded_port(Mock(stdout=stream), io.StringIO(), timeout=timeout)

    def test_only_loopback_listener_is_accepted(self):
        self.assertEqual(self.forward_output(b"Forwarding from 127.0.0.1:23456 -> 8080\n"), 23456)
        with self.assertRaises(RuntimeError):
            self.forward_output(b"Forwarding from 0.0.0.0:23456 -> 8080\n")

    def test_invalid_listener_port_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.forward_output(b"Forwarding from 127.0.0.1:70000 -> 8080\n")

    def test_startup_deadline_is_bounded(self):
        with self.assertRaises(TimeoutError):
            self.forward_output(b"", timeout=0)


class AdminExecution(unittest.TestCase):
    def test_invalid_delivered_policy_is_recorded_before_any_repo_or_cluster_write(self):
        for status in ("dispatching", "dispatched"):
            for reason in ("authorization expired", "target is not authorized"):
                with self.subTest(status=status, reason=reason), \
                        patch.object(admin, "api", return_value={"status": status, "payload": {}}) as api, \
                        patch.object(admin, "validate", side_effect=ValueError(reason)), \
                        patch.object(admin, "prepare_workspace") as prepare, \
                        patch.object(admin, "run") as run, \
                        patch.object(admin, "verify_registry") as registry:
                    with self.assertRaisesRegex(ValueError, reason):
                        admin.execute("a" * 64)
                    self.assertEqual(api.call_args_list, [
                        call("/admin/requests/" + "a" * 64),
                        call("/admin/requests/" + "a" * 64, {
                            "expected": status, "status": "needs-inspection", "result": {"error": reason},
                        }),
                    ])
                    prepare.assert_not_called()
                    run.assert_not_called()
                    registry.assert_not_called()

    def test_full_validation_and_publication_share_the_exact_private_tree(self):
        with tempfile.TemporaryDirectory(dir="/tmp/opencode") as scratch:
            root = Path(scratch)
            workspace = root / ("rollout-" + "a" * 64)
            logs = root / "results"
            expected = "registry.test/preview@sha256:" + "b" * 64
            image = "registry.test/preview@sha256:" + "c" * 64
            original = "d" * 40
            revision = "e" * 40
            target = {"manifest": "manifests/deployment.yaml", "render_path": "manifests",
                      "workload": "coding-preview", "namespace": "coding", "kustomization": "coding-preview",
                      "smoke_path": "/"}
            payload = {"target": "coding-preview", "expected_image": expected, "image": image}
            resource = {"kind": "Deployment", "metadata": {"name": "coding-preview", "namespace": "coding"},
                        "spec": {"template": {"spec": {"containers": [{"image": expected}]}}}}

            def path(value):
                if str(value) == "/workspace/worktrees/rollout-" + "a" * 64:
                    return workspace
                if str(value) == "/workspace/handoff-results":
                    return logs
                return Path(value)

            def run(command, cwd, log, timeout=120):
                if command[:3] == ["jj", "git", "clone"]:
                    self.assertEqual(cwd, workspace.parent)
                    self.assertEqual(command[4], "https://github.com/timblakely/cogito-ops.git")
                    file = workspace / target["manifest"]
                    file.parent.mkdir(parents=True)
                    file.write_text(yaml.safe_dump(resource))
                else:
                    self.assertEqual(cwd, workspace)
                if command[:2] == ["jj", "log"]:
                    return original if "main@origin" in command else revision
                if command[:3] == ["kubectl", "get", "deployment"]:
                    return json.dumps(resource)
                if command == ["scripts/flate.sh", "test"]:
                    self.assertFalse((workspace / "deleted-upstream.yaml").exists())
                    self.assertIn(image, (workspace / target["manifest"]).read_text())
                    self.assertEqual(timeout, 900)
                if command[:2] == ["kustomize", "build"]:
                    return (workspace / target["manifest"]).read_text()
                if command[:3] == ["jj", "diff", "--name-only"]:
                    return target["manifest"]
                if command[:3] == ["kubectl", "get", "kustomization"]:
                    return json.dumps({"status": {"lastAppliedRevision": "main@sha1:" + revision,
                                                  "conditions": [{"type": "Ready", "status": "True"}]}})
                if command[:3] == ["kubectl", "get", "pods"]:
                    return json.dumps({"items": [{"metadata": {"name": "preview-123"},
                                                  "spec": {"containers": [{"image": image}]},
                                                  "status": {"containerStatuses": [{"ready": True, "imageID": image}]}}]})
                return ""

            with patch.object(admin, "Path", side_effect=path), \
                    patch.object(admin, "api", return_value={"status": "dispatched", "payload": payload}) as api, \
                    patch.object(admin, "validate", return_value=target) as validate, \
                    patch.object(admin, "verify_registry"), \
                    patch.object(admin, "run", side_effect=run) as commands, \
                    patch.object(admin.subprocess, "run", return_value=Mock(returncode=0)), \
                    patch.object(admin, "smoke_check") as smoke:
                admin.execute("a" * 64)
            validate.assert_has_calls([call(payload, ANY), call(payload, ANY)])
            self.assertIn(call(["scripts/flate.sh", "test"], workspace, ANY, timeout=900), commands.call_args_list)
            self.assertIn(call(["jj", "bookmark", "set", "main", "-r", revision], workspace, ANY), commands.call_args_list)
            self.assertEqual(sum(entry.args[0][:3] == ["jj", "git", "clone"] for entry in commands.call_args_list), 1)
            self.assertNotIn("/workspace/cogito", repr(commands.call_args_list))
            smoke.assert_called_once_with("coding", "preview-123", "/", workspace, ANY)
            self.assertEqual(api.call_args_list[-1].args[1]["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
