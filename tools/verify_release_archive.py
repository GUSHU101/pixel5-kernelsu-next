"""Verify the exact archives distributed through Pixel 5 Releases."""
from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import tarfile
import tempfile
import zlib
from pathlib import Path

from artifact import CHECKSUMS_NAME, verify_checksum_manifest
from common import PROFILE_ID, profile
from prepare_release import device_evidence_path, device_validation, release_evidence
from verify_packed import packed_files, verify_bundle

ARCHIVE = "pixel5-boot-bundle.tar.gz"
RECEIPT = "release-verification.json"
DEVICE = "device-validation.json"
REPRODUCTION = "reproducibility.json"


def unpack_archive(path: Path, output: Path, settings: dict) -> set[str]:
    """Copy the flat, bounded list of release entries without restoring tar metadata."""
    required = packed_files(settings) | {CHECKSUMS_NAME, RECEIPT, DEVICE}
    allowed = required | {REPRODUCTION}
    seen: set[str] = set()
    root_seen = False
    with gzip.open(path, "rb") as stream, tarfile.open(fileobj=stream, mode="r:") as archive:
        for member in archive:
            if member.isdir() and member.name == "." and member.size == 0 and not root_seen:
                root_seen = True
                continue
            name = member.name.removeprefix("./")
            if name not in allowed or name in seen or not member.isfile() or member.sparse is not None:
                raise ValueError(f"Unexpected or duplicate archive entry: {member.name!r}")
            if name.endswith(".img"):
                size_ok = member.size == settings["boot_partition_size"]
            else:
                limit = 16 * 1024 * 1024 if name.endswith(".zip") else 1024 * 1024
                size_ok = 0 <= member.size <= limit
            if not size_ok:
                raise ValueError(f"Invalid archive entry size: {name}")
            with archive.extractfile(member) as source, (output / name).open("xb") as destination:
                shutil.copyfileobj(source, destination)
            seen.add(name)
        # The tar reader consumed the first zero block. Consume the rest so
        # gzip also verifies its trailer, and require ordinary tar padding.
        padding = stream.read(tarfile.RECORDSIZE + 1)
        if (not tarfile.BLOCKSIZE <= len(padding) <= tarfile.RECORDSIZE
                or len(padding) % tarfile.BLOCKSIZE or any(padding)):
            raise ValueError("Invalid archive terminator or trailing data")
    if missing := required - seen:
        raise ValueError(f"Release archive is missing: {', '.join(sorted(missing))}")
    return seen


def verify_archive(directory: Path, settings: dict, expected_origin: dict | None = None,
                   require_stable: bool = False) -> dict:
    files = {ARCHIVE, RECEIPT}
    verify_checksum_manifest(directory, files)
    if {path.name for path in directory.iterdir()} != files | {CHECKSUMS_NAME}:
        raise ValueError("Unexpected files next to the release archive")
    with tempfile.TemporaryDirectory(prefix="pixel5-release-read-") as work:
        staged = Path(work)
        names = unpack_archive(directory / ARCHIVE, staged, settings)
        published = (staged / RECEIPT).read_bytes()
        if published != (directory / RECEIPT).read_bytes():
            raise ValueError("The release report differs inside and outside the archive")
        report = json.loads(published)
        flags = (report["stable_qualified"], report["reproducible"], report["hardware_tested"])
        if any(type(flag) is not bool for flag in flags) or (require_stable and not flags[0]):
            raise ValueError("The archive is not qualified for stable publication")
        origin = report["release_provenance"]
        if expected_origin is not None and origin != expected_origin:
            raise ValueError("Release provenance does not match the current workflow attempt")
        reproduction = staged / REPRODUCTION if REPRODUCTION in names else None
        comparison = report["comparison_provenance"]
        extra = {RECEIPT, DEVICE} | ({REPRODUCTION} if reproduction is not None else set())
        core = verify_bundle(staged, settings, release_files=extra)
        receipt, device, _ = release_evidence(staged, core, settings, origin, reproduction, comparison,
                                               staged / DEVICE, report["stable_qualified"])
        if receipt != report:
            raise ValueError("Pack, device and reproduction evidence disagree with the release report")
        if expected_origin is not None:
            checked_in = device_validation(core, settings, device_evidence_path(settings, core))
            if device != checked_in:
                raise ValueError("The archived device validation differs from the workflow checkout")
        return receipt


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--profile", default=PROFILE_ID)
    parser.add_argument("--current-workflow-run", action="store_true")
    parser.add_argument("--verified-attempt", type=int, help="reuse the evidence from an earlier successful job attempt")
    parser.add_argument("--require-stable", action="store_true")
    args = parser.parse_args(argv)
    if args.verified_attempt is not None and not args.current_workflow_run:
        parser.error("--verified-attempt requires --current-workflow-run")
    try:
        origin = None
        if args.current_workflow_run:
            current = int(os.environ["GITHUB_RUN_ATTEMPT"])
            attempt = current if args.verified_attempt is None else args.verified_attempt
            if not 0 < attempt <= current:
                raise ValueError("The verified workflow attempt is outside the current run")
            origin = {"repository": os.environ["GITHUB_REPOSITORY"], "revision": os.environ["GITHUB_SHA"],
                      "run_id": int(os.environ["GITHUB_RUN_ID"]), "run_attempt": attempt,
                      "workflow": ".github/workflows/release-candidate.yml"}
        receipt = verify_archive(args.directory, profile(args.profile), origin, args.require_stable)
    except (KeyError, TypeError, ValueError, OSError, EOFError, tarfile.TarError, zlib.error) as error:
        parser.exit(1, f"Release archive verification failed: {error}\n")
    print(f"Verified {receipt['profile']} release archive, boot SHA-256 {receipt['boot_sha256']}")


if __name__ == "__main__":
    main()
