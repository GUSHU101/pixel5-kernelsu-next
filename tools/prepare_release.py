"""Verify release evidence and stage the checked Pixel 5 bundle."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from actions_artifact import LEGACY_COMPARE, LEGACY_RELEASE, WORKFLOW, matches_workflow, origin
from common import COMMIT_RE, ROOT, SHA256_RE, digest, manager_lock, profile
from verify_packed import verify_bundle
from verify_reproducibility import REPRODUCIBLE_FILES

DEVICE_CHECKS = (
    "normal_boot", "root_grant_and_revoke", "manager_core_functions", "selinux_enforcing",
    "module_boot_and_service", "wifi", "bluetooth", "camera", "cellular_and_calls", "audio",
    "touch", "suspend_and_resume", "repeated_reboots", "stock_boot_recovery",
)


def device_evidence_path(settings: dict, receipt: dict) -> Path:
    return ROOT / "validation" / f"{settings['id']}-{receipt['boot_sha256']}.json"


def verify_reproduction(report: dict, receipt: dict, build_files: dict) -> None:
    build = receipt["provenance"]["build"]
    hashes = {name: [build_files[name]] * 2 for name in REPRODUCIBLE_FILES}
    hashes["boot.img"] = [receipt["boot_sha256"]] * 2
    run_ids = report["build_run_ids"]
    environments = report["build_environments"]
    if (report["profile"] != receipt["profile"] or report["builder_revision"] != build["revision"]
            or report["kernel_revision"] != receipt["kernel_source_revision"]
            or report["kernel_version"] != receipt["compatibility"]["kernel_version"]
            or report["manager_version"] != receipt["selected_package_manager"]
            or not isinstance(run_ids, list) or len(run_ids) != 2
            or any(type(run) is not int or run <= 0 for run in run_ids) or run_ids[0] == run_ids[1]
            or build["run_id"] not in run_ids or report["reproducible"] is not True
            or not isinstance(environments, list) or len(environments) != 2
            or any(not isinstance(environment, dict) or not environment for environment in environments)
            or report["different_files"] != []
            or report["configuration_drift"] != {"kernel.config": [], "baseline.config": []}
            or report["hashes"] != hashes or not all(SHA256_RE.fullmatch(pair[0]) for pair in hashes.values())):
        raise ValueError("Reproducibility evidence differs from the selected build and boot")


def device_validation(receipt: dict, settings: dict, evidence_path: Path) -> dict:
    expected = {"profile": settings["id"], "firmware": settings["firmware"],
                "kernel_version": settings["next_version"], "boot_sha256": receipt["boot_sha256"],
                "stock_boot_sha256": settings["stock_boot_sha256"],
                "manager_version": receipt["selected_package_manager"],
                "manager_apk_sha256": receipt["compatibility"]["apk_sha256"]}
    pending = {**expected, "hardware_tested": False, "checks": dict.fromkeys(DEVICE_CHECKS)}
    if not evidence_path.exists():
        return pending
    report = json.loads(evidence_path.read_text(encoding="utf-8"))
    if report == pending and report["hardware_tested"] is False:
        return pending
    if not isinstance(report, dict) or any(report.get(key) != value for key, value in expected.items()):
        raise ValueError("Device validation does not identify the selected boot and Manager APK")
    checks = report["checks"]
    if (not isinstance(checks, dict) or type(report.get("hardware_tested")) is not bool
            or not isinstance(report.get("tested_on"), str)
            or not report["tested_on"].strip() or not isinstance(report.get("evidence"), str)
            or not report["evidence"].strip() or set(checks) != set(DEVICE_CHECKS)
            or any(value is not None and type(value) is not bool for value in checks.values())):
        raise ValueError("Device validation requires documented results with true, false, or null statuses")
    if report["hardware_tested"] is not all(value is True for value in checks.values()):
        raise ValueError("Full device validation requires passing results for every check")
    return report


def release_evidence(directory: Path, receipt: dict, settings: dict, release_origin: dict,
                     reproduction: Path | None, comparison_origin: dict | None,
                     device_path: Path, stable: bool) -> tuple[dict, dict, dict | None]:
    if receipt["selected_package_manager"] != manager_lock(settings)["version_code"]:
        raise ValueError("Release bundles require the default official Manager")
    if (not COMMIT_RE.fullmatch(release_origin["revision"])
            or type(release_origin["run_id"]) is not int or release_origin["run_id"] <= 0
            or type(release_origin["run_attempt"]) is not int or release_origin["run_attempt"] <= 0
            or not matches_workflow(release_origin, "release", LEGACY_RELEASE)
            or release_origin["repository"] != receipt["provenance"]["pack"]["repository"]):
        raise ValueError("Release provenance differs from the pack repository")
    if (reproduction is None) != (comparison_origin is None):
        raise ValueError("Supply the reproduction report and its workflow provenance together")
    reproduced = None
    if reproduction is not None:
        reproduced = json.loads(reproduction.read_text(encoding="utf-8"))
        build_files = json.loads((directory / "build-info.json").read_text(encoding="utf-8"))["files"]
        verify_reproduction(reproduced, receipt, build_files)
    if comparison_origin is not None and (
            comparison_origin["repository"] != release_origin["repository"]
            or not matches_workflow(comparison_origin, "compare", LEGACY_COMPARE)
            or not COMMIT_RE.fullmatch(comparison_origin["revision"])
            or type(comparison_origin["run_id"]) is not int or comparison_origin["run_id"] <= 0
            or type(comparison_origin["run_attempt"]) is not int or comparison_origin["run_attempt"] <= 0):
        raise ValueError("Invalid comparison workflow provenance")
    device = device_validation(receipt, settings, device_path)
    if stable and (reproduced is None or not device["hardware_tested"]):
        raise ValueError("Stable release requires matching reproducibility and physical Pixel 5 results")

    return ({**receipt, "release_provenance": release_origin, "comparison_provenance": comparison_origin,
             "reproducible": reproduced is not None, "hardware_tested": device["hardware_tested"],
             "stable_qualified": stable}, device, reproduced)


def prepare(packed: Path, output: Path, settings: dict, pack_revision: str, pack_run: int,
            release_origin: dict, reproduction: Path | None, device_path: Path | None, stable: bool,
            comparison_origin: dict | None = None) -> dict:
    receipt = verify_bundle(packed, settings, pack_revision, pack_run)
    if device_path is None:
        device_path = device_evidence_path(settings, receipt)
    receipt, device, reproduced = release_evidence(packed, receipt, settings, release_origin, reproduction,
                                                     comparison_origin, device_path, stable)
    shutil.copytree(packed, output)
    for name, data in (("release-verification.json", receipt), ("device-validation.json", device),
                       ("reproducibility.json", reproduced)):
        if data is not None:
            (output / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (output / "SHA256SUMS.txt").write_text("".join(
        f"{digest(path)}  {path.name}\n" for path in sorted(output.iterdir()) if path.name != "SHA256SUMS.txt"
    ), encoding="ascii")
    return receipt


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--packed", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pack-revision", required=True)
    parser.add_argument("--pack-run", type=int, required=True)
    parser.add_argument("--release-repository", required=True)
    parser.add_argument("--release-revision", required=True)
    parser.add_argument("--release-run", type=int, required=True)
    parser.add_argument("--release-attempt", type=int, required=True)
    parser.add_argument("--reproduction", type=Path)
    parser.add_argument("--comparison-origin", type=Path)
    parser.add_argument("--stable", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.reproduction) != bool(args.comparison_origin):
        parser.error("Supply the comparison report and its GitHub run provenance together")
    try:
        release_origin = origin(args.release_repository, WORKFLOW, args.release_revision,
                                args.release_run, args.release_attempt, "release")
        settings = profile(args.profile)
        comparison = json.loads(args.comparison_origin.read_text(encoding="utf-8")) if args.comparison_origin else None
        receipt = prepare(args.packed, args.output, settings, args.pack_revision, args.pack_run,
                          release_origin, args.reproduction, None, args.stable, comparison)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"Release evidence failed: {error}\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
