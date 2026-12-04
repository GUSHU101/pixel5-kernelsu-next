"""Compare boot and kernel hashes from two independently completed build runs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from artifact import config_drift, verify_release
from common import PROFILE_ID, config_values, digest, profile
from verify_packed import verify_bundle

REPRODUCIBLE_FILES = ("Image.lz4", "Module.symvers", "baseline.Module.symvers", "System.map",
                      "abi-report.json", "source-lock.json")


def compare_runs(a_kernel: Path, a_boot: Path, b_kernel: Path, b_boot: Path,
                 settings: dict, expected_builder: str, first_run: int, second_run: int) -> dict:
    if first_run <= 0 or second_run <= 0 or first_run == second_run:
        raise ValueError("Two distinct GitHub Actions run IDs are required")
    a, b = [verify_release(path, settings, expected_builder) for path in (a_kernel, b_kernel)]
    if any(info.get("baseline_source", {}).get("kind") != "fresh-build" for info in (a, b)):
        raise ValueError("Both runs must build the stock baseline from scratch")
    bundle_a = verify_bundle(a_boot, settings, expected_builder, first_run)
    bundle_b = verify_bundle(b_boot, settings, expected_builder, second_run)
    for kernel_path, boot_path, info, bundle in ((a_kernel, a_boot, a, bundle_a), (b_kernel, b_boot, b, bundle_b)):
        provenance = bundle["provenance"]
        if (bundle["builder_revision"] != expected_builder
                or provenance["pack"]["run_id"] != provenance["build"]["run_id"]
                or bundle["image_lz4_sha256"] != info["files"]["Image.lz4"]
                or digest(boot_path / "build-info.json") != digest(kernel_path / "build-info.json")
                or not isinstance(info.get("build_environment"), dict) or not info["build_environment"]):
            raise ValueError("Packed boot does not correspond to its kernel artifact")
    if bundle_a["selected_package_manager"] != bundle_b["selected_package_manager"]:
        raise ValueError("Use the same Manager for both builds")
    hashes = {name: [a["files"][name], b["files"][name]] for name in REPRODUCIBLE_FILES}
    hashes["boot.img"] = [bundle_a["boot_sha256"], bundle_b["boot_sha256"]]
    configs = {name: config_drift(config_values(a_kernel / name), config_values(b_kernel / name))
               for name in ("kernel.config", "baseline.config")}
    different = [name for name, (left, right) in hashes.items() if left != right]
    return {"profile": settings["id"], "builder_revision": expected_builder,
            "kernel_revision": settings["next_revision"], "kernel_version": settings["next_version"],
            "manager_version": bundle_a["selected_package_manager"], "build_run_ids": [first_run, second_run],
            "build_environments": [a["build_environment"], b["build_environment"]],
            "reproducible": not different and not any(configs.values()),
            "hashes": hashes, "different_files": different, "configuration_drift": configs}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--expected-builder", required=True)
    parser.add_argument("--first-run", type=int, required=True)
    parser.add_argument("--second-run", type=int, required=True)
    for name in ("a-kernel", "a-boot", "b-kernel", "b-boot"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = compare_runs(args.a_kernel, args.a_boot, args.b_kernel, args.b_boot,
                              profile(args.profile), args.expected_builder, args.first_run, args.second_run)
        data = json.dumps(report, indent=2) + "\n"
        args.report.write_text(data, encoding="utf-8")
        print(data, end="")
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"Reproducibility check failed: {error}\n")
    if not report["reproducible"]:
        parser.exit(1, "The independently built artifacts differ.\n")


if __name__ == "__main__":
    main()
