"""Manager release lock and APK parser fail closed on malformed input."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from build import check_manager_contract
from common import manager_lock, profile
from verify_manager import length_prefixed, verify_apk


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
        check_manager_contract(kbuild, uapi, settings)
        with self.assertRaisesRegex(ValueError, "source UAPI"):
            check_manager_contract(kbuild, uapi.replace("5", "4"), settings)
        with self.assertRaisesRegex(ValueError, "Kbuild certificate"):
            check_manager_contract(kbuild.replace(signer["sha256"], "0" * 64), uapi, settings)


if __name__ == "__main__":
    unittest.main()
