"""Extract verified Pixel 5 stock images from the pinned Google factory archive."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZipInfo

from common import PROFILE_ID, digest, profile

FACTORY_URL = "https://dl.google.com/dl/android/aosp/redfin-up1a.231105.001.b2-factory-4e5a2679.zip"
FACTORY_SHA256 = "4e5a26793d8400f13b72cbd17aeb284e040b3236436f0c6f3119ccc77d4495ad"
INNER_IMAGE = "redfin-up1a.231105.001.b2/image-redfin-up1a.231105.001.b2.zip"
STOCK_IMAGES = {"boot.img": "stock_boot_sha256", "vendor_boot.img": "stock_vendor_boot_sha256"}


def factory_url(settings: dict) -> str:
    if (settings["device"], settings["firmware"]) != ("redfin", "UP1A.231105.001.B2"):
        raise ValueError("No pinned factory archive for this profile")
    return FACTORY_URL


def cache_key(settings: dict) -> str:
    identity = [factory_url(settings), FACTORY_SHA256, str(settings["boot_partition_size"]),
                *(settings[key] for key in STOCK_IMAGES.values())]
    return "pixel5-stock-v1-" + hashlib.sha256("\n".join(identity).encode("ascii")).hexdigest()


def verify_stock(directory: Path, settings: dict) -> None:
    factory_url(settings)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"Expected a stock image directory: {directory}")
    if {entry.name for entry in directory.iterdir()} != {f"stock-{name}" for name in STOCK_IMAGES}:
        raise ValueError("Stock directory must contain exactly boot.img and vendor_boot.img with the stock- prefix")
    for name, key in STOCK_IMAGES.items():
        target = directory / f"stock-{name}"
        if target.is_symlink() or not target.is_file():
            raise ValueError(f"Expected a regular stock file: {target.name}")
        if name == "boot.img" and target.stat().st_size != settings["boot_partition_size"]:
            raise ValueError("Stock boot partition size differs from the profile")
        if digest(target) != settings[key]:
            raise ValueError(f"Stock image SHA-256 differs from the profile: {name}")


def unique_member(archive: ZipFile, name: str) -> ZipInfo:
    matches = [item for item in archive.infolist() if item.filename == name]
    if len(matches) != 1 or matches[0].is_dir():
        raise ValueError(f"Expected exactly one factory archive member: {name}")
    return matches[0]


def extract_stock(archive: Path, output: Path, settings: dict) -> None:
    factory_url(settings)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Stock output directory already exists: {output}")
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != FACTORY_SHA256:
            raise ValueError("Factory archive SHA-256 differs from the pinned Google image")
        stream.seek(0)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".pixel5-stock-", dir=output.parent) as temporary:
            stage = Path(temporary) / "stock"
            stage.mkdir()
            with ZipFile(stream) as outer, outer.open(unique_member(outer, INNER_IMAGE)) as nested:
                # The pinned outer member is stored. Read the nested ZIP in place.
                with ZipFile(nested) as inner:
                    for member_name in STOCK_IMAGES:
                        member = unique_member(inner, member_name)
                        if member_name == "boot.img" and member.file_size != settings["boot_partition_size"]:
                            raise ValueError("Factory boot partition size differs from the profile")
                        target = stage / f"stock-{member_name}"
                        with inner.open(member) as src, target.open("xb") as dst:
                            shutil.copyfileobj(src, dst, length=1024 * 1024)
            verify_stock(stage, settings)
            if output.exists() or output.is_symlink():
                raise FileExistsError(f"Stock output directory already exists: {output}")
            stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--url", action="store_true", help="print the pinned download URL")
    operation.add_argument("--cache-key", action="store_true", help="print the cache key for the pinned stock images")
    operation.add_argument("--verify-dir", type=Path, help="verify a restored stock image directory")
    operation.add_argument("--archive", type=Path, help="path to the downloaded Google factory ZIP")
    parser.add_argument("--output-dir", type=Path, help="new directory for the verified stock images")
    args = parser.parse_args()
    if (args.archive is None) != (args.output_dir is None):
        parser.error("Use --archive and --output-dir together")
    try:
        settings = profile(args.profile)
        if args.url:
            print(factory_url(settings))
        elif args.cache_key:
            print(cache_key(settings))
        elif args.verify_dir is not None:
            verify_stock(args.verify_dir, settings)
            print(f"Verified stock boot and vendor_boot in {args.verify_dir}")
        else:
            extract_stock(args.archive, args.output_dir, settings)
            print(f"Verified stock boot and vendor_boot in {args.output_dir}")
    except (ValueError, OSError, BadZipFile) as error:
        parser.exit(1, f"Factory extraction stopped: {error}\n")
