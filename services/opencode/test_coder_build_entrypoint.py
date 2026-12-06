"""Guards for native-first coder build documentation and the optional image boundary."""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOST = (ROOT / "services/opencode/README.md").read_text()
HANDOFF = (ROOT / "services/opencode/handoff/README.md").read_text()
CODING = (ROOT / "kubernetes/apps/coding/opencode-coding/README.md").read_text()
CPU = (ROOT / "services/cpu-glibc-build/README.md").read_text()
GFX = (ROOT / "services/gfx1201-build/README.md").read_text()

SECTION = HOST.split("### Ordinary native builds start here", 1)[1].split(
    "### Optional image builds and rollout", 1)[0]
BLOCK = SECTION.split("```sh\n", 1)[1].split("\n```", 1)[0]
FLAT = " ".join(SECTION.split())


class NativeFirst(unittest.TestCase):
    def test_generic_native_example(self):
        self.assertIn("cd '/workspace/worktrees/your-project' &&", BLOCK)
        self.assertIn("mkdir -p build &&", BLOCK)
        self.assertIn("cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release &&", BLOCK)
        self.assertIn("cmake --build build --parallel 2 &&", BLOCK)
        self.assertIn("ctest --test-dir build --output-on-failure", BLOCK)
        for forbidden in ("<your-project>", "status=$?", "cat build", "echo ", "2>&1",
                          "buildctl", "dockerfile", "--output type=local", "bazel", "clang"):
            self.assertNotIn(forbidden, BLOCK)

    def test_native_example_is_shell_valid_and_failure_gated(self):
        check = subprocess.run(["sh", "-n"], input=BLOCK, text=True, capture_output=True)
        self.assertEqual(check.returncode, 0, check.stderr)
        chained = " ".join(BLOCK.split())
        self.assertEqual(chained.count("&&"), 4)

    def test_live_foreground_output_is_explained(self):
        self.assertIn("Output stays live in the foreground", FLAT)
        self.assertIn("stops at the first", FLAT)
        self.assertIn("redirect logs separately if needed", FLAT)

    def test_system_tools_and_writable_workspace(self):
        for token in ("GCC/G++ through `build-base`", "CMake/CTest `4.2.3-r0`",
                      "Ninja `1.13.2-r1`", "Python 3", "make", "read-only root filesystem",
                      "writable persistent `/workspace`", "Mise is present"):
            self.assertIn(token, FLAT)

    def test_no_claimed_or_installed_extra_toolchain(self):
        self.assertIn("Do not assume Clang/LLVM, Bazel or", FLAT)
        self.assertIn("do not install tools merely to make", FLAT)
        self.assertIn("musl compatibility", FLAT)
        self.assertIn("admin provisioning request", FLAT)
        self.assertIn("closed inbox catalogue cannot express arbitrary dependencies", FLAT)
        self.assertIn("does not create a gateway or new API", FLAT)

    def test_foreground_logs_cancel_and_main_resources(self):
        self.assertIn("foreground", FLAT)
        self.assertIn("interrupt", FLAT)
        self.assertIn("requests 8 CPU/16Gi", FLAT)
        self.assertIn("no CPU limit", FLAT)
        self.assertIn("64Gi memory", FLAT)
        self.assertIn("Remote executor budgets belong only to the optional image section", FLAT)

    def test_compatibility_gap_is_not_an_unconditional_base_change(self):
        self.assertIn("`execinfo.h`", FLAT)
        self.assertIn("not permission to change the image base", FLAT)
        self.assertIn("unconditional glibc requirement", FLAT)
        self.assertIn("supported options first", FLAT)

    def test_fetch_wording_is_ref_only(self):
        self.assertIn("`jj git fetch --remote origin` updates remote refs only", FLAT)
        self.assertIn("`jj file show -r main@origin services/opencode/README.md`", FLAT)
        self.assertIn("Do not rebase, edit or reset unrelated coder work", FLAT)
        self.assertIn("Ordinary native builds do not require a Cogito clone", FLAT)

    def test_no_deployment_or_configmap_steps_in_native_section(self):
        for forbidden in ("kubectl apply", "flux reconcile", "profileNotes", "jj git push"):
            self.assertNotIn(forbidden, SECTION)


class OptionalImageBoundary(unittest.TestCase):
    def test_image_builds_are_explicitly_optional(self):
        self.assertIn("### Optional image builds and rollout", HOST)
        optional = HOST.split("### Optional image builds and rollout", 1)[1]
        self.assertIn("This subsection covers a user-requested **image** build", optional)
        self.assertIn("BuildKit pod over mTLS", optional)
        self.assertIn("`/etc/opencode/coding/client.py`", optional)
        self.assertIn("only for a user-requested **image** build", HANDOFF)
        self.assertIn("only for a user-requested image build or", CODING)

    def test_native_entrypoint_is_linked_from_coder_docs(self):
        self.assertIn("### Ordinary native builds start here", HOST)
        self.assertIn("Ordinary native builds start here", " ".join(HANDOFF.split()))
        self.assertIn("Ordinary native builds start here", CODING)
        self.assertIn("jj file show -r main@origin services/opencode/README.md", CODING)

    def test_diagnostics_stay_retired(self):
        for doc in (CPU, GFX):
            self.assertIn("Retired diagnostic recipe", doc)
            self.assertIn("not the default", doc)
            self.assertIn("never started automatically", doc)


if __name__ == "__main__":
    unittest.main()
