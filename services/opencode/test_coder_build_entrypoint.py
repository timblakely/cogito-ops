"""Guards for the documented ordinary coder-owned BuildKit entrypoint."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOST_README = (ROOT / "services/opencode/README.md").read_text()
HANDOFF = (ROOT / "services/opencode/handoff/README.md").read_text()
CODING = (ROOT / "kubernetes/apps/coding/opencode-coding/README.md").read_text()
CPU = (ROOT / "services/cpu-glibc-build/README.md").read_text()
GFX = (ROOT / "services/gfx1201-build/README.md").read_text()

SECTION = HOST_README.split("### Ordinary coder-owned builds (start here)", 1)[1].split(
    "The shared host image does not collapse", 1)[0]
BLOCK = SECTION.split("```sh\n", 1)[1].split("\n```", 1)[0]
FLAT = " ".join(SECTION.split())


class OrdinaryBuildCommand(unittest.TestCase):
    def test_exact_existing_tls_endpoint_and_local_output(self):
        self.assertIn("--addr tcp://coding-buildkit.coding.svc.cluster.local:1234", BLOCK)
        self.assertIn("--tlscacert /var/run/secrets/coding-buildkit/ca.crt", BLOCK)
        self.assertIn("--tlscert /var/run/secrets/coding-buildkit/tls.crt", BLOCK)
        self.assertIn("--tlskey /var/run/secrets/coding-buildkit/tls.key", BLOCK)
        self.assertIn("build --frontend dockerfile.v0", BLOCK)
        self.assertIn("--local context=. --local dockerfile=.", BLOCK)
        self.assertIn("--opt platform=linux/amd64", BLOCK)
        self.assertIn("--progress plain", BLOCK)
        self.assertIn('--output type=local,dest="$out"', BLOCK)

    def test_exit_status_and_logs_are_from_buildctl(self):
        self.assertIn('> "$out/build.log" 2>&1', BLOCK)
        self.assertIn("status=$?", BLOCK)
        self.assertIn('cat "$out/build.log"', BLOCK)
        self.assertIn('echo "buildctl exit=$status"', BLOCK)

    def test_no_push_receipt_broker_or_admin_route(self):
        for forbidden in ("--push", "client.py", "broker", "--recipe", "kubectl",
                          "flux ", "rollout"):
            self.assertNotIn(forbidden, BLOCK)

    def test_nonbuild_handshake_uses_the_same_flags(self):
        handshake = SECTION.split("Use a non-build connectivity check", 1)[1].split(
            "Put tests", 1)[0]
        self.assertIn("debug workers", handshake)
        self.assertIn("--tlscacert /var/run/secrets/coding-buildkit/ca.crt", handshake)

    def test_tests_are_buildtime_and_cancel_is_client_side(self):
        self.assertIn("Dockerfile `RUN`", SECTION)
        self.assertIn("`RUN` is build time", SECTION)
        self.assertIn("Interrupt the foreground `buildctl`", SECTION)
        self.assertIn("no Job or executor", SECTION)


class ResourceAndTrustBoundary(unittest.TestCase):
    def test_executor_and_sandbox_budgets_are_distinguished(self):
        for token in ("request 1 CPU/2Gi", "limit 4 CPU/8Gi", "25Gi cache",
                      "requests 8 CPU/16Gi", "no CPU limit", "64Gi memory limit"):
            self.assertIn(token, FLAT)

    def test_trust_domain_is_described_without_admin_or_host_access(self):
        for token in ("rootless user namespace", "no-process-sandbox",
                      "Unconfined seccomp/AppArmor", "no agent workspace",
                      "host socket", "admin credential", "private network"):
            self.assertIn(token, FLAT)


class DiscoverabilityAndRetirement(unittest.TestCase):
    def test_entrypoint_is_linked_from_all_coder_facing_docs(self):
        self.assertIn("### Ordinary coder-owned builds (start here)", HOST_README)
        self.assertIn('[`services/opencode/README.md`](../README.md)', HANDOFF)
        self.assertIn("Ordinary coder-owned builds", CODING)
        self.assertIn("/workspace/worktrees/cogito-sharedprofiles/services/opencode/README.md",
                      HOST_README)
        self.assertIn("/workspace/worktrees/cogito-sharedprofiles/...", CODING)

    def test_diagnostics_are_retired_not_autostarted(self):
        for doc in (CPU, GFX):
            self.assertIn("Retired diagnostic recipe", doc)
            self.assertIn("not the default", doc)
            self.assertIn("never started automatically", doc)
        self.assertIn("cancelled", GFX)

    def test_no_configmap_or_profile_note_publishing_instruction(self):
        for forbidden in ("profileNotes", "kubectl apply", "flux reconcile"):
            self.assertNotIn(forbidden, SECTION)


if __name__ == "__main__":
    unittest.main()
