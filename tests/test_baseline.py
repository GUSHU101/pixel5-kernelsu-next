"""Cached baselines cannot relax source or stock configuration checks."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from artifact import CHECKSUMS_NAME, check_artifact, verify_release
from baseline import validate
from common import ROOT, artifact_file_names, compare_abi, digest, manager_lock, profile


def cached_artifact(root, extra_config="", *, extra_kernel_config="", schema=2, builder_dirty=False):
    base = profile()
    for name in artifact_file_names(base, schema):
        (root / name).write_bytes(b"fixture")
    (root / "Image.lz4").write_bytes(b"\x04\x22\x4d\x18fixture")
    for name in ("Module.symvers", "baseline.Module.symvers"):
        (root / name).write_text("0x00000001 fixture vmlinux\n")
    (root / "baseline.config").write_text((ROOT / base["config"]).read_text() + extra_config)
    (root / "kernel.config").write_text(
        (ROOT / base["config"]).read_text()
        + "\nCONFIG_KSU=y\nCONFIG_KSU_MANUAL_HOOK=y\n"
        + extra_kernel_config)
    (root / "abi-report.json").write_text(json.dumps(compare_abi(
        {"fixture": "0x00000001"}, {"fixture": "0x00000001"})))
    (root / "source-lock.json").write_bytes((ROOT / base["source_lock"]).read_bytes())
    manager = manager_lock(base)
    info = {"schema_version": schema, "profile": base, "kernel_release": base["kernel_release"],
            "builder_revision": "a" * 40, "builder_dirty": builder_dirty,
            "abi_compatible": True, "hardware_tested": False,
            "reproducible_build": {"source_date_epoch": 1694065383,
                                   "timestamp": "Thu Sep 07 05:43:03 UTC 2023",
                                   "user": "pixel5", "host": "reproducible", "version": 1},
            "manager_compatibility": {"version_name": manager["version_name"],
                                      "version_code": manager["version_code"],
                                      "uapi_version": manager["uapi_version"],
                                      "minimum_kernel_version": manager["minimum_kernel_version"],
                                      "certificate_sha256": manager["certificates"][0]["sha256"]},
            "files": {name: digest(root / name) for name in artifact_file_names(base, schema)}}
    if schema == 1:
        info["profile"]["next_manager_release"] = "v3.4.0"
        del info["reproducible_build"]
        del info["manager_compatibility"]
        del info["builder_dirty"]
    (root / "build-info.json").write_text(json.dumps(info))
    write_checksums(root)


def write_checksums(root):
    (root / CHECKSUMS_NAME).write_text(
        "".join(f"{digest(path)}  {path.name}\n" for path in sorted(root.iterdir())
                if path.name != CHECKSUMS_NAME),
        encoding="ascii")


class BaselineTests(unittest.TestCase):
    def test_different_kernel_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cached_artifact(root)
            target = profile("redfin-up1a-231105-001-b2-susfs")
            target["kernel_revision"] = "0" * 40
            with self.assertRaisesRegex(ValueError, "kernel_revision"):
                validate(root, target)

    def test_older_next_can_supply_stock_baseline_but_cannot_be_packed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cached_artifact(root)
            metadata = root / "build-info.json"
            info = json.loads(metadata.read_text(encoding="utf-8"))
            info["profile"].update(next_revision="b" * 40, next_version=33306,
                                   next_version_tag="older-next")
            metadata.write_text(json.dumps(info), encoding="utf-8")
            write_checksums(root)
            self.assertEqual(validate(root, profile(), "a" * 40)["kind"], "validated-artifact")
            with self.assertRaisesRegex(ValueError, "builder revision"):
                validate(root, profile(), "b" * 40)
            with self.assertRaisesRegex(ValueError, "different profile"):
                verify_release(root, profile(), "a" * 40)
            info["profile"]["stock_boot_sha256"] = "0" * 64
            metadata.write_text(json.dumps(info), encoding="utf-8")
            write_checksums(root)
            with self.assertRaisesRegex(ValueError, "different profile"):
                validate(root, profile(), "a" * 40)

    def test_baseline_with_root_enabled_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cached_artifact(root, "\nCONFIG_KSU=y\n")
            with self.assertRaisesRegex(ValueError, "stock config"):
                validate(root, profile("redfin-up1a-231105-001-b2-susfs"))

    def test_unexpected_enabled_stock_setting_is_rejected(self):
        for field in ("baseline", "built"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                extra = "\nCONFIG_TEST_EXTRA=y\n"
                cached_artifact(root, extra if field == "baseline" else "",
                                extra_kernel_config=extra if field == "built" else "")
                with self.assertRaisesRegex(ValueError, "CONFIG_TEST_EXTRA"):
                    check_artifact(root, profile())

    def test_legacy_artifact_still_requires_correct_source_lock(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cached_artifact(root, schema=1)
            self.assertEqual(verify_release(root, profile(), "a" * 40)["schema_version"], 1)
            (root / "source-lock.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Google source lock"):
                check_artifact(root, profile())

    def test_release_requires_full_checksums_and_run_revision(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cached_artifact(root)
            verify_release(root, profile(), "a" * 40)
            with self.assertRaisesRegex(ValueError, "builder revision"):
                verify_release(root, profile(), "b" * 40)
            manifest = root / CHECKSUMS_NAME
            lines = manifest.read_text(encoding="ascii").splitlines()
            manifest.write_text("\n".join(lines[1:]) + "\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "complete artifact"):
                verify_release(root, profile())

    def test_uncommitted_builder_can_only_be_verified_as_a_local_build(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cached_artifact(root, builder_dirty=True)
            self.assertTrue(verify_release(root, profile())["builder_dirty"])
            with self.assertRaisesRegex(ValueError, "uncommitted changes"):
                verify_release(root, profile(), "a" * 40)

    def test_manager_version_changes_do_not_invalidate_a_schema_two_kernel(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cached_artifact(root)
            metadata = root / "build-info.json"
            info = json.loads(metadata.read_text(encoding="utf-8"))
            info["profile"]["next_manager_release"] = "v3.4.1"
            info["manager_compatibility"].update(version_code=33333, version_name="v3.4.1")
            metadata.write_text(json.dumps(info), encoding="utf-8")
            write_checksums(root)
            verify_release(root, profile())
            info["manager_compatibility"]["uapi_version"] = 4
            metadata.write_text(json.dumps(info), encoding="utf-8")
            write_checksums(root)
            with self.assertRaisesRegex(ValueError, "UAPI"):
                verify_release(root, profile())


if __name__ == "__main__":
    unittest.main()
