"""The unified entry can reuse legacy artifacts without mixing operations."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from actions_artifact import (COMBINED_JOB, KERNEL_UPLOAD_STEP, LEGACY_BUILD, LEGACY_COMPARE, LEGACY_PACK,
                              WORKFLOW, download, download_zip)
from common import PROFILE_ID


class ActionsArtifactTests(unittest.TestCase):
    def setUp(self):
        self.repo = "owner/pixel5"
        self.run = {"repository": {"full_name": self.repo, "id": 100}, "head_repository": {"id": 100},
                    "event": "workflow_dispatch", "status": "completed", "conclusion": "success",
                    "run_started_at": "2026-12-04T00:10:00Z", "updated_at": "2026-12-04T00:30:00Z",
                    "id": 42, "head_sha": "a" * 40,
                    "path": WORKFLOW, "head_branch": "main", "run_number": 7, "run_attempt": 2}

    def artifact(self, name, **changes):
        return {"name": name, "id": 99, "size_in_bytes": 123, "digest": "sha256:" + "b" * 64,
                "expired": False, "created_at": "2026-12-04T00:20:00Z",
                "workflow_run": {"id": 42, "head_sha": "a" * 40, "repository_id": 100,
                                 "head_repository_id": 100, "head_branch": "main"}, **changes}

    def pages(self, *artifacts):
        return json.dumps([{"artifacts": list(artifacts)}])

    def test_new_and_legacy_artifacts_keep_their_run_identity(self):
        cases = (
            ("kernel", f"pixel5-{PROFILE_ID}-7", "build", LEGACY_BUILD),
            ("packed", f"pixel5-packed-{PROFILE_ID}-7", "pack", LEGACY_PACK),
            ("comparison", "reproducibility-report", "compare", LEGACY_COMPARE),
        )
        for kind, name, operation, legacy in cases:
            for path in (WORKFLOW, legacy):
                artifact = self.artifact(f"{name}-attempt-2" if path == WORKFLOW else name)
                stale = self.artifact(name, created_at="2026-12-04T00:05:00Z", id=98)
                pages = [{"artifacts": [stale] if path == WORKFLOW else []}, {"artifacts": [artifact]}]
                with self.subTest(kind=kind, path=path), patch("actions_artifact.subprocess.check_output", side_effect=[
                    json.dumps(dict(self.run, path=path)), json.dumps(pages)
                ]), patch("actions_artifact.download_zip") as unpack:
                    result = download(self.repo, 42, kind, PROFILE_ID, Path("artifact"), main_only=True)
                    self.assertEqual(result["workflow"], path)
                    self.assertEqual(result["run_attempt"], 2)
                    self.assertEqual(result.get("operation"), operation if path == WORKFLOW else None)
                    self.assertEqual(result["artifact_id"], 99)
                    self.assertEqual(result["artifact_sha256"], "b" * 64)
                    unpack.assert_called_once_with(self.repo, artifact, Path("artifact"))

    def test_rejects_wrong_operation_artifact_and_ineligible_runs(self):
        kernel = self.artifact(f"pixel5-{PROFILE_ID}-7")
        comparison = self.artifact("reproducibility-report-attempt-2")
        for run, artifacts in (
            (self.run, [kernel]),
            (self.run, [dict(comparison, expired=True)]),
            (self.run, [comparison, dict(comparison, id=98)]),
            (dict(self.run, head_branch="other"), []),
            (dict(self.run, status="in_progress"), []),
            (dict(self.run, conclusion="failure"), []),
            (dict(self.run, event="push"), []),
            (dict(self.run, path=LEGACY_PACK), []),
        ):
            with self.subTest(run=run, artifacts=artifacts), patch("actions_artifact.subprocess.check_output", side_effect=[
                json.dumps(run), self.pages(*artifacts)
            ]), patch("actions_artifact.download_zip") as unpack:
                with self.assertRaises(ValueError):
                    download(self.repo, 42, "comparison", PROFILE_ID, Path("artifact"), main_only=True)
                unpack.assert_not_called()

    def test_rejects_stale_and_unbound_artifacts(self):
        name = f"pixel5-{PROFILE_ID}-7"
        artifact = self.artifact(name)
        for changes, reason in (
            ({"created_at": "2026-12-04T00:05:00Z"}, "not created in run attempt"),
            ({"created_at": "2026-12-04T00:31:00Z"}, "not created in run attempt"),
            ({"workflow_run": dict(artifact["workflow_run"], id=41)}, "does not belong"),
            ({"workflow_run": dict(artifact["workflow_run"], head_sha="b" * 40)}, "does not belong"),
            ({"digest": None}, "invalid size, ID or SHA-256"),
        ):
            with self.subTest(changes=changes), patch("actions_artifact.subprocess.check_output", side_effect=[
                json.dumps(self.run), self.pages(dict(artifact, **changes))
            ]), patch("actions_artifact.download_zip") as unpack:
                with self.assertRaisesRegex(ValueError, reason):
                    download(self.repo, 42, "kernel", PROFILE_ID, Path("artifact"))
                unpack.assert_not_called()

    def test_pack_can_reuse_a_kernel_uploaded_before_a_pack_failure(self):
        failed = dict(self.run, status="completed", conclusion="failure")
        artifact = self.artifact(f"pixel5-{PROFILE_ID}-7-attempt-2")
        for upload in ("success", "failure"):
            jobs = {"jobs": [{"name": COMBINED_JOB, "conclusion": "failure",
                              "steps": [{"name": KERNEL_UPLOAD_STEP, "conclusion": upload}]}]}
            with self.subTest(upload=upload), patch("actions_artifact.subprocess.check_output", side_effect=[
                json.dumps(failed), json.dumps(jobs), self.pages(artifact)
            ]), patch("actions_artifact.download_zip") as unpack:
                if upload == "success":
                    result = download(self.repo, 42, "kernel", PROFILE_ID, Path("artifact"),
                                      reuse_after_pack_failure=True)
                    self.assertEqual(result["operation"], "build")
                    unpack.assert_called_once()
                else:
                    with self.assertRaisesRegex(ValueError, "did not upload a verified kernel"):
                        download(self.repo, 42, "kernel", PROFILE_ID, Path("artifact"), reuse_after_pack_failure=True)
                    unpack.assert_not_called()

    def assert_zip_result(self, names, *, wrong_digest=False, wrong_size=False, failure=None):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in names:
                archive.writestr(name, b"verified contents")
        data = buffer.getvalue()
        metadata = self.artifact("example", size_in_bytes=len(data) + int(wrong_size),
                                 digest="sha256:" + ("0" * 64 if wrong_digest else hashlib.sha256(data).hexdigest()))

        def serve_zip(command, *, check, stdout):
            self.assertEqual(command, ["gh", "api", f"repos/{self.repo}/actions/artifacts/99/zip"])
            self.assertTrue(check)
            stdout.write(data)

        with tempfile.TemporaryDirectory() as directory, patch("actions_artifact.subprocess.run", side_effect=serve_zip):
            root = Path(directory)
            output = root / "verified"
            if failure is None:
                download_zip(self.repo, metadata, output)
                self.assertEqual((output / "build-info.json").read_bytes(), b"verified contents")
                self.assertEqual(list(root.iterdir()), [output])
                with self.assertRaisesRegex(ValueError, "output already exists"):
                    download_zip(self.repo, metadata, output)
            else:
                with self.assertRaisesRegex(ValueError, failure):
                    download_zip(self.repo, metadata, output)
                self.assertEqual(list(root.iterdir()), [])

    def test_downloads_exact_artifact_id_and_unpacks_verified_zip(self):
        self.assert_zip_result(["build-info.json"])

    def test_download_rejects_zip_with_mismatched_digest_or_size(self):
        self.assert_zip_result(["build-info.json"], wrong_digest=True, failure="size or SHA-256")
        self.assert_zip_result(["build-info.json"], wrong_size=True, failure="size or SHA-256")

    def test_download_rejects_ambiguous_zip_filenames(self):
        for names in (("build-info.json", "Build-Info.json"), ("reports/build-info.json",), ("NUL.txt",)):
            with self.subTest(names=names):
                self.assert_zip_result(names, failure="Invalid or duplicate Actions artifact file")
