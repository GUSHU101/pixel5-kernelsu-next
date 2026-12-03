"""Manager release lock and APK parser fail closed on malformed input."""
import hashlib
import io
import json
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from build import check_manager_contract
from common import manager_catalog, manager_lock, profile
from verify_manager import (APK_SIGNATURE_SCHEME_V2, APK_SIG_MAGIC, download_and_verify,
                            length_prefixed, main, parse_version_code, signing_certificates, verify_android_tools,
                            verify_apk)


def prefixed(data):
    return struct.pack("<I", len(data)) + data


def apk_signing_block(certificate, signed_tail=b"", signer_tail=b""):
    signed = prefixed(b"digest") + prefixed(prefixed(certificate)) + prefixed(b"") + signed_tail
    signer = prefixed(signed) + prefixed(b"signature") + prefixed(b"public key") + signer_tail
    value = struct.pack("<I", APK_SIGNATURE_SCHEME_V2) + prefixed(prefixed(signer))
    pair = struct.pack("<Q", len(value)) + value
    size = struct.pack("<Q", len(pair) + 24)
    return size + pair + size + APK_SIG_MAGIC


def insert_signing_block(data, block):
    eocd = data.rindex(b"PK\x05\x06")
    central = struct.unpack_from("<I", data, eocd + 16)[0]
    updated = bytearray(data[:central] + block + data[central:])
    struct.pack_into("<I", updated, eocd + 16 + len(block), central + len(block))
    return bytes(updated)


class ManagerTests(unittest.TestCase):
    def test_cli_keeps_selection_apk_and_download_modes_distinct(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            report = directory / "selection.json"
            with redirect_stdout(io.StringIO()) as stdout:
                main(["--selection", "--version-code", "33333", "--report", str(report)])
            self.assertEqual(json.loads(stdout.getvalue()), json.loads(report.read_text(encoding="utf-8")))
            self.assertEqual(json.loads(stdout.getvalue())["version_code"], 33333)
            for args, reason in ((["--download"], "requires --build-tools"),
                                 (["--selection", "--all-versions"], "--all-versions requires"),
                                 (["--selection", "--version-code", "1"], "not listed"),
                                 (["--selection", "--report", str(report)], "File exists")):
                with self.subTest(reason=reason), redirect_stderr(io.StringIO()) as stderr:
                    with self.assertRaises(SystemExit):
                        main(args)
                self.assertIn(reason, stderr.getvalue())
            with patch("verify_manager.download_and_verify", return_value={"version_code": 33355}) as verifier, \
                    redirect_stdout(io.StringIO()):
                main(["--download", "--build-tools", temporary])
            self.assertEqual(verifier.call_args.args[3], directory)
            apk = directory / "test.apk"
            with patch("verify_manager.verify_apk", return_value={"version_code": 33355}) as verifier, \
                    redirect_stdout(io.StringIO()):
                main(["--apk", str(apk)])
            self.assertEqual(verifier.call_args.args[0], apk)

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

    def test_v2_signing_container_rejects_malformed_fields(self):
        with tempfile.TemporaryDirectory() as td:
            apk = Path(td) / "test.apk"
            with ZipFile(apk, "w") as fixture:
                fixture.writestr("lib/arm64-v8a/libksud.so", b"fixture")
            unsigned = apk.read_bytes()
        certificate = b"fixture certificate"
        block = apk_signing_block(certificate)
        expected = [{"size": len(certificate), "sha256": hashlib.sha256(certificate).hexdigest()}]
        signed = insert_signing_block(unsigned, block)
        self.assertEqual(signing_certificates(signed), expected)
        corrupt_pair = bytearray(block)
        struct.pack_into("<Q", corrupt_pair, 8, len(block))
        for malformed, error in (
            (signed + b"padding", "end of file"),
            (insert_signing_block(unsigned, b"\x00" * 8 + block[8:]), "size is inconsistent"),
            (insert_signing_block(unsigned, corrupt_pair), "signing pair length"),
            (insert_signing_block(unsigned, apk_signing_block(certificate, signed_tail=b"x")), "signed data"),
            (insert_signing_block(unsigned, apk_signing_block(certificate, signer_tail=b"x")), "APK v2 signer"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                signing_certificates(malformed)

    def test_download_verifies_each_pinned_apk_using_explicit_selection(self):
        settings = profile()
        with patch("verify_manager.subprocess.run") as run, patch(
                "verify_manager.verify_apk", side_effect=lambda path, name, code, sdk, java: {
                    "version_code": code, "name": path.name}) as verify:
            result = download_and_verify(settings["id"], None, True, Path("sdk"), "java")
            self.assertEqual(result["default_version_code"], 33355)
            self.assertEqual(result["verified_manager_versions"], [33355, 33333])
            self.assertEqual(run.call_count, 2)
            chosen = download_and_verify(settings["id"], 33333, False, Path("sdk"), "java")
            self.assertEqual(chosen["version_code"], 33333)
            self.assertEqual(verify.call_count, 3)
            self.assertIn(manager_lock(settings, 33333)["asset_url"], run.call_args.args[0])

    def test_version_code_rejects_noncanonical_user_input(self):
        from argparse import ArgumentTypeError

        self.assertIsNone(parse_version_code(""))
        self.assertEqual(parse_version_code("33355"), 33355)
        for invalid in ("033355", "-1", "33355;", "1" * 10):
            with self.subTest(invalid=invalid), self.assertRaises(ArgumentTypeError):
                parse_version_code(invalid)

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
                (signature, badging * 2, "unique APK Manifest"),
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
            (sdk / "lib" / "apksigner.jar").unlink()
            with self.assertRaisesRegex(ValueError, "must include"):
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
                lock["embedded_ksud_arm64_sha256"] = hashlib.sha256(b"fixture").hexdigest()
                with patch("verify_manager.verify_android_tools") as sdk_verify:
                    sdk_report = verify_apk(apk, settings["id"], build_tools=apk.parent)
                self.assertTrue(sdk_report["apk_signature_verified"])
                sdk_verify.assert_called_once()
                lock["apk_sha256"] = "0" * 64
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    verify_apk(apk, settings["id"])


if __name__ == "__main__":
    unittest.main()
