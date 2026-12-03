"""Compare boot and kernel hashes from two independently completed build runs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from artifact import config_drift, verify_release
from common import PROFILE_ID, config_values, profile
from verify_packed import verify_bundle


def compare_runs(a_kernel: Path, a_boot: Path, b_kernel: Path, b_boot: Path,
                 settings: dict, expected_builder: str) -> dict:
    a, b = [verify_release(path, settings, expected_builder) for path in (a_kernel, b_kernel)]
    if any(info.get("baseline_source", {}).get("kind") != "fresh-build" for info in (a, b)):
        raise ValueError("Both runs must build the stock baseline from scratch")
    bundle_a, bundle_b = [verify_bundle(path, settings) for path in (a_boot, b_boot)]
    for info, bundle in ((a, bundle_a), (b, bundle_b)):
        if (bundle["builder_revision"] != expected_builder
                or bundle["image_lz4_sha256"] != info["files"]["Image.lz4"]):
            raise ValueError("Packed boot does not correspond to its kernel artifact")
    files = ("Image.lz4", "Module.symvers", "baseline.Module.symvers", "System.map",
             "abi-report.json", "source-lock.json")
    hashes = {name: [a["files"][name], b["files"][name]] for name in files}
    hashes["boot.img"] = [bundle_a["boot_sha256"], bundle_b["boot_sha256"]]
    configs = {name: config_drift(config_values(a_kernel / name), config_values(b_kernel / name))
               for name in ("kernel.config", "baseline.config")}
    different = [name for name, (left, right) in hashes.items() if left != right]
    return {"profile": settings["id"], "builder_revision": expected_builder,
            "reproducible": not different and not any(configs.values()),
            "hashes": hashes, "different_files": different, "configuration_drift": configs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--expected-builder", required=True)
    for name in ("a-kernel", "a-boot", "b-kernel", "b-boot"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = compare_runs(args.a_kernel, args.a_boot, args.b_kernel, args.b_boot,
                              profile(args.profile), args.expected_builder)
        data = json.dumps(report, indent=2) + "\n"
        args.report.write_text(data, encoding="utf-8")
        print(data, end="")
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"Reproducibility check failed: {error}\n")
    if not report["reproducible"]:
        parser.exit(1, "The independently built artifacts differ.\n")
