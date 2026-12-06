"""Guards for the bounded, build-only gfx1201 reference diagnostic."""

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
RECIPE = ROOT / "services/gfx1201-build"
DOCKERFILE = (RECIPE / "Dockerfile").read_text()
UPSTREAM = (RECIPE / "Dockerfile.upstream").read_text()
BUILD = (RECIPE / "build.sh").read_text()
STEP_FFMPEG = (RECIPE / "step-ffmpeg.sh").read_text()
STEP_LLVM = (RECIPE / "step-llvm.sh").read_text()
STEP_BUILD = (RECIPE / "step-build.sh").read_text()
STEP_TEST = (RECIPE / "step-test.sh").read_text()
JOB = yaml.safe_load((RECIPE / "job.yaml").read_text())
PVC = yaml.safe_load((RECIPE / "pvc.yaml").read_text())
SPEC = JOB["spec"]["template"]["spec"]
CONTAINER = SPEC["containers"][0]
RESOURCES = CONTAINER["resources"]

SOURCE = "e3be3111cc8e89ad06dc19a06200b8a941b728c6"
ROCM = "sha256:5ed1362ea542a928651e4c710b44024ebe98870f74159cb70f0265aec8ef0abe"
UBUNTU = "sha256:b7521181b30c566b297c6b60a0a59124213353c05552c67c76285ffef2866486"
PATCH_SHA = "e31a868975ffb21e30a394c8da0934f1440993c9214c9150be1db0696af31ce9"
REFERENCE_SHA = "6f9ef3b285145ae27df98c7d2b1b8ce4c4479e297b5e49d735f246ab820c4d57"


class ReferenceFidelity(unittest.TestCase):
    def test_vendored_upstream_is_the_pinned_reference(self):
        import hashlib
        self.assertEqual(hashlib.sha256(UPSTREAM.encode()).hexdigest(), REFERENCE_SHA)
        self.assertEqual(SOURCE, "e3be3111cc8e89ad06dc19a06200b8a941b728c6")

    def test_bases_and_build_knobs_are_pinned(self):
        self.assertIn(f"ARG ROCM_AMD64={ROCM}", DOCKERFILE)
        self.assertIn(f"ARG UBUNTU_AMD64={UBUNTU}", DOCKERFILE)
        self.assertIn(f"ARG REV={SOURCE}", DOCKERFILE)
        self.assertIn("ARG JOBS=2", DOCKERFILE)
        self.assertIn("ARG GPU_TARGETS=gfx1201", DOCKERFILE)
        self.assertIn("--opt build-arg:JOBS=2", BUILD)
        self.assertIn("--opt build-arg:GPU_TARGETS=gfx1201", BUILD)
        self.assertIn("--opt target=export", BUILD)
        self.assertIn('--local dockerfile="$context"', BUILD)
        self.assertIn('cp /scripts/Dockerfile "$context/Dockerfile"', BUILD)
        self.assertIn('rm -rf "$context/src" "$scripts" /scratch/artifacts', BUILD)

    def test_hip_and_device_target_are_explicit(self):
        self.assertIn("-DRAD_WITH_HIP=ON", STEP_BUILD)
        self.assertIn('-DRAD_GPU_TARGETS=${GPU_TARGETS}', STEP_BUILD)
        self.assertIn("-DRAD_HIP_VOPD_REPEATABLE=ON", STEP_BUILD)
        self.assertIn("-DCMAKE_HIP_COMPILER=/opt/rocm-repeatable/lib/llvm/bin/clang++", STEP_BUILD)
        self.assertIn("-DCMAKE_HIP_COMPILER_ROCM_ROOT=/opt/rocm", STEP_BUILD)
        self.assertIn("-DCMAKE_HIP_FLAGS=--rocm-path=/opt/rocm", STEP_BUILD)
        self.assertNotIn("--offload-compress", DOCKERFILE + STEP_BUILD)

    def test_patch_is_byte_verified_before_it_is_applied(self):
        self.assertIn(f"PATCH_SHA={PATCH_SHA}", STEP_LLVM)
        self.assertIn("llvm-patch-verify", STEP_LLVM)
        self.assertIn("llvm-apply", STEP_LLVM)
        self.assertLess(STEP_LLVM.index("llvm-patch-verify"), STEP_LLVM.index("llvm-apply"))
        self.assertIn("llvm-clang-revision.txt", STEP_LLVM)
        self.assertIn("ROCm/llvm-project.git", STEP_LLVM)

    def test_step_recording_is_in_process(self):
        for script in (STEP_FFMPEG, STEP_LLVM, STEP_BUILD, STEP_TEST):
            self.assertIn('name=$1; shift', script)
            self.assertIn('"/artifacts/$name.log"', script)
            self.assertNotIn('capture.sh', script)

    def test_llvm_gate_and_ctest_are_the_reference_ones(self):
        self.assertIn("bash /src/docker/llvm-check.sh /build", STEP_TEST)
        self.assertIn("-LE 'gpu|oot|parity'", STEP_TEST)
        self.assertIn("--output-junit /artifacts/ctest-junit.xml", STEP_TEST)
        self.assertIn("test-exclusions.txt", STEP_TEST)
        for forbidden in ("TEST_EXCLUDE=", "TEST_CPU_BUDGET_SCALE=1"):
            self.assertNotIn(forbidden, STEP_TEST)

    def test_no_source_edits_and_no_prohibited_work(self):
        blob = DOCKERFILE + BUILD + STEP_LLVM + STEP_BUILD + STEP_TEST
        for forbidden in ("sed -i", "patch -p", "--device", "/dev/kfd", "/dev/dri",
                          "docker push", "--push", "hf download", "huggingface",
                          "ssh ", "curl -fsSL https://huggingface"):
            self.assertNotIn(forbidden, blob)
        self.assertIn("git -C /llvm-project apply /tmp/llvm-vopd-pairing.patch", STEP_LLVM)


