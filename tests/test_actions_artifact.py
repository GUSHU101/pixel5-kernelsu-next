"""The unified entry can reuse legacy artifacts without mixing operations."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from actions_artifact import COMBINED_JOB, KERNEL_UPLOAD_STEP, LEGACY_BUILD, LEGACY_COMPARE, LEGACY_PACK, WORKFLOW, download
from common import PROFILE_ID


class ActionsArtifactTests(unittest.TestCase):
    def setUp(self):
        self.repo = "owner/pixel5"
        self.run = {"repository": {"full_name": self.repo}, "event": "workflow_dispatch",
                    "conclusion": "success", "id": 42, "head_sha": "a" * 40,
                    "path": WORKFLOW, "head_branch": "main", "run_number": 7, "run_attempt": 2}

    def test_new_and_legacy_artifacts_keep_their_run_identity(self):
        cases = (
            ("kernel", f"pixel5-{PROFILE_ID}-7", "build", LEGACY_BUILD),
            ("packed", f"pixel5-packed-{PROFILE_ID}-7", "pack", LEGACY_PACK),
            ("comparison", "reproducibility-report", "compare", LEGACY_COMPARE),
        )
        for kind, name, operation, legacy in cases:
            for path in (WORKFLOW, legacy):
                with self.subTest(kind=kind, path=path), patch("actions_artifact.subprocess.check_output", side_effect=[
                    json.dumps(dict(self.run, path=path)), json.dumps({"artifacts": [{"name": name, "expired": False}]})
                ]), patch("actions_artifact.subprocess.run") as gh:
                    result = download(self.repo, 42, kind, PROFILE_ID, Path("artifact"), main_only=True)
                    self.assertEqual(result["workflow"], path)
                    self.assertEqual(result["run_attempt"], 2)
                    self.assertEqual(result.get("operation"), operation if path == WORKFLOW else None)
                    self.assertIn(name, gh.call_args.args[0])

    def test_rejects_wrong_operation_artifact_and_ineligible_runs(self):
        kernel = {"name": f"pixel5-{PROFILE_ID}-7", "expired": False}
        for run, artifacts in (
            (self.run, [kernel]),
            (self.run, [{"name": "reproducibility-report", "expired": True}]),
            (dict(self.run, head_branch="other"), []),
            (dict(self.run, conclusion="failure"), []),
            (dict(self.run, event="push"), []),
            (dict(self.run, path=LEGACY_PACK), []),
        ):
            with self.subTest(run=run, artifacts=artifacts), patch("actions_artifact.subprocess.check_output", side_effect=[
                json.dumps(run), json.dumps({"artifacts": artifacts})
            ]), patch("actions_artifact.subprocess.run") as gh:
                with self.assertRaises(ValueError):
                    download(self.repo, 42, "comparison", PROFILE_ID, Path("artifact"), main_only=True)
                gh.assert_not_called()

    def test_pack_can_reuse_a_kernel_uploaded_before_a_pack_failure(self):
        failed = dict(self.run, status="completed", conclusion="failure")
        artifacts = {"artifacts": [{"name": f"pixel5-{PROFILE_ID}-7", "expired": False}]}
        for upload in ("success", "failure"):
            jobs = {"jobs": [{"name": COMBINED_JOB, "conclusion": "failure",
                              "steps": [{"name": KERNEL_UPLOAD_STEP, "conclusion": upload}]}]}
            with self.subTest(upload=upload), patch("actions_artifact.subprocess.check_output", side_effect=[
                json.dumps(failed), json.dumps(jobs), json.dumps(artifacts)
            ]), patch("actions_artifact.subprocess.run") as gh:
                if upload == "success":
                    result = download(self.repo, 42, "kernel", PROFILE_ID, Path("artifact"),
                                      reuse_after_pack_failure=True)
                    self.assertEqual(result["operation"], "build")
                    gh.assert_called_once()
                else:
                    with self.assertRaisesRegex(ValueError, "did not upload a verified kernel"):
                        download(self.repo, 42, "kernel", PROFILE_ID, Path("artifact"), reuse_after_pack_failure=True)
                    gh.assert_not_called()
