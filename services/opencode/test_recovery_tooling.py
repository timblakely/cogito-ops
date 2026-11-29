"""Behavior tests for the recovery track helpers. Everything runs against
fake op/secret-tool/curl/paseo stubs in a throwaway PATH; no real secrets,
no network, no cluster contact. The image build separately smoke-tests the
real pinned binaries."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

RECOVERY = Path(__file__).resolve().parent / "recovery"
HELPER = RECOVERY / "op-headless"
CHECKPOINT = RECOVERY / "recovery-checkpoint.sh"

ENV_TOKEN = "ops_env_token_not_real_0001"
FILE_TOKEN = "ops_file_token_not_real_0002"
DEFAULT_TOKEN = "ops_default_token_not_real_03"
KEYRING_TOKEN = "ops_keyring_token_not_real_04"
FAKE_BIN_DIR = str(Path(sys.executable).parent)


class Harness(unittest.TestCase):
    """Per-test tmpdir with a fake op that records the token it received."""

    def setUp(self):
        if not shutil.which("sh"):
            self.skipTest("sh unavailable")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self._write_fake_op()
        self.env = dict(os.environ)
        self.env.update({
            "PATH": f"{self.bin}:{FAKE_BIN_DIR}:/usr/bin:/bin",
            "HOME": str(self.base / "home"),
        })
        (self.base / "home").mkdir()
        for var in ("OP_SERVICE_ACCOUNT_TOKEN", "OP_SERVICE_ACCOUNT_TOKEN_FILE",
                    "OP_HEADLESS_TOKEN_FILE", "OP_HEADLESS_OP_BIN",
                    "DBUS_SESSION_BUS_ADDRESS", "KUBECONFIG"):
            self.env.pop(var, None)

    def _write_fake_op(self, name="op"):
        fake = self.bin / name
        fake.write_text(
            "#!/bin/sh\n"
            f'printf \'%s\' "${{OP_SERVICE_ACCOUNT_TOKEN-UNSET}}" > "{self.base}/token.txt"\n'
            f'printf \'%s\\n\' "${{OP_BIOMETRIC_UNLOCK_ENABLED-missing}}" > "{self.base}/bio.txt"\n'
            f'printf \'%s\\n\' "$*" >> "{self.base}/calls.txt"\n'
            "echo 2.42.0-fake\n")
        fake.chmod(0o755)
        return fake

    def _secret_tool(self, output, rc=0):
        fake = self.bin / "secret-tool"
        fake.write_text(f"#!/bin/sh\nprintf '%s\\n' '{output}'\nexit {rc}\n")
        fake.chmod(0o755)

    def _token_file(self, token):
        path = self.base / "sa-token"
        path.write_text(token + "\n")
        path.chmod(0o600)
        return path

    def spawn(self, script, *args, **kw):
        env = dict(self.env)
        env.update(kw.pop("env", {}))
        return subprocess.run([str(script), *args], env=env, cwd=self.base,
                              capture_output=True, text=True, timeout=60, **kw)

    def seen_token(self):
        path = self.base / "token.txt"
        return path.read_text() if path.exists() else None

    def helper(self, *args, **kw):
        return self.spawn(HELPER, *args, **kw)


class OpHeadlessTests(Harness):
    def test_environment_token_wins_and_reaches_only_child_env(self):
        self._token_file(FILE_TOKEN)  # lower-priority source must be ignored
        proc = self.helper("--version", env={"OP_SERVICE_ACCOUNT_TOKEN": ENV_TOKEN,
                                             "OP_HEADLESS_OP_BIN": str(self.bin / "op")})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.seen_token(), ENV_TOKEN)
        self.assertEqual((self.base / "bio.txt").read_text().strip(), "false")
        self.assertNotIn(ENV_TOKEN, proc.stdout + proc.stderr)

    def test_explicit_token_file_used_when_env_empty(self):
        proc = self.helper("--version", env={
            "OP_SERVICE_ACCOUNT_TOKEN_FILE": str(self._token_file(FILE_TOKEN)),
            "OP_HEADLESS_OP_BIN": str(self.bin / "op")})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.seen_token(), FILE_TOKEN)

    def test_default_token_file_discovered_via_override(self):
        # /var/run is not writable in tests, so exercise the same branch by
        # overriding the default location variable.
        proc = self.helper("--version", env={
            "OP_HEADLESS_TOKEN_FILE": str(self._token_file(DEFAULT_TOKEN)),
            "OP_HEADLESS_OP_BIN": str(self.bin / "op")})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.seen_token(), DEFAULT_TOKEN)

    def test_file_token_is_never_passed_to_env_as_an_argument(self):
        env_command = self.bin / "env"
        env_command.write_text("#!/bin/sh\nexit 99\n")
        env_command.chmod(0o755)
        proc = self.helper("--version", env={
            "OP_SERVICE_ACCOUNT_TOKEN_FILE": str(self._token_file(FILE_TOKEN)),
            "OP_HEADLESS_OP_BIN": str(self.bin / "op")})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.seen_token(), FILE_TOKEN)
        self.assertEqual((self.base / "calls.txt").read_text().strip(), "--version")

    def test_personal_session_token_is_rejected(self):
        proc = self.helper("--version", env={
            "OP_SERVICE_ACCOUNT_TOKEN": "not-a-service-account-token",
            "OP_HEADLESS_OP_BIN": str(self.bin / "op")})
        self.assertEqual(proc.returncode, 3)
        self.assertIn("service-account token", proc.stderr)
        self.assertFalse((self.base / "calls.txt").exists())

    def test_keyring_used_when_files_absent_and_bus_present(self):
        self._secret_tool(KEYRING_TOKEN)
        proc = self.helper("--version", env={
            "DBUS_SESSION_BUS_ADDRESS": ":test",
            "OP_HEADLESS_TOKEN_FILE": str(self.base / "absent"),
            "OP_HEADLESS_OP_BIN": str(self.bin / "op")})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.seen_token(), KEYRING_TOKEN)

    def test_keyring_skipped_without_session_bus_fails_closed(self):
        self._secret_tool(KEYRING_TOKEN)
        proc = self.helper("--version", env={"OP_HEADLESS_TOKEN_FILE": str(self.base / "absent")})
        self.assertEqual(proc.returncode, 3)
        self.assertIn("no session bus", proc.stderr)
        self.assertFalse((self.base / "calls.txt").exists())

    def test_no_source_fails_closed_without_calling_op(self):
        proc = self.helper("--item", "get", "whatever",
                           env={"OP_HEADLESS_TOKEN_FILE": str(self.base / "absent")})
        self.assertEqual(proc.returncode, 3)
        self.assertIn("failing closed", proc.stderr)
        for hint in ("OP_SERVICE_ACCOUNT_TOKEN", "OP_SERVICE_ACCOUNT_TOKEN_FILE",
                     "1password-service-account"):
            self.assertIn(hint, proc.stderr)
        self.assertFalse((self.base / "calls.txt").exists())

    def test_signin_refused_even_with_token(self):
        proc = self.helper("signin", "--profile", "x", env={
            "OP_SERVICE_ACCOUNT_TOKEN": ENV_TOKEN,
            "OP_HEADLESS_OP_BIN": str(self.bin / "op")})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("signin", proc.stderr)
        self.assertFalse((self.base / "calls.txt").exists())

    def test_bad_token_file_shape_fails_closed(self):
        tiny = self.base / "tiny"
        tiny.write_text("ops")  # below minimum length
        tiny.chmod(0o600)
        proc = self.helper("--version", env={"OP_SERVICE_ACCOUNT_TOKEN_FILE": str(tiny)})
        self.assertEqual(proc.returncode, 3)
        self.assertIn("OP_SERVICE_ACCOUNT_TOKEN_FILE", proc.stderr)
        self.assertNotIn("ops\n", proc.stderr + proc.stdout)

    @unittest.skipIf(Path("/usr/local/bin/op").exists() or Path("/usr/bin/op").exists(),
                     "a real op binary is installed at a scanned location")
    def test_missing_op_binary_fails_closed_never_installs(self):
        (self.bin / "op").unlink()
        proc = self.helper("--version", env={"OP_SERVICE_ACCOUNT_TOKEN": ENV_TOKEN})
        self.assertEqual(proc.returncode, 3)
        self.assertIn("op CLI not found", proc.stderr)


class RecoveryCheckpointTests(Harness):
    def setUp(self):
        super().setUp()
        shutil.copy(HELPER, self.bin / "op-headless")
        fake_curl = self.bin / "curl"
        fake_curl.write_text("#!/bin/sh\necho 401\n")
        fake_curl.chmod(0o755)
        self.journal = self.base / "journal.jsonl"
        self.checkpoint_env = {
            "RECOVERY_JOURNAL": str(self.journal),
            "RECOVERY_WORKSPACE": str(self.base / "ws"),
            "OP_HEADLESS_OP_BIN": str(self.bin / "op"),
        }

    def _entries(self):
        lines = self.journal.read_text().splitlines()
        for line in lines:  # must be valid JSONL
            json.loads(line)
        return [json.loads(line) for line in lines]

    def _section(self, entries, name):
        return next(s for e in entries for s in e["sections"] if s["section"] == name)

    def test_blocked_without_token_source_records_provisioning(self):
        self.checkpoint_env["OP_HEADLESS_TOKEN_FILE"] = str(self.base / "absent")
        proc = self.spawn(CHECKPOINT, env=self.checkpoint_env)
        self.assertEqual(proc.returncode, 0)  # record mode is honest, not gating
        self.assertIn("RECOVERY_CHECKPOINT blocked", proc.stdout)
        self.assertIn("/var/run/secrets/opencode-1password/token", proc.stdout)
        # The remediation must name the declarative admin source, not tell
        # anyone to hand-project a token file or log in interactively.
        self.assertIn("ExternalSecret/llm/opencode-1password", proc.stdout)
        self.assertNotIn("op signin", proc.stdout + proc.stderr)
        entries = self._entries()
        self.assertEqual(entries[-1]["overall"], "blocked")
        self.assertEqual(self._section(entries, "op-credentials")["status"], "FAIL")

    def test_gate_blocks_when_unrecovery_ready(self):
        self.checkpoint_env["OP_HEADLESS_TOKEN_FILE"] = str(self.base / "absent")
        proc = self.spawn(CHECKPOINT, "--gate", env=self.checkpoint_env)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("GATE: blocked", proc.stderr)
        self.assertEqual(self._entries()[-1]["overall"], "blocked")

    def test_passes_with_working_token_source(self):
        self.checkpoint_env["OP_SERVICE_ACCOUNT_TOKEN"] = ENV_TOKEN
        self.checkpoint_env["KUBECONFIG"] = str(self._token_file("kubeconfig-placeholder"))
        proc = self.spawn(CHECKPOINT, "--gate", env=self.checkpoint_env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("RECOVERY_CHECKPOINT ok", proc.stdout)
        entries = self._entries()
        self.assertEqual(self._section(entries, "op-credentials")["status"], "PASS")
        self.assertEqual(self._section(entries, "opencode-server")["status"], "PASS")
        self.assertEqual(self._section(entries, "kubeconfig")["status"], "PASS")
        self.assertNotIn(ENV_TOKEN, proc.stdout + proc.stderr)

    def test_appends_one_line_per_run_and_rejects_bad_args(self):
        self.checkpoint_env["OP_HEADLESS_TOKEN_FILE"] = str(self.base / "absent")
        self.spawn(CHECKPOINT, env=self.checkpoint_env)
        self.spawn(CHECKPOINT, env=self.checkpoint_env)
        self.assertEqual(len(self._entries()), 2)
        proc = self.spawn(CHECKPOINT, "--nonsense", env=self.checkpoint_env)
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
