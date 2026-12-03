"""Factory extraction verifies the archive and both images before publishing."""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from common import digest, profile
from factory import INNER_IMAGE, extract_stock


class FactoryTests(unittest.TestCase):
    def test_publishes_only_verified_stock_images(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            boot = root / "boot.bin"
            vendor = root / "vendor.bin"
            boot.write_bytes(b"boot" * 1024)
            vendor.write_bytes(b"vendor boot fixture")
            p = profile()
            p.update(boot_partition_size=4096, stock_boot_sha256=digest(boot),
                     stock_vendor_boot_sha256=digest(vendor))
            nested = io.BytesIO()
            with ZipFile(nested, "w") as archive:
                archive.write(boot, "boot.img")
                archive.write(vendor, "vendor_boot.img")
            factory = root / "factory.zip"
            with ZipFile(factory, "w") as archive:
                archive.writestr(INNER_IMAGE, nested.getvalue())
            output = root / "stock"

            with self.assertRaisesRegex(ValueError, "Factory archive SHA-256"):
                extract_stock(factory, output, p)
            self.assertFalse(output.exists())
            with patch("factory.FACTORY_SHA256", digest(factory)):
                bad_profile = dict(p, stock_vendor_boot_sha256="0" * 64)
                with self.assertRaisesRegex(ValueError, "vendor_boot.img"):
                    extract_stock(factory, output, bad_profile)
                self.assertFalse(output.exists())
                extract_stock(factory, output, p)
                with self.assertRaises(FileExistsError):
                    extract_stock(factory, output, p)
            self.assertEqual({file.name for file in output.iterdir()},
                             {"stock-boot.img", "stock-vendor_boot.img"})
            self.assertEqual(digest(output / "stock-boot.img"), p["stock_boot_sha256"])
            self.assertEqual(digest(output / "stock-vendor_boot.img"), p["stock_vendor_boot_sha256"])
