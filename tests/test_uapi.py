"""Wire ABI regression classification without requiring a compiler."""
import io
import json
import sys
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from common import profile
from verify_uapi import HEADERS, compare, main, snapshot, stage_headers, verify


class UapiTests(unittest.TestCase):
    def test_cli_reports_compared_sources_and_fails_on_wire_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            report = directory / "report.json"
            args = ["--report", str(report), "--sysroot", temporary, "--system-include", temporary]
            payload = {"releases": [{"wire_abi_matches": True}]}
            with patch("verify_uapi.verify", return_value=payload) as verifier, redirect_stdout(io.StringIO()):
                main(args)
            self.assertEqual(json.loads(report.read_text(encoding="utf-8")), payload)
            self.assertEqual(verifier.call_args.args[1], ["clang", f"--sysroot={directory}", "-isystem", str(directory)])
            with patch("verify_uapi.verify", return_value={"releases": [{"wire_abi_matches": False}]}), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit):
                    main([])
            self.assertIn("ABI differs", stderr.getvalue())
            with patch("verify_uapi.verify", side_effect=ValueError("bad headers")), \
                    redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit):
                main([])
            self.assertIn("bad headers", stderr.getvalue())

    def test_compiled_snapshot_reads_version_and_normalizes_struct_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            headers = directory / "uapi"
            headers.mkdir()
            for name in HEADERS:
                (headers / name).touch()
            (headers / "supercall.h").write_text("#define KSU_IOCTL_TEST 7\nstruct wire { int value; };\n")
            (headers / "feature.h").write_text("    KSU_FEATURE_TEST = 1,\n")
            constants = ("@probe_KSU_IOCTL_TEST = constant i64 7\n@probe_KSU_FEATURE_TEST = constant i64 1\n"
                         "@probe_KERNEL_SU_UAPI_VERSION = constant i64 5\n")
            layout = "*** Dumping AST Record Layout\n0 | struct wire\n0 | (anonymous at /fixture.h:5:3)\n"
            with patch("verify_uapi.subprocess.check_output", side_effect=[constants, layout]):
                result = snapshot(directory, ["clang"])
            self.assertEqual(result["ioctls"], {"KSU_IOCTL_TEST": 7})
            self.assertNotIn("/fixture.h", result["structs"]["wire"])
            for output, error in (([""], "constants snapshot"), ([constants.replace("i64 5", "i64 4")],
                                   "version differs"), ([constants, ""], "struct layout snapshot")):
                with self.subTest(error=error), patch("verify_uapi.subprocess.check_output", side_effect=output):
                    with self.assertRaisesRegex(ValueError, error):
                        snapshot(directory, ["clang"])
            (headers / "feature.h").write_text("")
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                snapshot(directory, ["clang"])

    def test_stage_fetches_only_when_revision_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            for code in (0, 1):
                target = repo / str(code)
                with patch("verify_uapi.subprocess.run", return_value=subprocess.CompletedProcess([], code)) as run, patch(
                        "verify_uapi.subprocess.check_output", return_value=b"pinned header"):
                    stage_headers(repo, "a" * 40, target)
                self.assertEqual(run.call_count, 1 + code)
                self.assertEqual((target / "uapi" / "ksu.h").read_bytes(), b"pinned header")

    def test_verification_binds_both_catalog_entries_to_the_kernel(self):
        settings = profile()
        wire = {"ioctls": {"GET": 42}, "structs": {"data": "layout"}, "features": {"OLD": 1}}
        with patch("verify_uapi.subprocess.run") as run, patch("verify_uapi.stage_headers") as stage, patch(
                "verify_uapi.snapshot", return_value=wire):
            result = verify(settings, ["clang"], None)
        self.assertEqual(stage.call_count, 3)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(result["kernel_source_revision"], settings["next_revision"])
        self.assertEqual([item["manager_version_code"] for item in result["releases"]], [33355, 33333])

    def test_optional_manager_feature_is_reported_separately(self):
        kernel = {"ioctls": {"GET": 42}, "structs": {"data": "layout"}, "features": {"OLD": 1}}
        manager = {**kernel, "features": {"OLD": 1, "NEW": 2}}
        result = compare(kernel, manager)
        self.assertTrue(result["wire_abi_matches"])
        self.assertEqual(result["manager_only_features"], ["NEW"])
        self.assertIsNone(result["runtime_compatible"])

    def test_changed_ioctl_struct_layout_and_feature_value_fail(self):
        kernel = {"ioctls": {"GET": 42}, "structs": {"data": "old layout"}, "features": {"OLD": 1}}
        manager = {"ioctls": {"GET": 43, "NEW": 44}, "structs": {"data": "new layout"},
                   "features": {"OLD": 2}}
        result = compare(kernel, manager)
        self.assertFalse(result["wire_abi_matches"])
        self.assertEqual(result["differences"], {"ioctls": ["GET", "NEW"], "structs": ["data"],
                                                 "features": ["OLD"]})
