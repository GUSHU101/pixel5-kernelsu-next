"""Regression coverage for boot, release and reproducibility evidence."""
import gzip
import hashlib
import io
import json
import shutil
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from actions_artifact import LEGACY_BUILD, WORKFLOW, origin as workflow_record
from artifact import verify_checksum_manifest
from avb_boot import TEST_KEY, regenerate_footer, run_avb
from common import digest, manager_lock, profile, replace_kernel
from prepare_release import DEVICE_CHECKS, device_validation, main as release_main, prepare, verify_reproduction
from test_baseline import cached_artifact, write_checksums
from test_tools import boot_image
from verify_packed import main as packed_main, verify_bundle, verify_provenance
from verify_release_archive import ARCHIVE, RECEIPT, main as archive_main, verify_archive
from verify_reproducibility import REPRODUCIBLE_FILES, compare_runs, main as reproducibility_main

SHA = "a" * 40
PACK_SHA = "b" * 40
RUN = 10
REPOSITORY = "owner/pixel5"


def record(revision, run, workflow="build"):
    return {"repository": REPOSITORY, "workflow": f".github/workflows/{workflow}.yml",
            "revision": revision, "run_id": run, "run_attempt": 1}


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


class WorkflowProvenanceTests(unittest.TestCase):
    def test_unified_pack_retry_accepts_prior_successful_build_attempt(self):
        build = workflow_record(REPOSITORY, WORKFLOW, SHA, RUN, 1, "build")
        pack = workflow_record(REPOSITORY, WORKFLOW, SHA, RUN, 2, "pack")
        verify_provenance({"build": build, "pack": pack}, SHA, SHA, RUN)
        for bad_pack in (dict(pack, operation="compare"), dict(pack, revision=PACK_SHA), dict(pack, run_attempt=0)):
            with self.subTest(pack=bad_pack), self.assertRaisesRegex(ValueError, "provenance"):
                verify_provenance({"build": build, "pack": bad_pack}, SHA, None, RUN)
        legacy = workflow_record(REPOSITORY, LEGACY_BUILD, SHA, RUN, 1, "build")
        verify_provenance({"build": legacy, "pack": legacy}, SHA, SHA, RUN)
        verify_provenance({"build": legacy, "pack": dict(pack, run_id=20)}, SHA, SHA, 20)


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL is required to exercise the full bundle gate")
class BundleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings = profile()
        self.bundle = self.root / "packed"
        self.bundle.mkdir()
        stock = self.bundle / "stock-boot.img"
        stock.write_bytes(boot_image()[:12288])
        run_avb("add_hash_footer", "--image", str(stock), "--partition_name", "boot", "--partition_size",
                str(512 * 1024), "--algorithm", "SHA256_RSA2048", "--key", str(TEST_KEY), "--salt", "aabb")
        self.settings.update(stock_boot_sha256=digest(stock), boot_partition_size=stock.stat().st_size)
        kernel = b"\x04\x22\x4d\x18kernel"
        packed, avb = regenerate_footer(stock, replace_kernel(stock.read_bytes(), kernel))
        image = self.bundle / f"boot-{self.settings['id']}-ksun.img"
        image.write_bytes(packed)
        source = self.root / "Image.lz4"
        source.write_bytes(kernel)
        self.report("abi-report.json", {"compatible": True, "baseline_symbols": 9115, "next_symbols": 9115,
                                         "changed": {}, "removed": []})
        self.build_files = {name: hashlib.sha256(name.encode()).hexdigest() for name in REPRODUCIBLE_FILES}
        self.build_files.update({"abi-report.json": digest(self.bundle / "abi-report.json"),
                                 "Image.lz4": digest(source)})
        self.report("build-info.json", {"profile": self.settings, "builder_revision": SHA,
                                         "builder_dirty": False, "abi_compatible": True,
                                         "kernel_release": self.settings["kernel_release"], "files": self.build_files})
        self.report("packing-report.json", {**avb, "profile": self.settings["id"],
                                             "firmware": self.settings["firmware"], "builder_revision": SHA,
                                             "stock_boot_sha256": digest(stock), "sha256": digest(image),
                                             "stock_vendor_boot_sha256": self.settings["stock_vendor_boot_sha256"],
                                             "output": image.name, "input_kernel_sha256": digest(source),
                                             "stock_module_count_checked": 218})
        lock = manager_lock(self.settings)
        manager = {key: lock[key] for key in ("package", "version_name", "version_code", "uapi_version",
                   "minimum_kernel_version", "apk_sha256", "certificate_sha256")}
        manager.update(dict.fromkeys(("metadata_verified", "apk_integrity_verified", "apk_certificate_matched",
                                      "apk_signature_verified", "apk_manifest_verified", "uapi_static_compatible"), True),
                       profile=self.settings["id"], official_apk_url=lock["asset_url"], release_commit=lock["commit"],
                       kernel_version=self.settings["next_version"])
        self.report("manager-verification.json", manager)
        self.report("manager-uapi.json", {"profile": self.settings["id"],
                                          "kernel_source_revision": self.settings["next_revision"],
                                          "kernel_version": self.settings["next_version"], "uapi_version": 5,
                                          "target": "aarch64-linux-gnu", "releases": [{
                                              "manager_version_code": lock["version_code"],
                                              "manager_source_revision": lock["commit"], "wire_abi_matches": True,
                                              "differences": {"ioctls": [], "structs": [], "features": []},
                                              "compared_manager_ioctls": 26, "compared_manager_structs": 27}]})
        self.report("provenance.json", {"build": record(SHA, RUN), "pack": record(PACK_SHA, 20, "pack")})
        (self.bundle / "README-FLASH.txt").touch()
        write_checksums(self.bundle)

    def report(self, name, data):
        write_json(self.bundle / name, data)

    def verify(self):
        return verify_bundle(self.bundle, self.settings, PACK_SHA, 20)

    def test_complete_bundle_requires_expected_pack_run_and_commit(self):
        received = self.verify()
        self.assertEqual(received["compatibility"]["ioctl_verified"], 26)
        with self.assertRaisesRegex(ValueError, "provenance"):
            verify_bundle(self.bundle, self.settings, SHA, 20)
        with self.assertRaisesRegex(ValueError, "provenance"):
            verify_bundle(self.bundle, self.settings, PACK_SHA, 21)

    def test_resigned_manifest_does_not_override_cross_checks(self):
        cases = (
            ("abi-report.json", "next_symbols", 9116, "profile and ABI"),
            ("packing-report.json", "stock_module_count_checked", 217, "verification records"),
            ("packing-report.json", "stock_vendor_boot_sha256", "0" * 64, "verification records"),
            ("manager-verification.json", "apk_signature_verified", False, "catalog"),
            ("manager-verification.json", "minimum_kernel_version", 1, "catalog"),
            ("manager-verification.json", "kernel_version", 33306, "catalog"),
            ("manager-uapi.json", "profile", "another-profile", "target kernel"),
            ("manager-uapi.json", "releases", [], "one UAPI result"),
        )
        for name, field, value, error in cases:
            with self.subTest(field=field):
                path = self.bundle / name
                original = path.read_bytes()
                data = json.loads(original)
                data[field] = value
                self.report(name, data)
                write_checksums(self.bundle)
                with self.assertRaisesRegex(ValueError, error):
                    self.verify()
                path.write_bytes(original)

    def test_gate_rejects_modified_boot_even_with_updated_manifest(self):
        image = self.bundle / f"boot-{self.settings['id']}-ksun.img"
        damaged = bytearray(image.read_bytes())
        damaged[4100] ^= 1
        image.write_bytes(damaged)
        write_checksums(self.bundle)
        with self.assertRaisesRegex(ValueError, "verification records"):
            self.verify()

    def test_gate_rechecks_the_stock_boot_header(self):
        stock = self.bundle / "stock-boot.img"
        image = self.bundle / f"boot-{self.settings['id']}-ksun.img"
        intermediate = bytearray(image.read_bytes())
        intermediate[16] ^= 1
        changed, _ = regenerate_footer(stock, bytes(intermediate))
        image.write_bytes(changed)
        pack = json.loads((self.bundle / "packing-report.json").read_bytes())
        self.report("packing-report.json", dict(pack, sha256=digest(image)))
        write_checksums(self.bundle)
        with self.assertRaisesRegex(ValueError, "verification records"):
            self.verify()

    def test_candidate_and_stable_use_different_evidence_requirements(self):
        receipt = self.verify()
        device_path, repro_path = self.root / "device.json", self.root / "reproduction.json"
        origin = record("c" * 40, 40, "release-candidate")
        staged = self.root / "staged"
        with self.assertRaisesRegex(ValueError, "physical Pixel 5"):
            prepare(self.bundle, staged, self.settings, PACK_SHA, 20, origin, None, device_path, True)
        candidate = prepare(self.bundle, staged, self.settings, PACK_SHA, 20, origin, None, device_path, False)
        self.assertFalse(candidate["hardware_tested"])
        verify_checksum_manifest(staged, {"release-verification.json", "device-validation.json"})
        hashes = {name: [self.build_files[name]] * 2 for name in REPRODUCIBLE_FILES}
        hashes["boot.img"] = [receipt["boot_sha256"]] * 2
        repro = {"profile": self.settings["id"], "builder_revision": SHA, "kernel_version": 33314,
                 "kernel_revision": self.settings["next_revision"],
                 "manager_version": 33355, "build_run_ids": [RUN, 11], "reproducible": True,
                 "different_files": [], "configuration_drift": {"kernel.config": [], "baseline.config": []},
                 "hashes": hashes, "build_environments": [{"runner": "a"}, {"runner": "b"}]}
        write_json(repro_path, repro)
        comparison = record("d" * 40, 41, "reproducibility")
        invalid_comparison = dict(comparison, repository="other/repo")
        with self.assertRaisesRegex(ValueError, "comparison workflow provenance"):
            prepare(self.bundle, self.root / "corrupt", self.settings, PACK_SHA, 20, origin, repro_path,
                    device_path, False, invalid_comparison)
        evidence = device_validation(receipt, self.settings, device_path)
        evidence.update(tested_on="fixture", evidence="partial test fixture")
        evidence["checks"]["wifi"] = True
        write_json(device_path, evidence)
        self.assertFalse(device_validation(receipt, self.settings, device_path)["hardware_tested"])
        with self.assertRaisesRegex(ValueError, "physical Pixel 5"):
            prepare(self.bundle, self.root / "incomplete", self.settings, PACK_SHA, 20, origin,
                    repro_path, device_path, True, comparison)
        evidence["hardware_tested"] = True
        write_json(device_path, evidence)
        with self.assertRaisesRegex(ValueError, "every check"):
            device_validation(receipt, self.settings, device_path)
        evidence.update(hardware_tested=True, tested_on="fixture", evidence="test fixture",
                        checks=dict.fromkeys(DEVICE_CHECKS, True))
        write_json(device_path, evidence)
        stable = prepare(self.bundle, self.root / "stable", self.settings, PACK_SHA, 20, origin,
                         repro_path, device_path, True, comparison)
        self.assertTrue(stable["stable_qualified"])
        evidence["manager_apk_sha256"] = "0" * 64
        write_json(device_path, evidence)
        with self.assertRaisesRegex(ValueError, "identify"):
            device_validation(receipt, self.settings, device_path)
        incorrect = (dict(repro, build_run_ids=[11, 12]), dict(repro, configuration_drift={}),
                     dict(repro, hashes=dict(hashes, **{"System.map": ["0" * 64] * 2})))
        for report in incorrect:
            with self.assertRaisesRegex(ValueError, "selected build and boot"):
                verify_reproduction(report, receipt, self.build_files)

    def test_release_rejects_alternate_manager_and_another_repository(self):
        receipt = self.verify()
        origin = record("c" * 40, 40, "release-candidate")
        device = self.root / "device.json"
        with patch("prepare_release.verify_bundle", return_value=dict(receipt, selected_package_manager=33333)):
            with self.assertRaisesRegex(ValueError, "default official Manager"):
                prepare(self.bundle, self.root / "staged", self.settings, PACK_SHA, 20, origin, None, device, False)
        with patch("prepare_release.verify_bundle", return_value=receipt):
            with self.assertRaisesRegex(ValueError, "pack repository"):
                prepare(self.bundle, self.root / "staged", self.settings, PACK_SHA, 20,
                        dict(origin, repository="other/repo"), None, device, False)

    def test_release_archive_recomputes_evidence_and_rejects_mismatched_sidecar(self):
        origin = workflow_record(REPOSITORY, WORKFLOW, "c" * 40, 40, 1, "release")
        staged, release = self.root / "staged", self.root / "release"
        original = prepare(self.bundle, staged, self.settings, PACK_SHA, 20, origin, None, None, False)
        release.mkdir()
        with tarfile.open(release / ARCHIVE, "w:gz") as archive:
            archive.add(staged, arcname=".")
        shutil.copyfile(staged / RECEIPT, release / RECEIPT)
        write_checksums(release)
        self.assertEqual(verify_archive(release, self.settings, origin), original)
        github = {"GITHUB_REPOSITORY": REPOSITORY, "GITHUB_SHA": origin["revision"],
                  "GITHUB_RUN_ID": str(origin["run_id"]), "GITHUB_RUN_ATTEMPT": "2"}
        args = ["--directory", str(release), "--current-workflow-run", "--verified-attempt"]
        with patch("verify_release_archive.os.environ", github), patch(
                "verify_release_archive.profile", return_value=self.settings):
            with redirect_stdout(io.StringIO()) as stdout:
                archive_main(args + ["1"])
            self.assertIn(original["boot_sha256"], stdout.getvalue())
            with redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit):
                archive_main(args + ["3"])
            self.assertIn("outside the current run", stderr.getvalue())
        with self.assertRaisesRegex(ValueError, "workflow attempt"):
            verify_archive(release, self.settings, dict(origin, run_attempt=2))
        with self.assertRaisesRegex(ValueError, "stable publication"):
            verify_archive(release, self.settings, require_stable=True)

        forged = dict(original, hardware_tested=True)
        write_json(release / RECEIPT, forged)
        write_checksums(release)
        with self.assertRaisesRegex(ValueError, "inside and outside"):
            verify_archive(release, self.settings)
        write_json(staged / RECEIPT, forged)
        write_checksums(staged)
        with tarfile.open(release / ARCHIVE, "w:gz") as archive:
            archive.add(staged, arcname=".")
        write_checksums(release)
        with self.assertRaisesRegex(ValueError, "evidence disagree"):
            verify_archive(release, self.settings)

    def test_release_archive_rejects_unexpected_entries_duplicates_and_trailing_data(self):
        origin = record("c" * 40, 40, "release-candidate")
        staged, release = self.root / "staged", self.root / "release"
        prepare(self.bundle, staged, self.settings, PACK_SHA, 20, origin, None, None, False)
        release.mkdir()
        shutil.copyfile(staged / RECEIPT, release / RECEIPT)
        for name in ("nested/extra.txt", f"./{RECEIPT}"):
            with self.subTest(name=name):
                with tarfile.open(release / ARCHIVE, "w:gz") as archive:
                    archive.add(staged, arcname=".")
                    archive.addfile(tarfile.TarInfo(name))
                write_checksums(release)
                with self.assertRaisesRegex(ValueError, "archive entry"):
                    verify_archive(release, self.settings)
        with tarfile.open(release / ARCHIVE, "w:gz") as archive:
            archive.add(staged, arcname=".")
        raw_tar = gzip.decompress((release / ARCHIVE).read_bytes())
        (release / ARCHIVE).write_bytes(gzip.compress(raw_tar + bytes(511) + b"!"))
        write_checksums(release)
        with self.assertRaisesRegex(ValueError, "trailing data"):
            verify_archive(release, self.settings)

    def test_cli_refuses_missing_evidence_files(self):
        (self.bundle / "manager-uapi.json").unlink()
        write_checksums(self.bundle)
        with patch("verify_packed.profile", return_value=self.settings), redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as error:
                packed_main(["--directory", str(self.bundle)])
        self.assertEqual(error.exception.code, 1)
        self.assertIn("manifest does not cover", stderr.getvalue())

    def test_cli_stages_candidate_and_fails_closed_on_missing_stable_evidence(self):
        args = ["--profile", self.settings["id"], "--packed", str(self.bundle),
                "--output", str(self.root / "candidate"), "--pack-revision", PACK_SHA, "--pack-run", "20",
                "--release-repository", REPOSITORY, "--release-revision", "c" * 40,
                "--release-run", "40", "--release-attempt", "1"]
        with patch("prepare_release.profile", return_value=self.settings), redirect_stdout(io.StringIO()) as stdout:
            release_main(args)
        self.assertFalse(json.loads(stdout.getvalue())["stable_qualified"])
        with patch("prepare_release.profile", return_value=self.settings), redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit):
                release_main(args + ["--stable"])
        self.assertIn("physical Pixel 5", stderr.getvalue())
        with patch("verify_packed.profile", return_value=self.settings), redirect_stdout(io.StringIO()) as stdout:
            packed_main(["--directory", str(self.bundle), "--expected-packer", PACK_SHA, "--expected-run-id", "20"])
        self.assertEqual(json.loads(stdout.getvalue())["selected_package_manager"], 33355)