class JobBounds(unittest.TestCase):
    def test_resources_match_the_authorised_shape(self):
        self.assertEqual(RESOURCES["requests"]["cpu"], "8")
        self.assertEqual(RESOURCES["limits"]["cpu"], "8")
        self.assertEqual(RESOURCES["requests"]["memory"], "16Gi")
        self.assertEqual(RESOURCES["limits"]["memory"], "32Gi")
        self.assertEqual(RESOURCES["limits"]["ephemeral-storage"], "2Gi")

    def test_deadline_retries_and_identity(self):
        self.assertEqual(JOB["spec"]["backoffLimit"], 0)
        self.assertEqual(JOB["spec"]["activeDeadlineSeconds"], 28800)
        self.assertFalse(SPEC["automountServiceAccountToken"])
        self.assertEqual(SPEC["restartPolicy"], "Never")
        self.assertEqual(SPEC["priorityClassName"], "llmkube-batch")
        self.assertEqual(SPEC["preemptionPolicy"], "Never")

    def test_placement_and_storage_are_dedicated(self):
        self.assertEqual(SPEC["nodeSelector"], {
            "kubernetes.io/hostname": "kristeva", "kubernetes.io/arch": "amd64"})
        self.assertEqual(PVC["spec"]["resources"]["requests"]["storage"], "100Gi")
        self.assertEqual(PVC["spec"]["accessModes"], ["ReadWriteOnce"])
        self.assertEqual(PVC["metadata"]["name"], "gfx1201-build-cache")
        mounts = {m["name"]: m["mountPath"] for m in CONTAINER["volumeMounts"]}
        self.assertEqual(mounts, {"scripts": "/scripts", "scratch": "/scratch"})
        volumes = {v["name"]: v for v in SPEC["volumes"]}
        self.assertEqual(volumes["scratch"]["persistentVolumeClaim"]["claimName"],
                         "gfx1201-build-cache")
        self.assertNotIn("hostPath", str(SPEC["volumes"]))
        self.assertNotIn("secret", str(SPEC["volumes"]))

    def test_privilege_is_the_existing_dedicated_buildkit_pattern(self):
        security = CONTAINER["securityContext"]
        self.assertTrue(security["privileged"])
        self.assertEqual(security["runAsUser"], 0)
        self.assertEqual(CONTAINER["image"],
                         "docker.io/moby/buildkit:v0.26.2@sha256:2be0a5be7ae3cd9268f6836782e9690cce7bc4124142f7700f1641af5ccca8de")
        self.assertEqual(CONTAINER["command"], ["/bin/sh", "/scripts/build.sh"])


RERUN = (RECIPE / "rerun/rerun.sh").read_text()
STEP_TEST_FIXED = (RECIPE / "test-scripts/step-test.sh").read_text()
FINALIZE_FIXED = (RECIPE / "test-scripts/finalize.sh").read_text()


