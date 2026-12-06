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


if __name__ == "__main__":
    unittest.main()