class ReproducibilityTests(unittest.TestCase):
    def test_cli_persists_report_and_fails_when_artifacts_differ(self):
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "reproducibility.json"
            args = ["--expected-builder", SHA, "--first-run", "10", "--second-run", "11", "--report", str(report),
                    "--a-kernel", temporary, "--a-boot", temporary, "--b-kernel", temporary, "--b-boot", temporary]
            for reproducible in (True, False):
                with patch("verify_reproducibility.compare_runs", return_value={"reproducible": reproducible}), \
                        redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    if reproducible:
                        reproducibility_main(args)
                    else:
                        with self.assertRaises(SystemExit) as error:
                            reproducibility_main(args)
                        self.assertEqual(error.exception.code, 1)
                self.assertIs(json.loads(report.read_text(encoding="utf-8"))["reproducible"], reproducible)
            with patch("verify_reproducibility.compare_runs", side_effect=ValueError("missing baseline")), \
                    redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit):
                reproducibility_main(args)
            self.assertIn("missing baseline", stderr.getvalue())

    def test_comparison_matches_boot_and_flags_changed_config_and_hashes(self):
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "a", Path(td) / "b"
            for directory in (a, b):
                directory.mkdir()
                cached_artifact(directory)
            info = json.loads((a / "build-info.json").read_bytes())
            info.update(baseline_source={"kind": "fresh-build"}, build_environment={"clang": "fixture"})
            packed = {"builder_revision": SHA, "image_lz4_sha256": info["files"]["Image.lz4"],
                      "boot_sha256": "a" * 64, "provenance": {"pack": record(SHA, RUN), "build": record(SHA, RUN)},
                      "selected_package_manager": 33355}

            def compare(info_b, bundle_b):
                with patch("verify_reproducibility.verify_release", side_effect=[info, info_b]), patch(
                        "verify_reproducibility.verify_bundle", side_effect=[packed, bundle_b]):
                    return compare_runs(a, a, b, b, profile(), SHA, RUN, 11)

            self.assertTrue(compare(info, packed)["reproducible"])
            (b / "kernel.config").write_text("CONFIG_CHANGED=y\n", encoding="ascii")
            result = compare(info, dict(packed, boot_sha256="b" * 64))
            self.assertFalse(result["reproducible"])
            self.assertEqual(result["different_files"], ["boot.img"])
            self.assertIn("CONFIG_CHANGED", result["configuration_drift"]["kernel.config"])
            with self.assertRaisesRegex(ValueError, "from scratch"):
                compare(dict(info, baseline_source={"kind": "validated-artifact"}), packed)
            with self.assertRaisesRegex(ValueError, "correspond"):
                compare(info, dict(packed, image_lz4_sha256="b" * 64))
            with self.assertRaisesRegex(ValueError, "same Manager"):
                compare(info, dict(packed, selected_package_manager=33333))
            with self.assertRaisesRegex(ValueError, "distinct"):
                compare_runs(a, a, b, b, profile(), SHA, RUN, RUN)
            wrong_boot = Path(td) / "wrong-boot"
            wrong_boot.mkdir()
            (wrong_boot / "build-info.json").write_text("{}", encoding="utf-8")
            with patch("verify_reproducibility.verify_release", return_value=info), patch(
                    "verify_reproducibility.verify_bundle", return_value=packed):
                with self.assertRaisesRegex(ValueError, "correspond"):
                    compare_runs(a, a, b, wrong_boot, profile(), SHA, RUN, 11)


if __name__ == "__main__":
    unittest.main()