class TestStageHarness(unittest.TestCase):
    def setUp(self):
        import os
        import tempfile
        self.root = Path(tempfile.mkdtemp(prefix="gfx1201-harness-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, True))
        self.bin = self.root / "bin"
        self.artifacts = self.root / "artifacts"
        self.bin.mkdir()
        self.artifacts.mkdir()
        mock = self.bin / "ctest"
        mock.write_text(
            "#!/bin/sh\n"
            'printf "%s\\n" "$*" > "$CTEST_ARGV"\n'
            'if [ -n "${RAD_TEST_CPU_BUDGET_SCALE+x}" ]; then\n'
            '  printf "set:%s\\n" "$RAD_TEST_CPU_BUDGET_SCALE" > "$CTEST_ENV"\n'
            "else\n"
            '  printf "absent\\n" > "$CTEST_ENV"\n'
            "fi\n"
            "exit 7\n"
        )
        mock.chmod(0o755)
        (self.root / "step.sh").write_text(
            "#!/bin/bash\nset -u\n"
            "unset RAD_TEST_CPU_BUDGET_SCALE 2>/dev/null || true\n"
            '. "$1"\n'
            "record ctest ctest_host\n"
            'printf "DONE\\n"\n'
        )
        defs = STEP_TEST_FIXED.split("record llvm-check llvm_check")[0].replace(
            "/artifacts", str(self.artifacts))
        (self.root / "defs.sh").write_text(defs)
        self.env = {
            k: v for k, v in __import__("os").environ.items()
            if k not in ("TEST_CPU_BUDGET_SCALE", "RAD_TEST_CPU_BUDGET_SCALE")
        }
        self.env.update({
            "PATH": f"{self.bin}:{self.env.get('PATH', '/usr/bin:/bin')}",
            "JOBS": "2",
            "CTEST_ARGV": str(self.root / "argv"),
            "CTEST_ENV": str(self.root / "env"),
        })

    def run_stage(self):
        import subprocess
        return subprocess.run(
            ["bash", str(self.root / "step.sh"), str(self.root / "defs.sh")],
            env=self.env, capture_output=True, text=True, timeout=60,
        )

    def test_ctest_runs_with_budget_env_absent_and_exit_seven_preserved(self):
        result = self.run_stage()
        self.assertIn("DONE", result.stdout, result.stderr)
        self.assertEqual((self.artifacts / "ctest.exit").read_text().strip(), "7") if (
            self.artifacts / "ctest.exit"
        ).exists() else self.fail("ctest.exit was not written")
        argv = (self.root / "argv").read_text()
        self.assertIn("-LE gpu|oot|parity", argv)
        self.assertIn(f"--output-junit {self.artifacts}/ctest-junit.xml", argv)
        self.assertEqual((self.root / "env").read_text().strip(), "absent")

    def test_supplied_override_is_applied_explicitly(self):
        self.env["TEST_CPU_BUDGET_SCALE"] = "2.5"
        result = self.run_stage()
        self.assertIn("DONE", result.stdout, result.stderr)
        self.assertEqual((self.root / "env").read_text().strip(), "set:2.5")
        self.assertEqual((self.artifacts / "ctest.exit").read_text().strip(), "7")


class FinalizeGateHarness(unittest.TestCase):
    def setUp(self):
        import os
        import tempfile
        self.root = Path(tempfile.mkdtemp(prefix="gfx1201-finalize-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, True))
        script = FINALIZE_FIXED.replace("/artifacts", str(self.root))
        (self.root / "finalize.sh").write_text(script)

    def run_finalize(self):
        import subprocess
        return subprocess.run(["bash", str(self.root / "finalize.sh")],
                              capture_output=True, text=True, timeout=60)

    def empty_evidence(self):
        for name in ("source.txt", "source-files.sha256", "CMakeCache.txt",
                     "configure-proof.txt", "toolchain.txt", "artifact-inventory.txt",
                     "llvm-check.log", "test-exclusions.txt", "ctest.log", "ctest-junit.xml"):
            (self.root / name).write_text("evidence\n")
        (self.root / "configure-proof.txt").write_text("RAD_GPU_TARGETS:STRING=gfx1201\n")
        (self.root / "artifact-inventory.txt").write_text(
            "/build/libr4d_hy4flash/libr4d_hy4flash.so\n"
            "/build/libr4d_hy4flash/CMakeFiles/libr4d_hy4flash.dir/r4d_hc_bf16.hip.o\n")

    def test_missing_exits_fail_closed(self):
        self.empty_evidence()
        result = self.run_finalize()
        self.assertEqual(result.returncode, 0)
        gates = (self.root / "gate-failures.txt").read_text()
        self.assertIn("MISSING_EXIT", gates)
        self.assertEqual((self.root / "export-gate.exit").read_text().strip(), "1")

    def test_architecture_unproven_fails_closed_even_with_all_zero_exits(self):
        self.empty_evidence()
        exits = [f"ffmpeg/{f}.exit" for f in ("ffmpeg-fetch", "ffmpeg-checksum", "ffmpeg-extract",
                 "ffmpeg-configure", "ffmpeg-make", "ffmpeg-install", "ffmpeg-docs")]
        exits += [f"llvm/{f}.exit" for f in ("llvm-fetch", "llvm-patch-verify", "llvm-apply",
                  "llvm-configure", "llvm-build", "llvm-export")]
        exits += ["shadow-setup.exit", "configure.exit", "build.exit", "install.exit",
                  "llvm-check.exit", "ctest.exit"]
        for name in exits:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("0\n")
        result = self.run_finalize()
        self.assertEqual(result.returncode, 0)
        gates = (self.root / "gate-failures.txt").read_text()
        self.assertIn("ARCHITECTURE_UNPROVEN_NO_GFX1201_CODE_OBJECT", gates)
        self.assertEqual((self.root / "export-gate.exit").read_text().strip(), "1")
        self.assertIn("architecture_verification=unproven",
                      (self.root / "gfx1201-proof.txt").read_text())

    def test_non_integer_infrastructure_exit_is_rejected(self):
        self.empty_evidence()
        for name in ("ffmpeg/ffmpeg-fetch.exit", "llvm/llvm-fetch.exit", "configure.exit",
                     "llvm-check.exit", "ctest.exit"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("0\n")
        (self.root / "configure.exit").write_text("nan\n")
        self.run_finalize()
        self.assertIn("NON_INTEGER_EXIT", (self.root / "gate-failures.txt").read_text())


class CorrectedRecipeGuards(unittest.TestCase):
    def test_no_override_keeps_env_absent_and_argv_exact(self):
        self.assertIn('unset RAD_TEST_CPU_BUDGET_SCALE', STEP_TEST_FIXED)
        self.assertIn('-LE \'gpu|oot|parity\'', STEP_TEST_FIXED)
        self.assertIn('--output-junit /artifacts/ctest-junit.xml', STEP_TEST_FIXED)
        self.assertNotIn('RAD_TEST_CPU_BUDGET_SCALE="${TEST_CPU_BUDGET_SCALE}"', STEP_TEST_FIXED)

    def test_finalizer_requirements(self):
        for token in ("MISSING_EXIT", "NON_INTEGER_EXIT", "NONZERO_INFRA_EXIT",
                      "MISSING_EVIDENCE", "ARCHITECTURE_UNPROVEN_NO_GFX1201_CODE_OBJECT",
                      "OBJDUMP=/opt/rocm/lib/llvm/bin/llvm-objdump", '"$OBJDUMP" --offloading',
                      "gfx1201-proof.txt", "export-gate.exit",
                      "ctest-junit.xml", "Job Complete and buildctl export success"):
            self.assertIn(token, FINALIZE_FIXED)

    def test_rerun_preserves_heavy_context_digests(self):
        self.assertIn('cp /scripts/*.sh /scripts/Dockerfile /scripts/Dockerfile.upstream "$scripts/"', RERUN)
        self.assertIn('cp /scripts/Dockerfile "$context/Dockerfile"', RERUN)
        self.assertLess(RERUN.index('cp /scripts/Dockerfile "$context/Dockerfile"'),
                        RERUN.index('cp /rerun/Dockerfile "$context/Dockerfile"'))
        self.assertIn('cp /rerun/step-test.sh "$context/test-scripts/step-test.sh"', RERUN)
        self.assertIn('cp /rerun/finalize.sh "$context/test-scripts/finalize.sh"', RERUN)
        self.assertNotIn('rm -rf "$scripts"', RERUN)
        self.assertIn('--opt build-arg:GPU_TARGETS=gfx1201', RERUN)
        self.assertIn('--opt target=export', RERUN)

    def test_dockerfile_correction_is_test_stage_only(self):
        lines = DOCKERFILE.splitlines()
        build = lines.index("FROM rocm-base AS build")
        test = lines.index("FROM build AS test")
        heavy = "\n".join(lines[build:test])
        self.assertNotIn("test-scripts/", heavy)
        self.assertNotIn("/artifacts/ffmpeg/", heavy)
        corrected = "\n".join(lines[test:])
        self.assertIn("COPY test-scripts/step-test.sh", corrected)
        self.assertIn("COPY test-scripts/finalize.sh", corrected)
        self.assertIn("COPY --from=ffmpeg /artifacts/ /artifacts/ffmpeg/", corrected)
        self.assertIn("COPY --from=llvm /artifacts/ /artifacts/llvm/", corrected)


if __name__ == "__main__":
    unittest.main()
