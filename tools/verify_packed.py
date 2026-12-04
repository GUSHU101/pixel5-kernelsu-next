"""Validate a packed boot bundle against its profile, kernel and Manager reports."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from actions_artifact import LEGACY_BUILD, LEGACY_PACK, matches_workflow
from artifact import CHECKSUMS_NAME, verify_checksum_manifest
from avb_boot import TEST_KEY, read_metadata, run_avb
from common import (COMMIT_RE, PROFILE_ID, STOCK_EXPORT_COUNT, STOCK_VENDOR_MODULE_COUNT,
                    boot_parts, digest, kernel_profile_identity, manager_lock, profile)


def verify_provenance(records: dict, builder: str, expected_packer: str | None,
                      expected_run_id: int | None) -> None:
    build, pack = records["build"], records["pack"]
    for record in (build, pack):
        if (not COMMIT_RE.fullmatch(record["revision"])
                or type(record["run_id"]) is not int or record["run_id"] <= 0
                or type(record["run_attempt"]) is not int or record["run_attempt"] <= 0
                or not record["repository"]):
            raise ValueError("Invalid GitHub Actions provenance")
    same_run = build["run_id"] == pack["run_id"]
    if (build["revision"] != builder or not matches_workflow(build, "build", LEGACY_BUILD)
            or build["repository"] != pack["repository"]
            or not matches_workflow(pack, "pack", LEGACY_BUILD, LEGACY_PACK)
            or (pack["workflow"] == LEGACY_BUILD and not same_run)
            or (same_run and (build["revision"] != pack["revision"] or build["workflow"] != pack["workflow"]
                              or build["run_attempt"] > pack["run_attempt"]))
            or (expected_packer is not None and pack["revision"] != expected_packer)
            or (expected_run_id is not None and pack["run_id"] != expected_run_id)):
        raise ValueError("Build and pack provenance differ from the workflow runs")


def verify_manager_reports(manager: dict, uapi: dict, settings: dict) -> dict:
    lock = manager_lock(settings, manager["version_code"])
    expected = {key: lock[key] for key in ("apk_sha256", "package", "version_name", "uapi_version",
                                           "certificate_sha256", "minimum_kernel_version")}
    expected.update(profile=settings["id"], kernel_version=settings["next_version"],
                    official_apk_url=lock["asset_url"], release_commit=lock["commit"])
    if (any(manager.get(key) != value for key, value in expected.items())
            or not all(manager.get(key) is True for key in (
                "metadata_verified", "apk_integrity_verified", "apk_certificate_matched",
                "apk_signature_verified", "apk_manifest_verified", "uapi_static_compatible"))):
        raise ValueError("The selected Manager verification report does not match the catalog")
    if (uapi["profile"] != settings["id"] or uapi["kernel_version"] != settings["next_version"]
            or uapi["uapi_version"] != lock["uapi_version"] or uapi["target"] != "aarch64-linux-gnu"
            or uapi["kernel_source_revision"] != settings["next_revision"]):
        raise ValueError("Manager UAPI report does not match the target kernel")
    matches = [entry for entry in uapi["releases"] if entry["manager_version_code"] == lock["version_code"]]
    if len(matches) != 1:
        raise ValueError("Expected one UAPI result for the selected Manager")
    result = matches[0]
    if (result["manager_source_revision"] != lock["commit"] or result["wire_abi_matches"] is not True
            or result["differences"] != {"ioctls": [], "structs": [], "features": []}
            or result["compared_manager_ioctls"] != 26 or result["compared_manager_structs"] != 27):
        raise ValueError("The selected Manager failed the complete ARM64 UAPI comparison")
    return {"kernel_version": settings["next_version"], "manager_version": lock["version_code"],
            "apk_sha256": lock["apk_sha256"], "uapi_version": lock["uapi_version"],
            "apk_signature_verified": True, "wire_abi_matches": True,
            "ioctl_verified": result["compared_manager_ioctls"],
            "struct_layout_verified": result["compared_manager_structs"], "runtime_compatible": None}


def packed_files(settings: dict) -> set[str]:
    required = {f"boot-{settings['id']}-ksun.img", "stock-boot.img", "build-info.json", "abi-report.json",
                "packing-report.json", "manager-verification.json", "manager-uapi.json",
                "provenance.json", "README-FLASH.txt"}
    if "susfs" in settings:
        required.add("pixel5-susfs-module-v1.5.5.zip")
    return required


def verify_bundle(directory: Path, settings: dict, expected_packer: str | None = None,
                  expected_run_id: int | None = None, *, release_files=()) -> dict:
    image_name = f"boot-{settings['id']}-ksun.img"
    required = packed_files(settings) | set(release_files)
    verify_checksum_manifest(directory, required)
    if {entry.name for entry in directory.iterdir()} != required | {CHECKSUMS_NAME}:
        raise ValueError("Unexpected files in the packed release bundle")
    pack = json.loads((directory / "packing-report.json").read_text(encoding="utf-8"))
    build = json.loads((directory / "build-info.json").read_text(encoding="utf-8"))
    abi = json.loads((directory / "abi-report.json").read_text(encoding="utf-8"))
    manager = json.loads((directory / "manager-verification.json").read_text(encoding="utf-8"))
    uapi = json.loads((directory / "manager-uapi.json").read_text(encoding="utf-8"))
    provenance = json.loads((directory / "provenance.json").read_text(encoding="utf-8"))
    if (kernel_profile_identity(build["profile"]) != kernel_profile_identity(settings)
            or build["kernel_release"] != settings["kernel_release"]
            or pack["profile"] != settings["id"] or pack["firmware"] != settings["firmware"]
            or build["builder_revision"] != pack["builder_revision"] or build.get("builder_dirty")
            or abi["compatible"] is not True or abi["changed"] != {} or abi["removed"] != []
            or abi["baseline_symbols"] != STOCK_EXPORT_COUNT or abi["next_symbols"] < STOCK_EXPORT_COUNT
            or digest(directory / "abi-report.json") != build["files"]["abi-report.json"]
            or build["abi_compatible"] is not True):
        raise ValueError("Build and packing reports do not agree with the profile and ABI")
    verify_provenance(provenance, build["builder_revision"], expected_packer, expected_run_id)
    compatibility = verify_manager_reports(manager, uapi, settings)
    stock = directory / "stock-boot.img"
    image = directory / image_name
    boot_data, stock_data = image.read_bytes(), stock.read_bytes()
    kernel, ramdisk = boot_parts(boot_data)
    kernel_sha = hashlib.sha256(kernel).hexdigest()
    if (hashlib.sha256(stock_data).hexdigest() != settings["stock_boot_sha256"]
            or hashlib.sha256(boot_data).hexdigest() != pack["sha256"]
            or pack["stock_boot_sha256"] != settings["stock_boot_sha256"]
            or pack["stock_vendor_boot_sha256"] != settings["stock_vendor_boot_sha256"]
            or len(stock_data) != settings["boot_partition_size"] or len(boot_data) != len(stock_data)
            or pack["output"] != image_name or pack["input_kernel_sha256"] != kernel_sha
            or build["files"]["Image.lz4"] != kernel_sha or ramdisk != boot_parts(stock_data)[1]
            or boot_data[12:4096] != stock_data[12:4096]
            or read_metadata(image) != read_metadata(stock)
            or pack["avb_signature_verified"] is not True or pack["avb_footer_regenerated"] is not True
            or pack["stock_module_count_checked"] != STOCK_VENDOR_MODULE_COUNT):
        raise ValueError("Packed boot, original boot and kernel verification records differ")
    del boot_data, stock_data
    with tempfile.TemporaryDirectory(prefix="pixel5-release-avb-") as temporary:
        renamed = Path(temporary) / "boot.img"
        shutil.copyfile(image, renamed)
        run_avb("verify_image", "--image", str(renamed), "--key", str(TEST_KEY))
    return {
        "profile": settings["id"],
        "kernel_source_revision": settings["next_revision"],
        "builder_revision": build["builder_revision"],
        "boot_sha256": pack["sha256"],
        "boot_file": image_name,
        "image_lz4_sha256": kernel_sha,
        "kernel_build_manager_reference": build.get(
            "kernel_build_manager_reference", build.get("manager_compatibility")),
        "selected_package_manager": manager["version_code"],
        "compatibility": compatibility,
        "provenance": provenance,
        "hardware_tested": False,
    }


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--expected-packer")
    parser.add_argument("--expected-run-id", type=int)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(verify_bundle(args.directory, profile(args.profile), args.expected_packer,
                                       args.expected_run_id), indent=2))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"Packed bundle verification failed: {error}\n")


if __name__ == "__main__":
    main()
