"""Manager release lock and APK parser fail closed on malformed input."""
import hashlib
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from build import check_manager_contract
from common import manager_catalog, manager_lock, profile
from verify_manager import length_prefixed, signing_certificates, verify_android_tools, verify_apk


class ManagerTests(unittest.TestCase):
    def test_length_prefixed_field_stays_inside_container(self):
        field = struct.pack("<I", 3) + b"abc" + b"tail"
        self.assertEqual(length_prefixed(field, 0, 7), (b"abc", 7))
        with self.assertRaisesRegex(ValueError, "exceeds"):
            length_prefixed(field, 0, 6)

    def test_wrong_apk_size_is_rejected_before_parsing(self):
        lock = manager_lock(profile())
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / lock["asset_name"]
            path.write_bytes(b"not an apk")
            with self.assertRaisesRegex(ValueError, "size"):
                verify_apk(path, profile()["id"])

    def test_certificate_lock_is_a_full_sha256(self):
        certificate = manager_lock(profile())["certificates"][0]
        self.assertEqual(certificate["size"], 998)
        self.assertEqual(len(certificate["sha256"]), 64)

    def test_build_checks_manager_contract_against_source(self):
        settings = profile()
        signer = manager_lock(settings)["certificates"][0]
        kbuild = (f"KSU_NEXT_MANAGER_SIZE := {signer['size']:#x}\n"
                  f"KSU_NEXT_MANAGER_HASH := {signer['sha256']}\n")
        uapi = "#define KERNEL_SU_UAPI_VERSION 5\n"
        check_manager_contract(kbuild, uapi)
        with self.assertRaisesRegex(ValueError, "source UAPI"):
            check_manager_contract(kbuild, uapi.replace("5", "4"))
        with self.assertRaisesRegex(ValueError, "Kbuild certificate"):
            check_manager_contract(kbuild.replace(signer["sha256"], "0" * 64), uapi)

    def test_selects_only_explicitly_listed_rollback_releases(self):
        settings = profile()
        default, releases = manager_catalog(settings)
        self.assertEqual(default, 33355)
        self.assertIn(33333, releases)
        self.assertEqual(manager_lock(settings, 33333)["uapi_version"], releases[default]["uapi_version"])
        with self.assertRaisesRegex(ValueError, "not listed"):
            manager_lock(settings, 33294)

    def test_missing_signing_block_is_rejected(self):
        unsigned = b"PK\x05\x06" + bytes(18)
        with self.assertRaisesRegex(ValueError, "signing block"):
            signing_certificates(unsigned)

    def test_apksigner_and_manifest_require_expected_values(self):
        lock = manager_lock(profile())
        signature = ("Verified using v2 scheme (APK Signature Scheme v2): true\n"
                     f"Signer #1 certificate SHA-256 digest: {lock['certificate_sha256']}\n")
        badging = (f"package: name='{lock['package']}' versionCode='{lock['version_code']}' "
                   f"versionName='{lock['version_name']}' compileSdkVersionCodename='16'\n")
        with tempfile.TemporaryDirectory() as td:
            sdk = Path(td)
            (sdk / "lib").mkdir()
            (sdk / "lib" / "apksigner.jar").touch()
            (sdk / "aapt2").touch()
            (sdk / "aapt2.exe").touch()
            apk = sdk / lock["asset_name"]
            cases = (
                (signature, badging, None),
                (signature.replace("true", "false"), badging, "v2 signer"),
                (signature.replace(lock["certificate_sha256"], "0" * 64), badging, "v2 signer"),
                (signature, badging.replace(lock["package"], "invalid.package"), "Manifest package"),
                (signature, badging.replace(str(lock["version_code"]), "1"), "Manifest version"),
            )
            for signer, manifest, error in cases:
                with self.subTest(error=error), patch(
                        "verify_manager.subprocess.check_output", side_effect=[signer, manifest]):
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            verify_android_tools(apk, lock, sdk, "java")
                    else:
                        verify_android_tools(apk, lock, sdk, "java")

    def test_integrity_report_leaves_runtime_and_unrun_sdk_checks_unset(self):
        settings = profile()
        release = manager_lock(settings)
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / release["asset_name"]
            with ZipFile(apk, "w") as fixture:
                fixture.writestr("lib/arm64-v8a/libksud.so", b"fixture")
            data = apk.read_bytes()
            lock = dict(release, asset_size=len(data), apk_sha256=hashlib.sha256(data).hexdigest(),
                        embedded_ksud_arm64_sha256=hashlib.sha256(b"fixture").hexdigest())
            with patch("verify_manager.manager_lock", return_value=lock), patch(
                    "verify_manager.signing_certificates", return_value=lock["certificates"]):
                report = verify_apk(apk, settings["id"])
                self.assertTrue(report["apk_integrity_verified"])
                self.assertIsNone(report["apk_signature_verified"])
                self.assertIsNone(report["runtime_compatible"])
                lock["embedded_ksud_arm64_sha256"] = "0" * 64
                with self.assertRaisesRegex(ValueError, "ksud payload"):
                    verify_apk(apk, settings["id"])


if __name__ == "__main__":
    unittest.main()
