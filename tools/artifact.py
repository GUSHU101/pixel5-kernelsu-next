"""Validate kernel build artifacts before reuse, packing or CI upload."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from common import (ARTIFACT_SCHEMA_VERSION, BUILD_IDENTITY, COMMIT_RE, PROFILE_ID,
                    ROOT, SHA256_RE, artifact_file_names, check_manager_contract_data,
                    compare_abi, config_values, digest, kernel_profile_identity, profile,
                    source_lock, symvers)

CHECKSUMS_NAME = "SHA256SUMS.txt"
CHECKSUM_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9_][A-Za-z0-9_.-]*)")
LZ4_MAGIC = (b"\x04\x22\x4d\x18", b"\x02\x21\x4c\x18")


def config_drift(expected: dict, actual: dict) -> list[str]:
    # The whitelist path is generated under the current build output directory.
    keys = (expected.keys() | actual.keys()) - {"CONFIG_UNUSED_KSYMS_WHITELIST"}
    return sorted(
        key for key in keys if expected.get(key, "n") != actual.get(key, "n")
    )


def stock_config(path: Path, settings: dict) -> dict:
    actual = config_values(path)
    drift = config_drift(config_values(ROOT / settings["config"]), actual)
    if drift:
        raise ValueError(f"Artifact baseline differs from the pinned stock config: {', '.join(drift[:12])}")
    return actual


def check_kernel_config(path: Path, stock: dict, settings: dict) -> None:
    actual = config_values(path)
    required = {
        "CONFIG_KSU": "y",
        "CONFIG_KSU_MANUAL_HOOK": "y",
        "CONFIG_KSU_KPROBES_HOOK": "n",
        "CONFIG_KSU_SYSCALL_TABLE_HOOK": "n",
        "CONFIG_CFI_CLANG": "y",
        "CONFIG_LTO_CLANG": "y",
        "CONFIG_MODVERSIONS": "y",
        "CONFIG_KSU_SUSFS": "n",
    }
    if "susfs" in settings:
        required.update(config_values(ROOT / settings["susfs"]["config"]))
    for key, value in required.items():
        if actual.get(key, "n") != value:
            raise ValueError(f"Kernel config expected {key}={value}")
    drift = [key for key in config_drift(stock, actual)
             if key != "CONFIG_KSU" and not key.startswith("CONFIG_KSU_")]
    if drift:
        raise ValueError(f"Kernel config changed stock settings: {', '.join(drift[:12])}")


def artifact_file(directory: Path, name: str) -> Path:
    path = directory / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular artifact file: {name}")
    return path


def check_artifact(directory: Path, settings: dict) -> dict:
    info = json.loads(artifact_file(directory, "build-info.json").read_text(encoding="utf-8"))
    schema = info.get("schema_version") if isinstance(info, dict) else None
    if type(schema) is not int or schema not in (1, ARTIFACT_SCHEMA_VERSION):
        raise ValueError("Unsupported artifact metadata schema")
    if kernel_profile_identity(info.get("profile")) != kernel_profile_identity(settings):
        raise ValueError("Artifact was built for a different profile")
    files = info.get("files")
    if not isinstance(files, dict) or set(files) != set(artifact_file_names(settings, schema)):
        raise ValueError("Artifact file manifest is incomplete or unexpected")
    for name, expected in files.items():
        if (not isinstance(expected, str) or not SHA256_RE.fullmatch(expected)
                or digest(artifact_file(directory, name)) != expected):
            raise ValueError(f"Artifact checksum mismatch: {name}")
    abi = compare_abi(symvers(directory / "baseline.Module.symvers"),
                      symvers(directory / "Module.symvers"))
    reported = json.loads((directory / "abi-report.json").read_text(encoding="utf-8"))
    if not abi["compatible"] or info.get("abi_compatible") is not True or reported != abi:
        raise ValueError("Module ABI is incompatible or the ABI report disagrees with the symbol tables")
    if info.get("kernel_release") != settings["kernel_release"]:
        raise ValueError("Kernel release mismatch")
    if type(info.get("hardware_tested")) is not bool:
        raise ValueError("Artifact hardware validation flag is invalid")
    if "builder_dirty" in info and type(info["builder_dirty"]) is not bool:
        raise ValueError("Artifact builder worktree flag is invalid")
    with (directory / "Image.lz4").open("rb") as kernel:
        if kernel.read(4) not in LZ4_MAGIC:
            raise ValueError("Artifact kernel is not an Image.lz4 payload")
    if not (directory / "System.map").stat().st_size:
        raise ValueError("Artifact System.map is empty")
    stock = stock_config(directory / "baseline.config", settings)
    check_kernel_config(directory / "kernel.config", stock, settings)

    # Schema 1 carried the lock outside its internal file manifest.
    lock = artifact_file(directory, "source-lock.json").read_text(encoding="utf-8")
    if json.loads(lock) != source_lock(settings):
        raise ValueError("Artifact Google source lock differs from the profile")
    if "susfs" in settings:
        expected = ROOT / settings["susfs"]["source_lock"]
        checked = directory / "susfs-source-lock.json"
        if (json.loads(checked.read_text(encoding="utf-8"))
                != json.loads(expected.read_text(encoding="utf-8"))):
            raise ValueError("Artifact SUSFS source lock differs from the profile")
    if schema >= 2:
        # Schema 2 recordings can outlive the recommended Manager release.
        # Validate the original signer and UAPI contract regardless of its version.
        check_manager_contract_data(settings, info.get(
            "kernel_build_manager_reference", info.get("manager_compatibility")))
        if info.get("reproducible_build") != BUILD_IDENTITY:
            raise ValueError("Artifact reproducible-build metadata is invalid")
    return info


def verify_checksum_manifest(directory: Path, required: set[str]) -> None:
    """Require coverage of the whole directory, using only literal basenames."""
    manifest = artifact_file(directory, CHECKSUMS_NAME).read_text(encoding="ascii")
    checksums = {}
    for number, line in enumerate(manifest.splitlines(), start=1):
        match = CHECKSUM_LINE.fullmatch(line)
        if not match:
            raise ValueError(f"Invalid checksum entry at line {number}")
        expected, name = match.groups()
        if name == CHECKSUMS_NAME or name in checksums:
            raise ValueError(f"Unexpected or duplicate checksum entry: {name}")
        checksums[name] = expected
    actual = {path.name for path in directory.iterdir()} - {CHECKSUMS_NAME}
    if checksums.keys() != actual or required - checksums.keys():
        raise ValueError("Checksum manifest does not cover the complete artifact directory")
    for name, expected in checksums.items():
        if digest(artifact_file(directory, name)) != expected:
            raise ValueError(f"Artifact checksum mismatch: {name}")


def verify_release(directory: Path, settings: dict, expected_builder: str | None = None,
                   *, require_module: bool = True) -> dict:
    required = {"build-info.json", "source-lock.json"}
    if "susfs" in settings and require_module:
        required.add("pixel5-susfs-module-v1.5.5.zip")
    verify_checksum_manifest(directory, required)
    info = check_artifact(directory, settings)
    if expected_builder is not None and (
            not COMMIT_RE.fullmatch(expected_builder) or info.get("builder_revision") != expected_builder):
        raise ValueError("Artifact builder revision does not match the selected workflow run")
    if expected_builder is not None and info.get("builder_dirty"):
        raise ValueError("Artifact builder had uncommitted changes")
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--expected-builder", help="expected workflow run head commit")
    args = parser.parse_args()
    try:
        info = verify_release(args.artifact_dir, profile(args.profile), args.expected_builder)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Artifact verification failed: {error}\n")
    print(f"Verified {info['profile']['id']} build artifact (schema {info['schema_version']})")
