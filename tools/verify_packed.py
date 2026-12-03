"""Validate a packed boot bundle against its profile, kernel and Manager reports."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from artifact import CHECKSUMS_NAME, verify_checksum_manifest
from avb_boot import TEST_KEY, read_metadata, run_avb
from common import PROFILE_ID, boot_parts, digest, kernel_profile_identity, manager_lock, profile


def verify_bundle(directory: Path, settings: dict) -> dict:
    image_name = f"boot-{settings['id']}-ksun.img"
    required = {image_name, "stock-boot.img", "build-info.json", "abi-report.json",
                "packing-report.json", "manager-verification.json", "README-FLASH.txt"}
    if "susfs" in settings:
        required.add("pixel5-susfs-module-v1.5.5.zip")
    verify_checksum_manifest(directory, required)
    if {entry.name for entry in directory.iterdir()} != required | {CHECKSUMS_NAME}:
        raise ValueError("Unexpected files in the packed release bundle")
    pack = json.loads((directory / "packing-report.json").read_text(encoding="utf-8"))
    build = json.loads((directory / "build-info.json").read_text(encoding="utf-8"))
    abi = json.loads((directory / "abi-report.json").read_text(encoding="utf-8"))
    manager = json.loads((directory / "manager-verification.json").read_text(encoding="utf-8"))
    if (kernel_profile_identity(build["profile"]) != kernel_profile_identity(settings)
            or build["kernel_release"] != settings["kernel_release"]
            or pack["profile"] != settings["id"] or pack["firmware"] != settings["firmware"]
            or build["builder_revision"] != pack["builder_revision"] or build.get("builder_dirty")
            or abi["compatible"] is not True or abi["changed"] or abi["removed"]
            or build["abi_compatible"] is not True):
        raise ValueError("Build and packing reports do not agree with the profile and ABI")
    lock = manager_lock(settings, manager["version_code"])
    if (manager["profile"] != settings["id"]
            or any(manager.get(field) != lock[key] for field, key in (
                ("apk_sha256", "apk_sha256"), ("official_apk_url", "asset_url"),
                ("version_name", "version_name"), ("uapi_version", "uapi_version"),
                ("certificate_sha256", "certificate_sha256"), ("release_commit", "commit")))
            or not all(manager.get(key) is True for key in (
                "apk_integrity_verified", "apk_signature_verified", "apk_manifest_verified",
                "uapi_static_compatible"))):
        raise ValueError("The selected Manager verification report does not match the catalog")
    stock = directory / "stock-boot.img"
    image = directory / image_name
    kernel, ramdisk = boot_parts(image.read_bytes())
    kernel_sha = hashlib.sha256(kernel).hexdigest()
    if (digest(stock) != settings["stock_boot_sha256"] or digest(image) != pack["sha256"]
            or pack["output"] != image_name or pack["input_kernel_sha256"] != kernel_sha
            or build["files"]["Image.lz4"] != kernel_sha or ramdisk != boot_parts(stock.read_bytes())[1]
            or read_metadata(image) != read_metadata(stock)
            or pack["avb_signature_verified"] is not True or pack["stock_module_count_checked"] <= 0):
        raise ValueError("Packed boot, original boot and kernel verification records differ")
    with tempfile.TemporaryDirectory(prefix="pixel5-release-avb-") as temporary:
        renamed = Path(temporary) / "boot.img"
        shutil.copyfile(image, renamed)
        run_avb("verify_image", "--image", str(renamed), "--key", str(TEST_KEY))
    return {
        "profile": settings["id"],
        "builder_revision": build["builder_revision"],
        "boot_sha256": pack["sha256"],
        "boot_file": image_name,
        "image_lz4_sha256": kernel_sha,
        "kernel_build_manager_reference": build.get(
            "kernel_build_manager_reference", build.get("manager_compatibility")),
        "selected_package_manager": manager["version_code"],
        "hardware_tested": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--profile", default=PROFILE_ID)
    args = parser.parse_args()
    try:
        print(json.dumps(verify_bundle(args.directory, profile(args.profile)), indent=2))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"Packed bundle verification failed: {error}\n")
